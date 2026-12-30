"""Search the whole library (whole-library spec v1.0, B4, B7, B8, C2, C10, C12, R11).

One FTS5 keyword index over every passage (migration 0024). Results come as a ranking, so the
meaning index (B5), when it is added, is merged with it by rank (``merge``). A question that names
a file narrows the search to it; a short follow-up is searched together with the question before
it; files used for the previous answer get a small boost, not a lock (C10). Of copies and versions
of one document only the newest is used, unless the question names another (C2). Collections
left out of automatic use, and a question kept to one collection, are applied before the search
(R11). Only documents that are Ready are searched; the coverage says how many others there are
(C1, C8, F8). Security levels are checked before the search too (Security levels spec R4, R5,
B5): Auto never finds a TOP SECRET document, and another model's search gets only what
``levels.allows`` gives it. Their titles and passages never reach the request.

A question becomes an FTS5 query of quoted words only, so no question can break it (C12).
Everything happens on this computer, inside the encrypted chats.db; nothing is logged.
"""

import functools
import json
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import false, func, select, text
from sqlalchemy.orm import Session

from aios_backend import retrieval
from aios_backend.library import catalogue, levels, meaning
from aios_backend.library.kinds import is_follow_up
from db.models import KnowledgeDoc, KnowledgePassage, KnowledgeScope

# Letters and digits only: "_" is not part of a word for FTS5's unicode61 tokenizer either.
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
STOP_WORDS = retrieval.STOP_WORDS
# Words that ask for files rather than say what is in them (find and list questions).
ASKING_WORDS = frozenset(
    "find list show search locate get give tell latest newest recent most last related "
    "regarding concerning documents document docs doc files file please mentioned everything "
    "say says said trova cerca elenca mostrami ultima ultimo documenti documento".split()
)
BOOST = 3  # places a file used for the previous answer moves up (C10)
# Closeness thresholds of the pinned model (each model may carry its own, ``relevant``/``agree``):
RELEVANT = 0.78  # a passage less close in meaning than this is not counted as found (C5)
AGREE = 0.80  # closeness in meaning at which both searches "agree strongly" on a file (B8)
_K = 60  # reciprocal rank fusion constant (B7)


def words(question: str, extra_stop: Iterable[str] = ()) -> list[str]:
    """The words of a question worth searching for, in order, each once."""
    stop = STOP_WORDS | frozenset(extra_stop)
    seen: list[str] = []
    for word in _WORD.findall(question.lower()):
        if len(word) > 1 and word not in stop and word not in seen:
            seen.append(word)
    return seen


# Endings of plurals and other forms in English, Italian and German, tried longest first. Found in
# QA: "List my contracts" found nothing beside "Supply contract.docx" (the index keeps whole
# words, so "contracts" and "contract" were two words).
_ENDINGS = ("ies", "es", "en", "s", "e", "i", "o", "a", "y")
STEM_MIN = 4  # a stem keeps at least this many letters
STEMMED_FROM = 5  # shorter words are searched as they are ("days", "plan")


@functools.lru_cache(maxsize=1 << 16)  # called for each word of every file name, every question
def light_stem(word: str) -> str:
    """A word without its ending, the same for its singular and plural in English, Italian and
    German ("contracts" and "contract", "contratti" and "contratto", "Verträge" and
    "Verträgen"): at most two endings, never below ``STEM_MIN`` letters. Not a grammar: both
    sides of a comparison go through it, so they only have to agree."""
    w = word.lower()
    if len(w) < STEMMED_FROM or w.isdigit():
        return w
    for _ in range(2):
        for ending in _ENDINGS:
            if w.endswith(ending) and len(w) - len(ending) >= STEM_MIN:
                w = w[: -len(ending)]
                break
        else:
            break
    return w


def match_query(question: str, extra_stop: Iterable[str] = (), across: bool = False) -> str | None:
    """The FTS5 query for a question: its words, each quoted, any of them may match. None when
    the question has no word worth searching for (C12). A longer word is searched by its stem as
    a prefix (``"contract"*``), so the singular finds the plural and the other way round.
    ``across``: the same words in the other two languages too, for a question that names a file
    in another language (``named_across``). Not otherwise: files in those languages would come
    first, and the two searches would no longer agree on a file the question names (B8; found
    in QA)."""
    terms: list[str] = []
    for w in words(question, extra_stop):
        term = f'"{light_stem(w)}"*' if len(w) >= STEMMED_FROM and not w.isdigit() else f'"{w}"'
        same = sorted(_SAME_STEMS.get(light_stem(w), ())) if across else []
        for t in [term, *(f'"{s}"*' for s in same)]:
            if t not in terms:
                terms.append(t)
    return " OR ".join(terms) if terms else None


