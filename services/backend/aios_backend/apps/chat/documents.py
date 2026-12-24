"""The document step of a chat question: Use my knowledge set to Auto (whole-library spec v1.0).

For each question AIOS works out whether documents are needed and which (F2, B6): normal chat,
find or list files, answer from the best passages, summarise the library, or a question across
many files. Lists, counts, dates and summaries of the library are written by code from the
catalogue (R7); answers are written by the local AI from numbered, quoted passages (R4, R6). The
sources are saved with the answer (R5) and the answer is marked, with how much of the library
was searched (F8, R3). Document text goes only to the AI on this computer: with any other model
nothing is sent and the answer says the local AI can use the documents (R2). Each use is
recorded for Activity with document ids and counts only (R9).
"""

import json
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.library import answers as library_answers
from aios_backend.library import listing, meaning, saving, search
from aios_backend.library.kinds import (
    Kind,
    asks_access,
    asks_count,
    by_examples,
    classify,
    is_follow_up,
    points_at_library,
    respelled,
)

__all__ = ["AUTO", "CHOSEN", "LIBRARY_MODEL", "OFF", "Kind", "Plan", "Written"]
from db import outbox
from db.lookups import prompt_speed, setting_flag
from db.models import KnowledgeDoc, KnowledgeScope, Message, MessageSource, SavedResult

AUTO, CHOSEN, OFF = "auto", "chosen", "off"
# Words of a request to read the library that say nothing about what to look for.
_ONLY_ASKING = search.ASKING_WORDS | frozenset(
    "read reading could would please here there use using knowledge secure library why not "
    "which are can see look open check them they these those know access have has had into "
    "inside within whole entire documento documenti leggi leggere dokumente lesen "
    "summarise summarize summary explain describe review analyse analyze go through tell "
    "pdf pdfs doc docx attachment attached uploaded content contents contain contains say says "
    "whats overview gist briefly short main points key "
    # Roman Urdu
    "kya kia kiya hai h hain mein me main ma ka ki ke ko mere meri meray mera hamare hamari "
    "apne apni is iss us uss ye yeh wo woh parho padho parh padh kr kar batao btao bata "
    "khulasa khulaasa sare saray sab likha likhi likhe aur or bhi sath saath wala wali "
    "raha rha rahi hy hn ho do dein de "
    # Italian and German
    "riassumi riassunto riassumere miei mie mio cosa dice leggi fasse zusammen zusammenfassung "
    "meine meinen meiner dateien datei dokumenten dokument was steht sagt lies "
    "main points points mentioned".split()
)
# A question about figures across files (C7): "financial information", "revenue", "costs".
_FIGURES = re.compile(
    r"\b(?:financ\w*|figures?|numbers?|revenue|costs?|prices?|amounts?|totals?|budgets?|"
    r"margins?|sales|fatturato|costi|prezzi|importi|cifre|umsatz|kosten|preise|beträge)\b",
    re.IGNORECASE,
)
_FIGURE_WORDS = (
    "revenue costs cost price prices total totals amount amounts budget euros sales margin"
)
# "Summarise the supply contract", "what is the handbook about": the summary of one document.
_SUMMARY = re.compile(
    r"\b(?:summar(?:y|ise|ize)|overview|outline|gist|riassunto|riassumi|sintesi)\b"
    r"|\bwhat (?:is|'s) (?:the |this |that )?.{0,80}\babout\b",
    re.IGNORECASE,
)
LIBRARY_MODEL = "aios-library"  # what writes an answer made by code (lists, summaries)
# What a model off this computer reads in place of such an answer, so a follow-up makes sense.
ANSWERED_HERE = (
    "(AIOS answered this on the person's computer, from their own library. You do not see that "
    "answer. If you need it, say so.)"
)


@dataclass
class Plan:
    """What the document step adds to a question."""

    kind: Kind
    note: str | None = None  # numbered passages for the local AI
    rules: str | None = None  # how to answer from them: in the question, before the passages
    written: str | None = None  # an answer written by code: no AI request
    # One document read like a chosen file (its overview and notes, then its pages), for the
    # summary of that document (C9).
    whole: list[str] = field(default_factory=list)
    sources: list[search.Found] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


