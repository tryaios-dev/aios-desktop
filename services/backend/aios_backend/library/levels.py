"""Security levels of My secure knowledge (Security levels spec v1.0, B1, B2).

The one place that decides how far the text of a document may travel. Every other module asks
here: ``effective`` gives a document's level, ``allows`` says whether a document of a level may
go a route, ``answer_allows`` whether an answer written from documents may go along.

Five levels, each a rule (D1); each step down allows one thing more:

* top_secret: only the AI on this computer, and only for documents the person chooses (R5);
* secret: only the AI on this computer; Auto may use it (the default, D3, R2);
* confidential: also answers to the organisation's own AI server (R7: no documents yet);
* restricted: also linked AI models, with private details hidden (Document masking);
* general_release: also linked AI models, with names sent as written (R8).

Levels 4 and 5 need the door of Document masking (D8, ``library.door``). When the organisation
keeps documents on this computer the door is shut: they cannot be chosen (C19, T15), and no
document goes to a linked AI model.

The codes are never mixed with a project's class, where ``restricted`` is the strictest (B2).
A level AIOS cannot read counts as SECRET (C20). The organisation's lowest level (R14) is applied
on top of every level. Only the person lowers a level (R12); AIOS only ever raises.
"""

import json
from collections.abc import Iterable
from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import Document, KnowledgeDoc, KnowledgeScope, Message, MessageSource

TOP_SECRET: Final = "top_secret"  # noqa: S105 (a level, not a password)
SECRET: Final = "secret"  # noqa: S105 (a level, not a password)
CONFIDENTIAL: Final = "confidential"
RESTRICTED: Final = "restricted"
GENERAL_RELEASE: Final = "general_release"
Level = Literal["top_secret", "secret", "confidential", "restricted", "general_release"]
# From the most open to the strictest: a higher index is a higher level.
ORDER: Final = (GENERAL_RELEASE, RESTRICTED, CONFIDENTIAL, SECRET, TOP_SECRET)
# From the strictest down, as the picker lists them (F1).
SHOWN: Final = tuple(reversed(ORDER))
DEFAULT: Final = SECRET

# Routes a document's text or an answer may take.
AUTO: Final = "auto"  # Auto searches the library for the AI on this computer
CHOSEN: Final = "chosen"  # the person chose the document, for the AI on this computer
LOCAL: Final = "local"  # an answer kept for the AI on this computer
COMPANY: Final = "company"  # the organisation's own AI server
LINKED: Final = "linked"  # a linked AI model (a cloud resource)

# The door of Document masking (D8, B6), opened when the app starts unless operator.json keeps
# documents here or switched masking off. Shut: RESTRICTED and GENERAL RELEASE cannot be chosen,
# and nothing goes to a linked AI model (C19).
DOOR: bool = False
# The organisation's lowest level (R14, B13), from operator.json; set when the app starts.
# None: no lowest level.
LOWEST: str | None = None

# The words on screen (F1, section 04). The window has its own copy (LevelChip).
LABELS: Final = {
    TOP_SECRET: "TOP SECRET",
    SECRET: "SECRET",
    CONFIDENTIAL: "CONFIDENTIAL",
    RESTRICTED: "RESTRICTED",
    GENERAL_RELEASE: "GENERAL RELEASE",
}
WORDS: Final = {
    TOP_SECRET: "Only the AI on this computer, and only when you choose the document.",
    SECRET: "Only the AI on this computer.",
    CONFIDENTIAL: "Also your organisation's own AI server.",
    RESTRICTED: "Also linked AI models, with private details hidden.",
    GENERAL_RELEASE: "Also linked AI models, with names sent as written.",
}


def known(value: object) -> str:
    """A stored or given level as one of the five codes; anything else counts as SECRET (C20)."""
    return value if isinstance(value, str) and value in ORDER else SECRET


def rank(level: str) -> int:
    return ORDER.index(known(level))


def highest(levels: Iterable[str | None]) -> str | None:
    """The strictest of these levels (R9), or None when there are none."""
    found = [known(lv) for lv in levels if lv is not None]
    return max(found, key=rank) if found else None