def named_across(question: str, docs: Iterable["Doc"]) -> bool:
    """A file is named by a word of the question in another language ("maintenance" names
    "Contratto di manutenzione Belmaro")."""
    asked = {light_stem(w) for w in words(question)}
    across = with_same_stems(asked) - asked
    return any(
        light_stem(w) in across
        for d in docs
        for w in _plain(catalogue.stem(d.name)).split()
        if len(w) > 2
    )


@dataclass(frozen=True)
class Doc:
    """A document as search and lists see it: its catalogue entry, no text."""

    id: str
    name: str
    collection: str
    group_key: str | None
    version: str | None
    doc_date: datetime | None
    file_date: datetime | None
    status: str = "ready"

    @property
    def latest_key(self) -> tuple[datetime, tuple[int, ...], int]:
        return catalogue.latest_key(self.doc_date, self.file_date, self.version, self.name)


@dataclass(frozen=True)
class Found:
    """A passage found, with its document."""

    passage_id: int
    doc: Doc
    seq: int
    page: int
    place: str
    text: str


@dataclass(frozen=True)
class Scope:
    """What automatic use may search (R11): collections left out, or one collection only; and
    documents its level keeps out (Security levels R4, R5): whole collections in ``off``, and
    documents raised above their collection in ``off_docs``."""

    off: frozenset[str] = frozenset()
    only: str | None = None
    # Only these documents: the ones that may go to a linked model (``library.door``).
    among: frozenset[str] | None = None
    off_docs: frozenset[str] = frozenset()
    # Collections out only because of their level (R5): not even named in a list or a count.
    unlisted: frozenset[str] = frozenset()

    def allows(self, collection: str) -> bool:
        if collection in self.unlisted:
            return False
        if self.only is not None:
            return collection == self.only
        return collection not in self.off

    def allows_doc(self, doc_id: str, collection: str) -> bool:
        return self.allows(collection) and doc_id not in self.off_docs


@dataclass(frozen=True)
class Coverage:
    """How much of the library a search covers (F8, C1, C8)."""

    total: int  # documents in scope
    ready: int  # searched
    waiting: int  # still being read
    failed: int  # could not be read


@dataclass
class Result:
    found: list[Found] = field(default_factory=list)
    named: list[Doc] = field(default_factory=list)  # files the question names (best first)
    keyword_top: str | None = None  # the document of the best keyword passage
    keyword_tops: list[str] = field(default_factory=list)  # its first three documents
    meaning_top: str | None = None  # the document of the passage closest in meaning
    meaning_tops: list[str] = field(default_factory=list)  # its first three documents
    closeness: float = 0.0  # how close that passage is (1: the same meaning)
    meaning_used: bool = False  # the meaning index took part (the model is installed)
    agree: float = AGREE  # the model's own threshold for agreeing strongly

    def agrees_on(self, doc_ids: Iterable[str]) -> bool:
        """Both searches have one of these files among their first three (B8). Closeness alone
        does not tell (measured on the test library). Without the meaning index the keyword search
        alone decides (C11)."""
        wanted = set(doc_ids)
        keyword_tops = set(self.keyword_tops) | ({self.keyword_top} if self.keyword_top else set())
        if not wanted & keyword_tops:
            return False
        if not self.meaning_used:
            return True
        meaning_tops = set(self.meaning_tops) | ({self.meaning_top} if self.meaning_top else set())
        return bool(wanted & meaning_tops)


def scope(session: Session, only: str | None = None, route: str = levels.AUTO) -> Scope:
    """What a search for ``route`` may look in: Auto leaves out collections left out of
    automatic use and TOP SECRET (R5); another model's search leaves out every level
    ``levels.allows`` refuses it (R4)."""
    off = session.scalars(
        select(KnowledgeScope.collection).where(KnowledgeScope.auto_use.is_(False))
    ).all()
    by_level, docs = levels.hidden(session, route)
    return Scope(off=frozenset(off) | by_level, only=only, off_docs=docs, unlisted=by_level)