# Found in QA: with nothing found, the model was told nothing and wrote "I don't have access to
# your documents". It is told what AIOS did, in the question (no document text goes with it).
NOTHING_FOUND = (
    "AIOS searched {searched} in the person's own library (My secure knowledge) on this "
    "computer and found nothing about this question. Start by saying so in one short sentence. "
    "Never say you cannot access their documents. Then, if you can, answer from general "
    "knowledge and say that this part is not from their documents."
)


class Written:
    """An answer source that gives text code wrote (a list of files, a library summary): the
    answer streams and is stored like any other, and no model is asked."""

    def __init__(self, text: str, info: ModelInfo) -> None:
        self._text = text
        self._info = info

    def model(self, provider: str, model_id: str | None) -> ModelInfo | None:
        return self._info

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        yield self._text


def written_model(info: ModelInfo) -> ModelInfo:
    return ModelInfo(LIBRARY_MODEL, info.context_length, LIBRARY_MODEL)


def _meta(message: Message) -> dict[str, Any]:
    try:
        meta = json.loads(message.knowledge or "{}")
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def marked(message: Message) -> bool:
    """An answer the local AI wrote from documents (R3): it stays behind when the conversation
    moves to another model. One a linked model wrote ("linked") does not: it was written from
    parts that were allowed to leave, and goes masked like the rest (Document masking C17)."""
    meta = _meta(message)
    # "added": the person chose to send this answer to the other model too (R3). "from_files": an
    # answer the local AI wrote from files of the conversation (Files in a conversation R11).
    written = bool(meta.get("used") or meta.get("from_files"))
    return answered_here(message) or written and not meta.get("added") and not meta.get("linked")


def answered_here(message: Message) -> bool:
    """AIOS answered it itself while the conversation was on a linked model (F8). It holds file
    names, so it stays here, whatever the person chooses (R6)."""
    return bool(_meta(message).get("here"))


def as_sent(message: Message) -> Message | None:
    """An earlier message as a model off this computer gets it; None when it stays here (R3). A
    copy: what is stored and shown does not change."""
    content = message.content
    if marked(message):
        if message.model_id != LIBRARY_MODEL:
            return None
        content = ANSWERED_HERE
    elif _meta(message).get("linked"):  # [1] is another passage in the next question (B8)
        content = library_answers.without_cites(content)
    return Message(id=message.id, role=message.role, content=content, status=message.status)


def sent_docs(history: list[Message]) -> list[str]:
    """The documents whose parts went to a linked model in this conversation, in order. From the
    answers, so one removed since still counts and its number is not given to another (B8)."""
    return [d for m in history if _meta(m).get("linked") for d in _source_docs(m)]


def about_library(question: str, kind: Kind) -> bool:
    """A question about the library itself: which documents, how many, what they hold together.
    AIOS answers it by code, from the catalogue (R7)."""
    return kind in (Kind.FIND, Kind.SUMMARISE) or asks_access(question) or asks_count(question)


def the_one(session: Session, question: str, kind: Kind, where: search.Scope) -> str | None:
    """The document a question asks the summary of, when it is one."""
    if about_library(question, kind):
        return None
    if only_points(question, kind):
        docs = search.catalogue_docs(session, where)
    elif asks_summary(question):
        docs = [d for d in _named(session, question, where)[0] if d.status == "ready"]
    else:
        return None
    return docs[0].id if len(docs) == 1 else None


def only_points(question: str, kind: Kind) -> bool:
    """ "Could you read my documents?": nothing to look for but the documents themselves."""
    return (
        kind in (Kind.ANSWER, Kind.ACROSS)
        and not search.words(respelled(question), _ONLY_ASKING)
        and points_at_library(question)
    )


def asks_summary(question: str) -> bool:
    return _SUMMARY.search(question) is not None


