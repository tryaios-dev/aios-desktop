"""The door: the only code that hands text of My secure knowledge to a request for a linked AI
model (Document masking specs v1.0, B1, R1; ADR 0023).

It takes passage ids and gives their text back only when every gate holds, checked here each time:

1. its security level lets it go to a linked model (RESTRICTED or GENERAL RELEASE, ``levels``),
   and the organisation does not keep documents here (R2, C13);
2. the project is not Restricted (R3, D2);
3. the document is not held back: no password, key or health details, unless the person released
   it, and not kept here by hand (R4);
4. its private details were found by the detector in use (R5).

What it gives is the text without the line that names the file, under a plain label ("Document 1,
page 4"), with the private details found in it. Masking comes after, over the whole request at
once (``privacy.mask``), so a value has one placeholder everywhere (R7).

It is in ``library`` and not in ``apps/knowledge``, because chat uses it and apps never import each
other; the reader moved here for the same reason.
"""

import json
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from aios_backend.library import levels
from aios_backend.privacy import documents, rules
from db.models import ChatFile, KnowledgeDoc, KnowledgeFind, KnowledgePassage

ROOM_TOKENS = 8_000  # library text for a question, whatever the model's room (R6)


class Refused(Exception):
    """A gate is closed, or a passage is gone. ``reason``: which (never a name or text)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Page:
    """A passage as it may leave, before masking."""

    passage_id: int
    doc_id: str
    name: str  # shown on this computer only (B8)
    place: str
    label: str
    text: str
    finds: tuple[tuple[int, int, str], ...]
    file: bool = False  # a file of the conversation: ``doc_id`` is its id
    # GENERAL RELEASE: its names go as written, unless the request hides them for another reason
    # (Security levels R8). Everything else in it is hidden as always.
    names_go: bool = False


@dataclass
class Opened:
    pages: list[Page] = field(default_factory=list)
    # The private details of the whole documents (value -> kind), also those of other pages: a
    # name in full on page 1 hides "Ms Bianchi" on page 4 (B9, B11).
    known: dict[str, str] = field(default_factory=dict)
    # The person's corrections (F5): always hidden, and not a private detail.
    hide: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()


def head(name: str, place: str) -> str:
    """The first line of a passage: the file and the place, for search and for the local AI. It
    never goes to a linked model (B8)."""
    return f"{name} · {place}\n"


def body(name: str, place: str, text: str) -> str:
    """A passage without its first line."""
    first = head(name, place)
    return text.removeprefix(first) if text.startswith(first) else text.partition("\n")[2]


def held_back(held: str | None, released: bool, kept: bool) -> list[str]:
    """Why a document stays here until the person decides; empty when nothing holds it back."""
    return (["kept"] if kept else []) + (held.split(",") if held and not released else [])


def refusals(session: Session, doc_ids: Collection[str], restricted: bool) -> dict[str, str]:
    """For each of these documents that may not leave, the first gate that is closed."""
    rows = session.execute(
        select(
            KnowledgeDoc.id,
            KnowledgeDoc.status,
            KnowledgeDoc.detector,
            KnowledgeDoc.held,
            KnowledgeDoc.released,
            KnowledgeDoc.kept,
        ).where(KnowledgeDoc.id.in_(list(doc_ids)))
    ).all()
    level = levels.of_docs(session, doc_ids)
    out = dict.fromkeys(doc_ids, "removed")
    now = documents.version()
    for doc_id, status, detector, held, released, kept in rows:
        back = held_back(held, released, kept)
        if rules.documents_locked():
            out[doc_id] = "locked"
        elif restricted:
            out[doc_id] = "restricted"
        elif back:
            out[doc_id] = back[0]
        elif not levels.allows(level[doc_id], levels.LINKED):
            out[doc_id] = "level"
        elif status != "ready" or detector != now:
            out[doc_id] = "unchecked"
        else:
            del out[doc_id]
    return out


def files_refusal(restricted: bool) -> str | None:
    """Why no file of a conversation may leave: the first two gates. A file has no collection and
    is not held back; Allow once names it, and a password in it is hidden (C7)."""
    return "locked" if rules.documents_locked() else "restricted" if restricted else None


def file_finds(file: ChatFile) -> dict[str, str]:
    """The private details of a file (value -> kind), found when it is read (B19), and again here
    when the detector changed or no AI model was linked then. Raises when it cannot be checked:
    the file then stays here."""
    now = documents.version()
    if file.detector != now:
        found = documents.find(file.text, file.kind in documents.SHEETS)
        file.finds = json.dumps({file.text[s:e]: k for s, e, k in found}, ensure_ascii=False)
        file.detector = now
    return dict(json.loads(file.finds))


def open_file(file: ChatFile, number: int, text: str, found: dict[str, str]) -> Page:
    """What a question gets of a file, under a plain label; its name is not in it (B8).
    ``found``: its private details (``file_finds``)."""
    label = f"File {number}"
    finds = documents.one_word_names(text, found)
    return Page(0, file.id, file.name, "", label, text, finds, file=True)


def may_leave(session: Session, restricted: bool) -> frozenset[str]:
    """Every document all four gates are open for."""
    if restricted or rules.documents_locked():
        return frozenset()
    off, off_docs = levels.hidden(session, levels.LINKED)
    stmt = select(KnowledgeDoc.id).where(
        KnowledgeDoc.collection.not_in(off),
        KnowledgeDoc.id.not_in(off_docs),
        KnowledgeDoc.status == "ready",
        KnowledgeDoc.detector == documents.version(),
        ~KnowledgeDoc.kept,
        KnowledgeDoc.held.is_(None) | KnowledgeDoc.released,
    )
    return frozenset(session.scalars(stmt))


def numbers(before: Iterable[str], now: Iterable[str]) -> dict[str, int]:
    """A number for each document or file, by its id: the one it got in this conversation
    (``before``: every id sent in it, in order), else the next one (B8)."""
    return {i: n for n, i in enumerate(dict.fromkeys([*before, *now]), start=1)}


def open_pages(
    session: Session, passage_ids: Sequence[int], restricted: bool, before: Iterable[str] = ()
) -> Opened:
    """The passages, in this order, if every one of their documents may leave now; ``Refused``
    otherwise. Nothing is left out quietly: what the person was shown is what is sent (R11).
    ``before``: the documents already sent in this conversation, which keep their number."""
    rows = {
        r[0]: r
        for r in session.execute(
            select(
                KnowledgePassage.id,
                KnowledgePassage.doc_id,
                KnowledgeDoc.name,
                KnowledgePassage.place,
                KnowledgePassage.page,
                KnowledgePassage.text,
            )
            .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgePassage.doc_id)
            .where(KnowledgePassage.id.in_(passage_ids))
        )
    }
    if set(rows) != set(passage_ids):
        raise Refused("removed")
    doc_ids = list(dict.fromkeys(rows[i][1] for i in passage_ids))
    if closed := refusals(session, doc_ids, restricted):
        raise Refused(next(iter(closed.values())))
    number = numbers(before, doc_ids)
    level = levels.of_docs(session, doc_ids)
    named = {i for i in doc_ids if level[i] == levels.GENERAL_RELEASE}  # their names go (R8)
    finds: dict[int, list[tuple[int, int, str]]] = {}
    out = Opened()
    hide: list[str] = []
    allow: list[str] = []
    for f in session.scalars(select(KnowledgeFind).where(KnowledgeFind.doc_id.in_(doc_ids))):
        if f.found_by == "person":
            (hide if f.hidden else allow).append(f.value)
            continue
        if f.doc_id not in named or f.kind not in rules.LIGHT_RULE_OFF:
            out.known.setdefault(f.value, f.kind)
        if f.passage_id is not None:
            finds.setdefault(f.passage_id, []).append((f.start, f.end, f.kind))
    for passage_id in passage_ids:
        _, doc_id, name, place, page, text = rows[passage_id]
        inside = body(name, place, text)
        at = len(text) - len(inside)
        out.pages.append(
            Page(
                passage_id=passage_id,
                doc_id=doc_id,
                name=name,
                place=place,
                label=f"Document {number[doc_id]}, page {page}",
                text=inside,
                finds=tuple((s - at, e - at, k) for s, e, k in finds.get(passage_id, ())),
                names_go=doc_id in named,
            )
        )
    out.hide, out.allow = tuple(hide), tuple(allow)
    return out