def listable(session: Session) -> Scope:
    """What a list or a count of the library may name (R5): everything but TOP SECRET."""
    by_level, docs = levels.hidden(session, levels.AUTO)
    return Scope(off=by_level, off_docs=docs, unlisted=by_level)


def _in_scope(stmt, where: Scope):  # type: ignore[no-untyped-def]
    """``stmt`` kept to the documents ``where`` allows. A question kept to one collection
    searches it even when it is left out of Auto (R11), never when its level keeps it out."""
    if where.only is not None:
        stmt = stmt.where(KnowledgeDoc.collection == where.only)
        if where.only in where.unlisted:
            stmt = stmt.where(false())
    elif where.off:
        stmt = stmt.where(KnowledgeDoc.collection.not_in(where.off))
    if where.off_docs:
        stmt = stmt.where(KnowledgeDoc.id.not_in(where.off_docs))
    if where.among is not None:
        among = text("knowledge_docs.id IN (SELECT value FROM json_each(:among))")
        stmt = stmt.where(among.bindparams(among=json.dumps(sorted(where.among))))
    return stmt


def _doc_columns() -> tuple:  # type: ignore[type-arg]
    return (
        KnowledgeDoc.id,
        KnowledgeDoc.name,
        KnowledgeDoc.collection,
        KnowledgeDoc.group_key,
        KnowledgeDoc.version,
        KnowledgeDoc.doc_date,
        KnowledgeDoc.file_date,
        KnowledgeDoc.status,
    )


def _doc(row: Sequence[object]) -> Doc:
    return Doc(*row)  # type: ignore[arg-type]


def catalogue_docs(session: Session, where: Scope, ready_only: bool = True) -> list[Doc]:
    """Every document in scope, from the catalogue (no text is loaded)."""
    stmt = select(*_doc_columns())
    if ready_only:
        stmt = stmt.where(KnowledgeDoc.status == "ready")
    return [_doc(r) for r in session.execute(_in_scope(stmt, where)).all()]


def coverage(session: Session, where: Scope) -> Coverage:
    stmt = select(KnowledgeDoc.status, func.count()).group_by(KnowledgeDoc.status)
    counts = {status: int(n) for status, n in session.execute(_in_scope(stmt, where)).all()}
    return Coverage(
        total=sum(counts.values()),
        ready=counts.get("ready", 0),
        waiting=counts.get("waiting", 0) + counts.get("reading", 0),
        failed=counts.get("failed", 0),
    )


def _plain(value: str) -> str:
    return " ".join(_WORD.findall(value.lower()))


RARE = 3  # a word in at most this many file names tells a file apart ("Arvento")
STRONG_NAME = 50.0  # named by its whole name or every distinctive word (not one rare word)


# The kinds of document as people name them in English, Italian and German: a question in one
# language names a file named in another ("the contract with X" names "Liefervertrag X").
_SAME_KIND = (
    ("contract", "contracts", "agreement", "contratto", "contratti", "vertrag", "liefervertrag"),
    ("invoice", "invoices", "fattura", "fatture", "rechnung", "rechnungen"),
    ("minutes", "meeting", "verbale", "riunione", "protokoll", "besprechungsprotokoll"),
    ("policy", "policies", "politica", "richtlinie"),
    ("report", "reports", "relazione", "bericht"),
    ("letter", "letters", "lettera", "brief"),
    ("plan", "piano", "plans"),
)
_KIND_OF = {w: group[0] for group in _SAME_KIND for w in group}
# Words of file names that mean the same in English, Italian and German: "the Belmaro maintenance
# contract" names "Contratto di manutenzione Belmaro.pdf" (found in QA, where it named the
# English "Supply contract Belmaro" instead), and "List my contracts" lists it.
_SAME_WORD = (
    *_SAME_KIND,
    ("maintenance", "manutenzione", "wartung", "wartungsvertrag"),
    ("supply", "fornitura", "lieferung", "liefervertrag"),
    ("employee", "dipendente", "dipendenti", "mitarbeiter"),
    ("handbook", "manual", "manuale", "handbuch"),
    ("travel", "viaggio", "viaggi", "reise", "reisekosten"),
    ("expenses", "expense", "spese", "kosten"),
    ("price", "prezzo", "prezzi", "preis", "preise"),
    ("offer", "quote", "quotation", "offerta", "preventivo", "angebot"),
    ("order", "ordine", "bestellung"),
    ("delivery", "consegna", "lieferschein"),
    ("lease", "rental", "locazione", "affitto", "miete", "mietvertrag"),
    ("register", "registro", "verzeichnis"),
    ("network", "netzwerk"),
)