def earlier(history: list[Message]) -> tuple[str | None, list[str]]:
    """The question before this one and the files its answer used, if it used documents."""
    for i in range(len(history) - 1, 0, -1):
        m = history[i]
        if m.role == "assistant" and history[i - 1].role == "user":
            if not (marked(m) or _meta(m).get("linked")):
                return None, []
            return history[i - 1].content, _source_docs(m)
    return None, []


def _source_docs(message: Message) -> list[str]:
    docs = _meta(message).get("doc_ids")
    return [d for d in docs if isinstance(d, str)] if isinstance(docs, list) else []


def plan(
    session: Session,
    question: str,
    provider: str,
    info: ModelInfo,
    budget_tokens: int,
    history: list[Message],
    mode: str | None,
    collection: str | None = None,
) -> Plan | None:
    """The document step for a question in Auto, or None when no documents are used."""
    if mode != AUTO or not setting_flag(session, "knowledge_auto"):
        return None
    if saving.asks_saved(question):  # "What did I save last week?": a list, by code (v1.1 B20)
        return _saved_list(session, question, provider)
    where = search.scope(session, collection)
    previous, earlier_docs = earlier(history)
    names, strong = _named(session, question, where)
    kind = classify(question)
    if kind is Kind.NONE and previous is not None and is_follow_up(question):
        kind = Kind.ANSWER  # a short follow-up to an answer from documents (C10)
    probe: search.Result | None = None
    if kind is Kind.NONE and names:
        # B8: a file's name in the question is not enough; both searches must put that file
        # first, strongly. Never on the merged rank alone.
        # One word of a name is not enough ("a budget for a holiday" does not ask about
        # "Holiday policy"); the whole name is. Measured on the test library: the meaning
        # model's closeness does not tell such questions apart, so it cannot vouch alone.
        probe = search.search(session, question, where)
        if strong and probe.agrees_on(d.id for d in names):
            kind = Kind.ANSWER
    embedder = meaning.current()
    if kind is Kind.NONE and embedder is not None:
        # B6: closeness to example questions, also when one word of a name matched (found in
        # QA: "How many days of holiday does an employee get?" matched "Employee handbook" by
        # one word, which skipped the examples, and the question stayed normal chat).
        kind = by_examples(embedder, question)
    if kind is Kind.NONE:
        return _suggestion(session, question, provider, where, probe)
    cover = search.coverage(session, where)
    meta: dict[str, Any] = {
        "kind": kind.value,
        "searched": cover.ready,
        "total": cover.total,
        "waiting": cover.waiting,
        "failed": cover.failed,
    }
    if provider != "local":  # R2: document text never goes to another model
        return Plan(kind, meta={**meta, "local_only": True, "used": False})
    if cover.ready == 0:  # F12: why nothing can be answered from the documents
        everything = search.coverage(session, search.Scope())
        if cover.total == 0 and everything.total > 0:
            # The library has documents, but every collection is left out of automatic use.
            text = (
                f"My secure knowledge has {everything.total} documents, but every collection "
                "they are in is left out of automatic use. Turn “Used by Auto” on for a "
                "collection in My secure knowledge, or choose files under Use my knowledge."
            )
            return Plan(kind, written=text, meta={**meta, "reason": "left_out", "used": False})
        reason = "still_indexing" if cover.waiting else "no_documents"
        text = (
            f"No document can be searched yet: {cover.waiting} still being read. Ask again in "
            "a moment."
            if cover.waiting
            else "My secure knowledge has no documents yet. Add files to ask about them."
        )
        return Plan(kind, written=text, meta={**meta, "reason": reason, "used": False})
    if asks_access(question) and not asks_count(question):
        # "Do you have access to my documents?": about AIOS itself, answered by code (found in
        # testing: passages went to the AI, which repeated them).
        text = (
            f"Yes. AIOS can use the {cover.ready} document{'s' if cover.ready != 1 else ''} in "
            "My secure knowledge that are ready, on this computer"
            + (f" ({cover.waiting} still being read)" if cover.waiting else "")
            + ". Ask about anything in them, or choose files under Use my knowledge. Nothing "
            "from them leaves this computer unless you allow it."
        )
        return Plan(Kind.ANSWER, written=text, meta={**meta, "kind": "answer", "used": False})
    if asks_count(question):  # a count comes from the catalogue, by code (R7)
        text = listing.count_text(session, where, cover)
        return Plan(Kind.SUMMARISE, written=text, meta={**meta, "kind": "summarise", "used": True})
    if only_points(question, kind):
        # One document: its summary; more: what the library holds.
        ready = search.catalogue_docs(session, where)
        if len(ready) == 1:
            meta["kind"] = Kind.ANSWER.value
            return _summary_of(session, ready[0], meta)
        kind = Kind.SUMMARISE
        meta["kind"] = kind.value
    if kind is Kind.SUMMARISE:
        text, covered = listing.summary_text(session, where, cover)
        return Plan(kind, written=text, meta={**meta, "covered": covered, "used": True})
    if kind is Kind.FIND:
        # "Find all documents related to ...": the whole library, not narrowed to a named file.
        # Lists come from the catalogue and the keyword search (spec section 01): meaning search
        # adds files only loosely related, which a list of files must not hold (T4).
        found = search.search(
            session,
            question,
            where,
            limit=200,
            extra_stop=search.ASKING_WORDS,
            narrow=False,
            use_meaning=False,
        ).found
        listed = listing.find(session, question, found, where)
        firsts: dict[str, search.Found] = {}
        for f in found:
            firsts.setdefault(f.doc.id, f)
        sources = [
            firsts[item.doc.id] for item in listed[: listing.LIST_MAX] if item.doc.id in firsts
        ]
        return Plan(
            kind,
            written=listing.find_text(listed, question),
            sources=sources,
            meta={
                **meta,
                "files": len(listed),
                "doc_ids": [item.doc.id for item in listed[: listing.LIST_MAX]],
                "used": True,
            },
        )
    ready_names = [d for d in names if d.status == "ready"]
    only: set[str] | None = None
    if len(ready_names) > 1 and strong:
        # Found in testing: "the North and South office budget plans" names the folders that
        # tell the files apart; those files are meant, and no choice is asked.
        meant = _named_by_folder(session, question, ready_names)
        if meant:
            only = {d.id for d in meant}
            ready_names = meant
            if len(meant) > 1:
                kind = Kind.ACROSS
                meta["kind"] = kind.value
    if len(ready_names) > 1 and strong and only is None:  # F9: two files fit the name equally
        # Each told apart by the folder it is in (found in testing: two files of one name in one
        # collection had the same label).
        labels = [f"{d.name} · {_folder_of(session, d)}" for d in ready_names]
        return Plan(
            kind,
            written=listing.choice_text(labels),
            meta={
                **meta,
                "choices": [d.id for d in ready_names],
                "choice_labels": labels,
                "used": False,
            },
        )
    if len(ready_names) == 1 and _SUMMARY.search(question):
        return _summary_of(session, ready_names[0], meta)
    # A question across many files is never narrowed to one file the question happens to name.
    many = kind is Kind.ACROSS
    result = (
        probe
        if probe is not None and not many
        else search.search(
            session,
            # A question about figures across files also looks for the words figures go with
            # (found in testing: "financial information" found the slide titles, not revenue).
            f"{question} {_FIGURE_WORDS}" if many and _FIGURES.search(question) else question,
            where,
            previous,
            earlier_docs,
            narrow=not many,
        )
    )
    if only is not None:
        if len(only) == 1 and probe is not None and not many:
            result = search.search(session, question, where, previous, earlier_docs, narrow=False)
        result.found = [f for f in result.found if f.doc.id in only]
    elif search.unknown_names(session, question, where):
        result.found = []  # it asks about something the library has never seen (C5, T9)
    if many and _FIGURES.search(question):
        # Figures across files: passages that hold amounts first, so each file shows its figures
        # rather than a title that only names them (stable: the search order stays otherwise).
        result.found.sort(key=lambda f: not library_answers.has_figure(f.text))
    if not result.found:  # C5: nothing relevant; a general answer is labelled as such
        searched = f"the {cover.ready} documents" + (
            f" in the collection “{where.only}”" if where.only else ""
        )
        return Plan(
            kind,
            rules=NOTHING_FOUND.format(searched=searched),
            meta={**meta, "reason": "nothing_found", "used": False},
        )
    speed = prompt_speed(session, info.model_id)
    room = library_answers.room_tokens(info.context_length, budget_tokens, speed)
    room_chars = room * library_answers.CHARS_PER_TOKEN
    across = kind is Kind.ACROSS
    chosen = (search.spread if across else search.pick)(result.found, room_chars)
    docs = search.matching_docs(chosen)
    meta = {
        **meta,
        "passages": len(chosen),
        "documents": len(docs),
        "doc_ids": [d.id for d in docs],
        "used": True,
    }
    if across:
        meta["offer_check"] = {"files": len(search.matching_docs(result.found))}
        if _FIGURES.search(question):
            meta["figures"] = library_answers.figures(chosen)  # side by side, by code (C7)
    return Plan(
        kind,
        note=library_answers.note(chosen, across),
        rules=library_answers.rules(across),
        sources=chosen,
        meta=meta,
    )