def floor() -> str | None:
    """The organisation's lowest level, as a code (R14), or None."""
    return known(LOWEST) if LOWEST is not None else None


def floored(level: str | None) -> str:
    """A level with the organisation's lowest level applied on top (R3, R14): a level stored
    below it counts as that level."""
    return highest([known(level) if level is not None else DEFAULT, floor()]) or DEFAULT


def effective(collection_level: str | None, own: str | None = None) -> str:
    """A document's level (R3): the higher of its collection's and its own, with the
    organisation's lowest level on top. A collection with no level is SECRET (R2, B3)."""
    return floored(highest([collection_level or DEFAULT, own]))


def needs_door(level: str) -> bool:
    return known(level) in (RESTRICTED, GENERAL_RELEASE)


def choosable(level: str) -> bool:
    """Whether the person may set this level (C19, R14): not below the organisation's lowest
    level, and levels 4 and 5 only with the door of Document masking."""
    if level not in ORDER:
        return False
    if needs_door(level) and not DOOR:
        return False
    low = floor()
    return low is None or rank(level) >= rank(low)


def why_not(level: str) -> str | None:
    """Why a level cannot be chosen, in one line (F13, C19), or None when it can."""
    if choosable(level):
        return None
    low = floor()
    if low is not None and rank(level) < rank(low):
        return f"Your organisation keeps documents at {LABELS[low]} or above."
    return "Your organisation keeps documents on this computer."


def allows(level: str, route: str) -> bool:
    """Whether a document of this level may go this route: the table of section 02.

    ``auto``: everything but TOP SECRET (R5). ``chosen``: every level, for the AI on this
    computer. ``company``: no document goes to the organisation's server in this version (R7).
    ``linked``: RESTRICTED and GENERAL RELEASE, only through the door of Document masking (R6);
    the project must allow the send too, which the door checks."""
    lv = floored(level)
    if route == AUTO:
        return lv != TOP_SECRET
    if route in (CHOSEN, LOCAL):
        return True
    if route == LINKED:
        return DOOR and lv in (RESTRICTED, GENERAL_RELEASE)
    return False  # company, and any route this version does not know


def answer_allows(level: str, route: str) -> bool:
    """Whether an answer written from documents of this level may go along (R7, R11): to the
    AI on this computer always; to the organisation's server from CONFIDENTIAL down; to a linked
    AI model from RESTRICTED down, through the door."""
    lv = floored(level)
    if route in (LOCAL, CHOSEN, AUTO):
        return True
    if route == COMPANY:
        return lv in (CONFIDENTIAL, RESTRICTED, GENERAL_RELEASE)
    if route == LINKED:
        return DOOR and lv in (RESTRICTED, GENERAL_RELEASE)
    return False


def route_of(provider: str) -> str:
    """The route of a conversation's provider: this computer, the company server or a linked
    AI model."""
    if provider == "local":
        return LOCAL
    if provider == "company":
        return COMPANY
    return LINKED


def asks_before_copy(level: str | None) -> bool:
    """Save as and Save a copy ask first for CONFIDENTIAL material and above (F12, B11)."""
    return level is not None and rank(floored(level)) >= rank(CONFIDENTIAL)


# ------------------------------------------------------------------ read from chats.db
def collection_levels(session: Session) -> dict[str, str]:
    """The level each collection was given (B3). A collection with no row, or a row without a
    level, is SECRET; the organisation's lowest level is not applied here."""
    return {
        s.collection: known(s.level)
        for s in session.scalars(select(KnowledgeScope))
        if s.level is not None
    }


def collection_level(session: Session, collection: str) -> str:
    row = session.get(KnowledgeScope, collection)
    return known(row.level) if row is not None and row.level is not None else DEFAULT


def of_docs(session: Session, doc_ids: Iterable[str]) -> dict[str, str]:
    """The level of each of these documents, as it is now (R3, R10). A removed one is absent."""
    wanted = list(dict.fromkeys(doc_ids))
    if not wanted:
        return {}
    by_collection = collection_levels(session)
    rows = session.execute(
        select(KnowledgeDoc.id, KnowledgeDoc.collection, KnowledgeDoc.level).where(
            KnowledgeDoc.id.in_(wanted)
        )
    ).all()
    return {i: effective(by_collection.get(c), own) for i, c, own in rows}