def _same_stems() -> dict[str, frozenset[str]]:
    out: dict[str, set[str]] = {}
    for group in _SAME_WORD:
        stems = {light_stem(w) for w in group}
        for s in stems:
            out.setdefault(s, set()).update(stems - {s})
    return {s: frozenset(others) for s, others in out.items()}


_SAME_STEMS = _same_stems()


def same_words(word: str) -> set[str]:
    """The words that mean the same as ``word`` in English, Italian and German (not its own
    forms)."""
    stem = light_stem(word)
    return {
        w
        for group in _SAME_WORD
        if any(light_stem(x) == stem for x in group)
        for w in group
        if light_stem(w) != stem
    }


def with_same_stems(stems: Iterable[str]) -> set[str]:
    """Stems and the stems of the words that mean the same in the other languages."""
    out = set(stems)
    for s in list(out):
        out |= _SAME_STEMS.get(s, frozenset())
    return out


def _kind_words(words: Iterable[str]) -> set[str]:
    """The kinds of document among words, also inside German compounds ("liefervertrag")."""
    return set().union(*map(_kinds_of, words))


# Remembered: every planner run calls it for each word of every file name (measured: 78% of a
# question's planning time in a library of 20,000 documents).
@functools.lru_cache(maxsize=1 << 16)
def _kinds_of(word: str) -> frozenset[str]:
    if word in _KIND_OF:
        return frozenset({_KIND_OF[word]})
    return frozenset(k for known, k in _KIND_OF.items() if len(known) >= 6 and word.endswith(known))


def named_scored(session: Session, question: str, where: Scope) -> list[tuple[float, Doc]]:
    """Files the question names, with how strongly, best first: its whole name (without the
    extension); every distinctive word of a name of two or more words; or a rare word of the
    name ("the contract with Arvento" names "Supply contract Arvento.docx"), weighted by how
    rare each word is among the names."""
    asked_text = f" {_plain(question)} "
    asked = set(asked_text.split())
    # Words of names and of the question are compared by their stems ("employees" names
    # "Employee handbook"; found in QA).
    # A word of a name in another language counts as the word asked ("maintenance" names
    # "manutenzione").
    asked_stems = with_same_stems(light_stem(w) for w in asked)
    docs = catalogue_docs(session, where, ready_only=False)
    words_of = {}
    df: dict[str, int] = {}
    for doc in docs:
        words = {w for w in _plain(catalogue.stem(doc.name)).split() if len(w) > 2}
        words_of[doc.id] = words - STOP_WORDS
        for s in {light_stem(w) for w in words_of[doc.id]}:
            df[s] = df.get(s, 0) + 1
    n = max(len(docs), 1)
    out: list[tuple[float, Doc]] = []
    for doc in docs:
        stem = _plain(catalogue.stem(doc.name))
        words = words_of[doc.id]
        stems = {light_stem(w) for w in words}
        hit = [w for w in words if light_stem(w) in asked_stems]
        hit_stems = {light_stem(w) for w in hit}
        weight = sum(math.log(1 + n / df[s]) for s in hit_stems)
        # The kind of document in another language counts too, a little (tells a contract from
        # an invoice of the same supplier when only the supplier's name is shared).
        same_kind = (_kind_words(words) & _kind_words(asked)) - _kind_words(hit)
        weight += 0.5 * len(same_kind)
        if len(stem) >= 4 and f" {stem} " in asked_text:
            score = 100.0 + len(stem)
        elif len(stems) >= 2 and len(hit_stems) == len(stems):
            score = STRONG_NAME + weight
        elif any(
            df[light_stem(w)] <= RARE and len(w) >= 4 and not w.isdigit() and not _kind_words([w])
            for w in hit
        ):
            # A rare word of the name and the kind of document ("the contract with Arvento")
            # name the file as clearly as its whole name; a rare word alone does not. The kind
            # of document itself is never the rare word (found in QA: "our policy on parental
            # leave" asked whether "Backup policy" or "Travel policy" was meant).
            kind = bool(_kind_words(words) & _kind_words(asked))
            score = weight + (STRONG_NAME if kind else 0.0)
        else:
            continue
        out.append((score, doc))
    out.sort(key=lambda sd: -sd[0])
    return out