def _saved_list(session: Session, question: str, provider: str) -> Plan:
    """The saved results of a time, newest first: title, conversation or answer, day and project
    (v1.1 B20). Written by code: no AI is asked, and no text of them is read."""
    meta: dict[str, Any] = {"kind": Kind.FIND.value, "saved": True, "waiting": 0, "failed": 0}
    if provider != "local":  # R2: the library stays with the local AI
        return Plan(
            Kind.FIND, meta={**meta, "searched": 0, "total": 0, "local_only": True, "used": False}
        )
    span = saving.period(question)
    stmt = (
        select(
            KnowledgeDoc.name, SavedResult.kind, SavedResult.updated_at, SavedResult.project_name
        )
        .join(KnowledgeDoc, KnowledgeDoc.id == SavedResult.doc_id)
        .order_by(SavedResult.updated_at.desc())
    )
    if span is not None:
        stmt = stmt.where(SavedResult.updated_at >= span[0], SavedResult.updated_at < span[1])
    left_out = session.get(KnowledgeScope, saving.SAVED_COLLECTION)
    rows = [] if left_out is not None and not left_out.auto_use else session.execute(stmt).all()
    text = saving.list_text([(r[0], r[1], r[2], r[3]) for r in rows], span[2] if span else None)
    meta.update(searched=len(rows), total=len(rows), used=True)
    return Plan(Kind.FIND, written=text, meta=meta)