def of_sources(session: Session, doc_ids: Iterable[str], at_least: str | None = None) -> str:
    """The level of what was made from these documents (R9): the highest among them as they
    are now, never below ``at_least`` (the level it was made at, R10, C16). Nothing to go by
    counts as SECRET (R11: an answer from before this version)."""
    found = highest([*of_docs(session, doc_ids).values(), at_least])
    return floored(found or DEFAULT)


def hidden(session: Session, route: str) -> tuple[frozenset[str], frozenset[str]]:
    """What a search for ``route`` must leave out (R4, R5, B5): whole collections, and documents
    raised above their collection. Checked before the search: their text never reaches it."""
    by_collection = collection_levels(session)
    names = {c for (c,) in session.execute(select(KnowledgeDoc.collection).distinct()).all()} | set(
        by_collection
    )
    off = frozenset(c for c in names if not allows(effective(by_collection.get(c)), route))
    raised = session.execute(
        select(KnowledgeDoc.id, KnowledgeDoc.collection, KnowledgeDoc.level).where(
            KnowledgeDoc.level.is_not(None)
        )
    ).all()
    docs = frozenset(
        i
        for i, c, own in raised
        if c not in off and not allows(effective(by_collection.get(c), own), route)
    )
    return off, docs


def levels_out() -> list[dict[str, object]]:
    """The five levels as the picker shows them (F1, F13, C19): strictest first."""
    return [
        {
            "level": lv,
            "label": LABELS[lv],
            "words": WORDS[lv],
            "choosable": choosable(lv),
            "why_not": why_not(lv),
        }
        for lv in SHOWN
    ]


def lowered(before: str, after: str) -> bool:
    return rank(after) < rank(before)


def answer_docs(session: Session, message: Message) -> list[str]:
    """The documents an answer was written from, also through answers it may repeat."""
    meta = json.loads(message.knowledge or "{}")
    found = [*(meta.get("doc_ids") or []), *(meta.get("seen_docs") or [])]
    rows = select(MessageSource.doc_id).where(MessageSource.message_id == message.id)
    return [*(d for d in found if isinstance(d, str)), *session.scalars(rows).all()]


def of_answer(session: Session, message: Message) -> str | None:
    """The level of an answer written from documents (R9, R10, R11): the level it was written
    at, raised when a source was raised since; never lowered (C12, C16). An answer from before
    this version counts as SECRET. None for an answer from no library document."""
    try:
        meta = json.loads(message.knowledge or "{}")
    except ValueError:
        return None
    if not isinstance(meta, dict):
        return None
    # One that may repeat such an answer has that answer's level and documents ("seen_docs").
    if not (meta.get("used") or (meta.get("from_answers") and meta.get("level"))):
        return None
    return of_sources(session, answer_docs(session, message), known(meta.get("level")))


def keep_for_answers(session: Session, doc_id: str) -> None:
    """Before a document is removed: the answers written from it keep the level they have now, so
    removing a raised document does not lower them (R10, C16)."""
    sources = select(MessageSource.message_id).where(MessageSource.doc_id == doc_id)
    for message in session.scalars(
        select(Message).where(Message.knowledge.contains(doc_id) | Message.id.in_(sources))
    ).all():
        level = of_answer(session, message)
        if level is not None and message.knowledge:
            meta = {**json.loads(message.knowledge), "level": level}
            message.knowledge = json.dumps(meta, separators=(",", ":"))


def of_document(session: Session, document: Document) -> str | None:
    """A written document's level (B11, F11): the level its material had, raised when a source
    was raised since (R10). None when it holds nothing from My secure knowledge."""
    try:
        material = json.loads(document.material or "{}")
    except ValueError:
        material = {}
    if not isinstance(material, dict):
        material = {}
    stored = material.get("level")
    raw = material.get("doc_ids")
    ids = [str(i) for i in raw] if isinstance(raw, list) else []
    if stored is None and not ids and not document.from_knowledge:
        return None
    return of_sources(session, ids, known(stored) if stored else None)