def named(session: Session, question: str, where: Scope) -> list[Doc]:
    """The documents a question names most strongly. Several of equal strength mean the question
    could be about either (F9)."""
    scored = named_scored(session, question, where)
    if not scored:
        return []
    top = scored[0][0]
    return [d for s, d in scored if s >= top - 1e-9]


def keyword(
    session: Session,
    match: str,
    where: Scope,
    limit: int = 50,
    doc_ids: Sequence[str] | None = None,
) -> list[Found]:
    """The passages the keyword index ranks best for an FTS5 query, best first."""
    clauses = ["knowledge_search MATCH :match", "d.status = 'ready'"]
    params: dict[str, object] = {"match": match, "limit": limit}
    if where.only is not None:
        clauses.append("d.collection = :only")
        params["only"] = where.only
        if where.only in where.unlisted:
            return []
    for i, name in enumerate(sorted(where.off if where.only is None else ())):
        clauses.append(f"d.collection != :off{i}")
        params[f"off{i}"] = name
    if where.among is not None:
        clauses.append("d.id IN (SELECT value FROM json_each(:among))")
        params["among"] = json.dumps(sorted(where.among))
    for i, doc_id in enumerate(sorted(where.off_docs)):
        clauses.append(f"d.id != :offdoc{i}")
        params[f"offdoc{i}"] = doc_id
    if doc_ids is not None:
        if not doc_ids:
            return []
        marks = []
        for i, doc_id in enumerate(doc_ids):
            marks.append(f":id{i}")
            params[f"id{i}"] = doc_id
        clauses.append(f"d.id IN ({', '.join(marks)})")
    rows = session.execute(
        text(
            "SELECT p.id, p.doc_id, p.seq, p.page, p.place, p.text"  # noqa: S608 (values bound)
            " FROM knowledge_search"
            " JOIN knowledge_passages p ON p.id = knowledge_search.rowid"
            " JOIN knowledge_docs d ON d.id = p.doc_id"
            f" WHERE {' AND '.join(clauses)}"
            " ORDER BY bm25(knowledge_search) LIMIT :limit"
        ),
        params,
    ).all()
    docs = _docs_by_id(session, {r[1] for r in rows})
    return [Found(r[0], docs[r[1]], r[2], r[3], r[4], r[5]) for r in rows if r[1] in docs]


def _docs_by_id(session: Session, ids: Iterable[str]) -> dict[str, Doc]:
    wanted = list(ids)
    if not wanted:
        return {}
    rows = session.execute(select(*_doc_columns()).where(KnowledgeDoc.id.in_(wanted))).all()
    return {r[0]: _doc(r) for r in rows}


_BEFORE_NAMES = frozenset(
    "with from for by of named called to about con di da per del della mit von für bei an "
    "se ke ka ki".split()
)


def unknown_names(session: Session, question: str, where: Scope) -> list[str]:
    """Names in the question (capitalised words after its first) that appear nowhere in the
    library: a question about something the library has never seen cannot be answered from it
    (C5, T9), however well its other words match."""
    words = question.split()
    out = []
    for before, word in zip(words, words[1:], strict=False):
        clean = word.strip(".,;:!?()[]{}\"'«»“”‘’")
        if len(clean) < 4 or not clean[0].isupper() or not clean.isalpha():
            continue
        # A name stands after "with", "from", "for", "named"... ("the contract with Zorbex");
        # elsewhere a capital may only be a noun (German writes every noun so: "Dokumenten").
        if before.lower().strip(".,;:") not in _BEFORE_NAMES:
            continue
        if clean.lower() in STOP_WORDS or clean.isupper():
            continue
        if not keyword(session, f'"{clean.lower()}"', where, 1):
            out.append(clean)
    return out


def by_passage(session: Session, ids: Sequence[int]) -> list[Found]:
    """Passages by id, in that order (the meaning ranking)."""
    if not ids:
        return []
    rows = {
        r[0]: r
        for r in session.execute(
            select(
                KnowledgePassage.id,
                KnowledgePassage.doc_id,
                KnowledgePassage.seq,
                KnowledgePassage.page,
                KnowledgePassage.place,
                KnowledgePassage.text,
            ).where(KnowledgePassage.id.in_(list(ids)))
        ).all()
    }
    docs = _docs_by_id(session, {r[1] for r in rows.values()})
    out = []
    for pid in ids:
        r = rows.get(pid)
        if r is not None and r[1] in docs:
            out.append(Found(r[0], docs[r[1]], r[2], r[3], r[4], r[5]))
    return out