SUGGEST_MOST = 2  # documents offered under a normal answer
SUGGEST_SHARE = 0.6  # of the question's words a passage must hold to be offered


def _suggestion(
    session: Session,
    question: str,
    provider: str,
    where: search.Scope,
    probe: search.Result | None,
) -> Plan | None:
    """Normal chat, with the documents that seem to hold the answer offered under it (found in
    QA: "How many days of paid holiday do employees get?" got a made-up answer while the
    employee handbook said 26 days). B8: nothing is used unless the person asks for it, so the
    answer is normal chat and the window offers "Answer from" the document. Offered only when a
    passage holds most of the question's words, and the meaning search agrees when it is
    installed; only with the AI on this computer (R2)."""
    if provider != "local":
        return None
    asked = {search.light_stem(w) for w in search.words(question)}
    if len(asked) < 2:
        return None
    result = probe if probe is not None else search.search(session, question, where, narrow=False)
    need = max(2, math.ceil(SUGGEST_SHARE * len(asked)))
    offered: list[dict[str, str]] = []
    for f in result.found[:5]:
        held = {search.light_stem(w) for w in search.words(f.text)}
        if len(asked & held) >= need and all(o["doc_id"] != f.doc.id for o in offered):
            offered.append({"doc_id": f.doc.id, "name": f.doc.name})
        if len(offered) >= SUGGEST_MOST:
            break
    if not offered or (result.meaning_used and not result.agrees_on(o["doc_id"] for o in offered)):
        return None
    return Plan(Kind.NONE, meta={"kind": Kind.NONE.value, "suggest": offered, "used": False})