def by_meaning(
    session: Session,
    question: str,
    where: Scope,
    limit: int = 50,
    doc_ids: Sequence[str] | None = None,
) -> tuple[list[Found], float, str | None, float, list[str]] | None:
    """The passages closest in meaning that count as found, best first; the closeness and the
    document of the closest one; and the model's threshold for agreeing strongly. None when the
    search model is not installed (keyword search answers alone, C11)."""
    embedder = meaning.current()
    if embedder is None:
        return None
    allowed = {d.id for d in catalogue_docs(session, where)}
    if doc_ids is not None:
        allowed &= set(doc_ids)
    near = meaning.nearest(session, embedder, question, allowed, limit)
    best = near[0][1] if near else 0.0
    top = by_passage(session, [pid for pid, _ in near[:10]])
    relevant = float(getattr(embedder, "relevant", RELEVANT))
    found = by_passage(session, [pid for pid, score in near if score >= relevant])
    agree = float(getattr(embedder, "agree", AGREE))
    tops = list(dict.fromkeys(f.doc.id for f in top))[:3]
    return found, best, (tops[0] if tops else None), agree, tops


def merge(*rankings: Sequence[Found]) -> list[Found]:
    """Several rankings of passages as one, by reciprocal rank (B7): the keyword ranking and,
    once it exists, the meaning ranking. One ranking comes back as it is."""
    if len(rankings) == 1:
        return list(rankings[0])
    score: dict[int, float] = {}
    first: dict[int, Found] = {}
    for ranking in rankings:
        for place, found in enumerate(ranking):
            score[found.passage_id] = score.get(found.passage_id, 0.0) + 1.0 / (_K + place + 1)
            first.setdefault(found.passage_id, found)
    order = sorted(first, key=lambda pid: -score[pid])
    return [first[pid] for pid in order]


def newest_only(
    session: Session, found: Sequence[Found], keep: Iterable[str] = (), where: Scope | None = None
) -> list[Found]:
    """Of copies and versions of one document, only passages of the newest (C2), unless the
    question named that copy (``keep``). The newest is the newest the search may have (a newer
    TOP SECRET copy does not hide an older one, and is not found itself)."""
    groups = {f.doc.group_key for f in found if f.doc.group_key}
    if not groups:
        return list(found)
    stmt = select(*_doc_columns()).where(
        KnowledgeDoc.group_key.in_(groups), KnowledgeDoc.status == "ready"
    )
    rows = session.execute(_in_scope(stmt, where) if where is not None else stmt).all()
    newest: dict[str, Doc] = {}
    for doc in (_doc(r) for r in rows):
        key = doc.group_key or doc.id
        if key not in newest or doc.latest_key > newest[key].latest_key:
            newest[key] = doc
    kept = set(keep)
    return [
        f
        for f in found
        if f.doc.id in kept
        or not f.doc.group_key
        or newest.get(f.doc.group_key, f.doc).id == f.doc.id
    ]


START_PASSAGES = 3  # of a named file whose text lacks the question's words


def _start_of(session: Session, doc_ids: Sequence[str]) -> list[Found]:
    """The first passages of each file, its summary and overview first (they come before its
    pages), in their order."""
    ids: list[int] = []
    for doc_id in doc_ids:
        ids += list(
            session.scalars(
                select(KnowledgePassage.id)
                .where(KnowledgePassage.doc_id == doc_id)
                .order_by(KnowledgePassage.seq)
                .limit(START_PASSAGES)
            )
        )
    return by_passage(session, ids)


def boosted(found: Sequence[Found], earlier: Iterable[str]) -> list[Found]:
    """Files used for the previous answer move up a few places, but keep no place they did not
    earn (C10: a boost, not a lock)."""
    used = set(earlier)
    if not used:
        return list(found)
    order = sorted(
        range(len(found)), key=lambda i: i - (BOOST if found[i].doc.id in used else 0) + i * 1e-6
    )
    return [found[i] for i in order]


def _newest_named(docs: Sequence[Doc], question: str) -> list[str] | None:
    """The ready files a question names, one of each document: the newest of its copies and
    versions, unless the question names a version ("v2", "version 2") (C2)."""
    ready = [d for d in docs if d.status == "ready"]
    if not ready:
        return None
    asked = question.lower()
    chosen = [
        d
        for d in ready
        if d.version and re.search(rf"\b(?:v|version|ver)\s*{re.escape(d.version)}\b", asked)
    ]
    if chosen:
        return [d.id for d in chosen]
    newest: dict[str, Doc] = {}
    for d in ready:
        key = d.group_key or d.id
        if key not in newest or d.latest_key > newest[key].latest_key:
            newest[key] = d
    return [d.id for d in newest.values()]


def search(
    session: Session,
    question: str,
    where: Scope,
    previous: str | None = None,
    earlier_docs: Iterable[str] = (),
    limit: int = 50,
    extra_stop: Iterable[str] = (),
    narrow: bool = True,
    use_meaning: bool = True,
) -> Result:
    """The best passages for a question in the whole library (in scope), best first.
    ``narrow``: a file the question names narrows the search to it (not for "find all")."""
    scored = named_scored(session, question, where)
    top = scored[0][0] if scored else 0.0
    follow_up = bool(previous) and is_follow_up(question)
    if follow_up and top < STRONG_NAME:
        # A follow-up that names no file of its own stays with the file the question before it
        # named (found in QA: "And the notice period?" after a question about the Northwind
        # contract answered from another contract's notice period). One it names moves to it.
        before = named_scored(session, f"{previous} {question}", where)
        if before and before[0][0] >= STRONG_NAME:
            scored, top = before, before[0][0]
    result = Result(named=[d for s, d in scored if s >= top - 1e-9])
    # Only a file named clearly narrows the search: one word of a name ("tasks" in a question
    # about tasks in every file) does not.
    narrow = narrow and top >= STRONG_NAME
    asked = f"{previous} {question}" if follow_up else question
    # A file the question names narrows the search to it (two of equal strength: both).
    only = _newest_named(result.named, asked) if narrow else None
    # Named in another language: its words are searched in that language too, in the file and
    # for B8's comparison (found in QA: "the Belmaro maintenance contract" and its Italian file).
    across = bool(only) and named_across(asked, [d for d in result.named if d.id in (only or [])])
    match = match_query(asked, extra_stop, across=across)
    found = keyword(session, match, where, limit, only) if match else []
    if only and not found:
        # Named, but its passages lack the question's words (another language: "annual fee" in
        # a contract that says "canone annuo"): the named file's own passages first, from its
        # summary on, then the best of the whole library (found in QA: the named file was
        # dropped for the whole library, and the answer came from another file).
        found = _start_of(session, only) + (keyword(session, match, where, limit) if match else [])
    if match and only:  # B8 compares the files each search puts first in the whole library
        overall = keyword(session, match, where, 30)
    else:
        overall = found
    tops = list(dict.fromkeys(f.doc.id for f in overall))[:3]
    result.keyword_top = tops[0] if tops else None
    result.keyword_tops = tops
    rankings: list[Sequence[Found]] = [found] if found else []
    close = by_meaning(session, asked, where, limit) if use_meaning else None
    if close is not None:
        result.meaning_used = True
        near, result.closeness, result.meaning_top, result.agree, result.meaning_tops = close
        if only:
            near = [f for f in near if f.doc.id in only] or near
        if near:
            rankings.append(near)
    if not rankings:
        return result
    merged = newest_only(session, merge(*rankings), keep=only or (), where=where)
    result.found = boosted(merged, earlier_docs)
    return result


def pick(found: Sequence[Found], room_chars: int, most: int = 6, per_doc: int = 3) -> list[Found]:
    """The passages that go to the AI: best first, at most ``most`` and ``per_doc`` from one
    document, within ``room_chars`` (B9). Starting values from the spec: 3 to 6, at most 3."""
    chosen: list[Found] = []
    used = 0
    count: dict[str, int] = {}
    for f in found:
        if len(chosen) >= most:
            break
        if count.get(f.doc.id, 0) >= per_doc:
            continue
        cost = len(f.text) + 40
        if chosen and used + cost > room_chars:
            continue
        chosen.append(f)
        used += cost
        count[f.doc.id] = count.get(f.doc.id, 0) + 1
    return chosen


def spread(found: Sequence[Found], room_chars: int, most: int = 8) -> list[Found]:
    """For a question across many files: the best passage of as many files as fit."""
    return pick(found, room_chars, most=most, per_doc=1)


def matching_docs(found: Sequence[Found]) -> list[Doc]:
    """The documents of the passages found, best first, each once."""
    seen: dict[str, Doc] = {}
    for f in found:
        seen.setdefault(f.doc.id, f.doc)
    return list(seen.values())