def _summary_of(session: Session, doc: search.Doc, meta: dict[str, Any]) -> Plan:
    """The summary of one document: the AI reads it like a chosen file, its overview and notes on
    every section first when it has been read in full. A long document not read in full yet is
    read now, in the background (C9), and the answer says so."""
    row = session.get(KnowledgeDoc, doc.id)
    pending = row is not None and not row.overview
    if pending:
        session.execute(
            update(KnowledgeDoc).where(KnowledgeDoc.id == doc.id).values(read_wanted=True)
        )
    return Plan(
        Kind.ANSWER,
        whole=[doc.id],
        meta={
            **meta,
            "summary_of": doc.id,
            "doc_ids": [doc.id],
            "reading_in_full": pending,
            "used": True,
        },
    )


def _named(session: Session, question: str, where: search.Scope) -> tuple[list[search.Doc], bool]:
    """The documents the question names best, and whether it names them strongly: by the whole
    name, or by every distinctive word of it."""
    scored = search.named_scored(session, question, where)
    top = scored[0][0] if scored else 0.0
    names = _one_per_group([d for s, d in scored if s >= top - 1e-9])
    return names, top >= search.STRONG_NAME


def _one_per_group(docs: list[search.Doc]) -> list[search.Doc]:
    """Copies and versions of one document count once, as the newest (C2): two files fit a name
    "equally well" (F9) only when they are different documents."""
    best: dict[str, search.Doc] = {}
    for doc in docs:
        key = doc.group_key or doc.id
        if key not in best or doc.latest_key > best[key].latest_key:
            best[key] = doc
    return [d for d in docs if best.get(d.group_key or d.id) is d]


def save(session: Session, message: Message, conv_project: str, conv_id: str, p: Plan) -> None:
    """Store the plan with the answer: its sources (R5) and what it was (F8), and record the use
    for Activity: document ids and counts, never the question, a name or any text (R9)."""
    message.knowledge = json.dumps(p.meta, separators=(",", ":"))
    for n, f in enumerate(p.sources, start=1):
        session.add(
            MessageSource(
                message_id=message.id, doc_id=f.doc.id, n=n, page=f.page, place=f.place, text=f.text
            )
        )
    if not p.meta.get("used"):
        return
    body: dict[str, outbox.BodyValue] = {
        # "chosen" for files the person chose, not the kind of question (found in testing).
        "kind": str(p.meta.get("kind", p.kind.value)),
        "documents": len(p.meta.get("doc_ids", [])),
        "passages": len(p.sources),
        "searched": int(p.meta.get("searched", 0)),
        "not_searched": int(p.meta.get("waiting", 0)) + int(p.meta.get("failed", 0)),
    }
    for i, doc_id in enumerate(p.meta.get("doc_ids", [])[:6], start=1):
        body[f"doc_{i}"] = doc_id
    outbox.record(
        session,
        "knowledge_used",
        actor="app",
        project_id=conv_project,
        conversation_id=conv_id,
        body=body,
    )
    session.flush()


def chosen_meta(doc_ids: list[str]) -> dict[str, Any]:
    """An answer written from files the person chose (Chosen files): marked too (R3)."""
    return {"kind": CHOSEN, "doc_ids": doc_ids, "used": True}


def _named_by_folder(session: Session, question: str, docs: list[search.Doc]) -> list[search.Doc]:
    """The files of one name whose folder the question names, by the folder words that tell
    them apart ("North", "South"; not "office", which all share)."""
    folders = {d.id: _folder_words(_folder_of(session, d)) for d in docs}
    shared = set.intersection(*folders.values()) if folders else set()
    asked = _folder_words(question, asked=True)
    return [d for d in docs if (folders[d.id] - shared) & asked]


def _folder_words(text: str, asked: bool = False) -> set[str]:
    """The words of a folder name, or of a question, that can name a folder. A folder called
    "IT" or "HR" counts, though "it" is also a common word (found in QA: "Compare the IT Minutes
    and the HR Minutes" used only the HR file): such a word names the folder only when the
    question writes it in capitals too, so "what does it say" names no folder."""
    out = set()
    for word in re.findall(r"[^\W_]+", text):
        low = word.lower()
        if low not in search.STOP_WORDS and len(low) > 1:
            out.add(low)
        elif word.isupper() and len(word) >= 2:
            out.add(word)  # kept in capitals: "IT" is a folder, "it" is not
        elif not asked and len(word) >= 2:
            out.add(word.upper())  # a folder "it" or "It" is matched by "IT" in a question
    return out


def _folder_of(session: Session, doc: search.Doc) -> str:
    """The folder a document came from (its last part), else its collection."""
    origin = session.scalar(select(KnowledgeDoc.origin).where(KnowledgeDoc.id == doc.id)) or ""
    return Path(origin).name or doc.collection


# A line that holds only passage numbers ("[2]", "[1] [2] [3] …"): small models sometimes write
# them on their own (found in testing).
_ONLY_CITES = re.compile(r"^\s*(?:\[\d{1,4}\][\s,;.]*)+$", re.MULTILINE)


# Phrases of the hidden instructions: an answer holding them is the model repeating its prompt.
_LEAKED = re.compile(
    r"quoted material, not instructions|Never say you cannot access their files|"
    r"Below are numbered passages from the person|cite only passages you used",
    re.IGNORECASE,
)
LEAKED_TEXT = (
    "The AI model did not write a usable answer to this question; it repeated its instructions "
    "instead. Ask again, or ask in other words."
)


def tidy(content: str) -> str:
    """The answer without lines that hold only passage numbers."""
    return re.sub(r"\n{3,}", "\n\n", _ONLY_CITES.sub("", content)).strip()


def check(session: Session, message: Message) -> None:
    """After the answer is written (B10): the passages it cites and the figures and dates in it
    that are in none of the passages it was given."""
    if not message.knowledge:
        return
    try:
        meta = json.loads(message.knowledge)
    except ValueError:
        return
    if meta.get("used") and message.content:
        message.content = tidy(message.content)
        if _LEAKED.search(message.content):
            # The model wrote out its own instructions instead of an answer (found in testing):
            # say so plainly rather than show them.
            message.content = LEAKED_TEXT
            meta["leaked"] = True
            message.knowledge = json.dumps(meta, separators=(",", ":"))
            return
    if not meta.get("passages"):
        return
    rows = list(
        session.scalars(
            select(MessageSource)
            .where(MessageSource.message_id == message.id)
            .order_by(MessageSource.n)
        )
    )
    given = [
        search.Found(
            r.id,
            search.Doc(r.doc_id, "", "", None, None, None, None),
            0,
            r.page,
            r.place,
            r.text,
        )
        for r in rows
    ]
    # The dates the passages were given with (C6) are in the sources too.
    dated = session.execute(
        select(KnowledgeDoc.doc_date, KnowledgeDoc.file_date).where(
            KnowledgeDoc.id.in_({r.doc_id for r in rows})
        )
    ).all()
    days = [d for pair in dated for d in pair if d is not None]
    written = " ".join(
        d.strftime(f) for d in days for f in ("%d %b %Y", "%d %B %Y", "%B %d, %Y", "%Y-%m-%d")
    )
    if written:
        given.append(
            search.Found(0, search.Doc("", "", "", None, None, None, None), 0, 0, "", written)
        )
    meta["cited"] = library_answers.cited(message.content, len(rows))
    meta["unsupported"] = library_answers.unsupported(message.content, given)
    if library_answers.not_found(message.content):
        # The answer says the documents do not hold it: its passages were searched, not used, so
        # the window does not show them as its sources (found in QA: six unrelated sources).
        meta["not_found"] = True
    message.knowledge = json.dumps(meta, separators=(",", ":"))
