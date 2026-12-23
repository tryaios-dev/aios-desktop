"""Save to my knowledge (My secure knowledge v1.1, sections 07 to 12).

The save window (F14) is a draft: the summary the local AI wrote, the answers of the
conversation and the sources they used, with ticks. Nothing is stored until Save (R14). A save
makes one knowledge document of the kind "Saved result" (B13) in the collection "Saved from
conversations", with its passages, so Auto finds it like any document (F21); its record
(``SavedResult``) says where it came from, what the person kept and which sources it was based
on, linked and never copied (R18, R19). A conversation has one saved result: Update replaces its
text (B21) and keeps the person's ticks (C19). Removing it removes all of it and nothing else
(R21, B23).

The summary is written only by the local AI on this computer, whichever model the conversation
used (R13, C14), through the provider router like every model request (``app.state.answers``).
A long conversation is read in parts and the parts are merged (B17). Events hold ids and counts
only; logs hold nothing of a title, a summary or an address (R22, B24).
"""

import hashlib
import json
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy.orm import Session

from aios_backend.apps.knowledge import passages
from aios_backend.apps.knowledge import repository as repo
from aios_backend.apps.knowledge.schemas import (
    SavedAnswerOut,
    SavedBriefOut,
    SavedDraftOut,
    SavedIn,
    SavedPatchIn,
    SavedResultOut,
    SavedSourceOut,
    SavedSummary,
)
from aios_backend.errors import AppError, not_found
from aios_backend.library import levels, saving
from aios_common.logging import get_logger, log_event
from db.lookups import default_model_id
from db.models import Conversation, KnowledgeDoc, Message, SavedResult, SavedResultSource

log = get_logger("knowledge.saved")

READY = "ready"
TEXT_FORMAT = 4  # the reader's text format (knowledge.service.TEXT_FORMAT): never read again
INSTRUCTION_TOKENS = 300
REPLY_TOKENS = 500
FLOOR_CHARS = 800
CHARS_PER_TOKEN = 3


class _Model(Protocol):
    context_length: int
    model_id: str


class Answers(Protocol):
    """The provider router's side that chat uses too (``chat.answers.AnswerSource``)."""

    def model(self, provider: str, model_id: str | None) -> _Model | None: ...

    def answer(
        self, provider: str, model_id: str, messages: list[dict[str, str]]
    ) -> Iterator[str]: ...


def local_model(session: Session, answers: Answers | None) -> _Model | None:
    """The local AI that writes summaries: the default local model, if it is installed (C15)."""
    if answers is None:
        return None
    return answers.model("local", default_model_id(session))


# ------------------------------------------------------------------ the conversation
@dataclass(frozen=True)
class _Answer:
    message: Message
    question: str


def _conversation(session: Session, conversation_id: str) -> Conversation:
    conv = repo.conversation(session, conversation_id)
    if conv is None:
        raise not_found("conversation")
    return conv


def _complete(messages: Sequence[Message]) -> list[Message]:
    """The messages a save covers: stopped and failed answers are left out."""
    return [m for m in messages if m.status == "complete" and m.content.strip()]


def _answers(messages: Sequence[Message]) -> list[_Answer]:
    """Each finished answer with the question before it."""
    out: list[_Answer] = []
    question = ""
    for m in messages:
        if m.role == "user":
            question = m.content
        elif m.status == "complete" and m.content.strip():
            out.append(_Answer(m, question))
    return out


def _target(session: Session, conv: Conversation, message_id: str | None) -> list[_Answer]:
    """The answers a save is about: all of the conversation, or the one answer (F19)."""
    answers = _answers(repo.messages(session, conv.id))
    if message_id is None:
        return answers
    one = [a for a in answers if a.message.id == message_id]
    if not one:
        raise not_found("message")
    return one


def _existing(session: Session, conv: Conversation, message_id: str | None) -> SavedResult | None:
    if message_id is None:
        return repo.saved_for_conversation(session, conv.id)
    return repo.saved_for_answer(session, message_id)


def _title(question: str) -> str:
    line = " ".join(question.split())
    return line[: saving.TITLE_MAX].rstrip() or "Saved answer"


def _keys(text: str, part: str) -> list[str]:
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    items = data.get(part, []) if isinstance(data, dict) else []
    return [str(i) for i in items]


def _kept_ids(saved: SavedResult | None) -> set[str]:
    if saved is None:
        return set()
    try:
        return {str(a["message_id"]) for a in json.loads(saved.answers or "[]")}
    except (ValueError, KeyError, TypeError):
        return set()


# ------------------------------------------------------------------ sources (F17, F18)
def _sources(
    session: Session, answers: Sequence[_Answer], itself: str | None = None
) -> list[SavedSourceOut]:
    """The documents and web pages the answers used: a document once, with its places; a web
    page once, by its address. A saved result is never a source of itself (an answer after the
    save may have used it)."""
    ids = [a.message.id for a in answers]
    docs: dict[str, SavedSourceOut] = {}
    for source, name, group in repo.answer_sources(session, ids):
        if source.doc_id == itself:
            continue
        out = docs.get(source.doc_id)
        if out is None:
            out = docs[source.doc_id] = SavedSourceOut(
                key=f"doc:{source.doc_id}",
                kind="document",
                name=name,
                doc_id=source.doc_id,
                words=group,  # carried to the save as the group (C17); not shown
            )
        if source.place and source.place not in out.places:
            out.places.append(source.place)
        out.passages += 1
    web: dict[str, SavedSourceOut] = {}
    for search in repo.web_searches(session, ids):
        for page in json.loads(search.pages or "[]"):
            if not isinstance(page, dict) or not isinstance(page.get("url"), str):
                continue
            url = page["url"][:2048]
            web.setdefault(
                url,
                SavedSourceOut(
                    key=f"web:{url}",
                    kind="web",
                    name=str(page.get("title") or url)[:500],
                    url=url,
                    service=search.service,
                    date=search.created_at,
                    words=search.words,
                    link_only=True,
                ),
            )
    return [*docs.values(), *web.values()]


def _shown(sources: list[SavedSourceOut], unticked: set[str]) -> list[SavedSourceOut]:
    """Sources as the window shows them: a document's group is not shown; one left out at the
    last save is still left out (C19)."""
    return [
        s.model_copy(
            update={"ticked": s.key not in unticked, "words": s.words if s.kind == "web" else None}
        )
        for s in sources
    ]


# ------------------------------------------------------------------ the summary (B16, B17)
def _transcript(messages: Sequence[Message]) -> list[str]:
    return [f"{'Person' if m.role == 'user' else 'AI'}: {m.content.strip()}" for m in messages]


def _parts(lines: list[str], room: int) -> list[str]:
    """The transcript in parts of at most ``room`` characters, at message boundaries (a single
    longer message is cut)."""
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for line in lines:
        line = line[:room]
        if current and size + len(line) + 2 > room:
            parts.append("\n\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line) + 2
    if current:
        parts.append("\n\n".join(current))
    return parts


def _quoted(text: str) -> str:
    return '"""\n' + text.replace('"""', '"​""') + '\n"""'


def _ask(
    answers: Answers,
    model: _Model,
    text: str,
    note: str = "",
    instruction: str = saving.SUMMARY_INSTRUCTION,
) -> str:
    messages = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": f"{note}\n\n{_quoted(text)}".strip()},
    ]
    chunks = answers.answer("local", model.model_id, messages)
    parts: list[str] = []
    length = 0
    try:
        for chunk in chunks:
            parts.append(chunk)
            length += len(chunk)
            if length > saving.SUMMARY_CHARS:
                break
    finally:
        close = getattr(chunks, "close", None)
        if callable(close):
            close()
    return "".join(parts)[: saving.SUMMARY_CHARS]


def _room(model: _Model) -> int:
    """Characters of conversation in one request: half of the model's room (B17)."""
    tokens = model.context_length // 2 - INSTRUCTION_TOKENS - REPLY_TOKENS
    return max(FLOOR_CHARS, tokens * CHARS_PER_TOKEN)


def write_summary(
    answers: Answers, model: _Model, messages: Sequence[Message]
) -> tuple[dict[str, str] | None, str]:
    """The summary and its state: written, no_result (C13) or failed. A conversation longer than
    the room is summarised in parts, then the parts' results are merged (B17)."""
    room = _room(model)
    parts = _parts(_transcript(messages), room)
    if not parts:
        return None, "no_result"
    said = [m.content for m in messages if m.role == "user"]
    figures = saving.states_figures("\n".join(said))

    def one(text: str, note: str = "") -> dict[str, str] | None:
        found = saving.parse(_ask(answers, model, text, note))
        if found is None:  # there is a result (asked first): asked once more (found in testing)
            found = saving.parse(_ask(answers, model, text, f"{note}\n\n{saving.RESULT_NOTE}"))
        return found

    try:
        # Whether there is a result at all, asked on its own (C13, T23). A figure or a date in
        # the person's messages is a result without asking.
        if not figures and saving.small_talk(said):
            return None, "no_result"
        if not figures and saving.says_no(
            _ask(answers, model, parts[0], instruction=saving.RESULT_QUESTION)[:40]
        ):
            return None, "no_result"
        if len(parts) == 1:
            summary = one(parts[0])
        else:
            results = []
            for part in parts:
                found = saving.parse(_ask(answers, model, part))
                if found is not None:
                    results.append(saving.plain(found))
            if not results and not figures:
                return None, "no_result"
            share = max(FLOOR_CHARS // 2, room // len(results))
            merged = "\n\n".join(r[:share] for r in results)
            summary = one(merged[:room], saving.PARTS_NOTE)
    except Exception:  # the engine stopped or refused: the person may write it (C15)
        log_event(log, "saved_summary_failed")
        return None, "failed"
    if figures:
        # Found in the evaluation: MiniCPM5 2B left Concluded empty, or gave no result, for
        # conversations that state figures. The person's own sentences with them are kept as
        # written: nothing is made up (T22), and the person can change them before saving.
        summary = saving.with_stated(summary, said, "\n".join(m.content for m in messages))
    return (summary, "written") if summary is not None else (None, "no_result")


def _held(session: Session, messages: Sequence[Message]) -> str:
    """What the conversation holds: its messages and the passages its answers were given."""
    sources = repo.answer_sources(session, [m.id for m in messages if m.role == "assistant"])
    return "\n".join([m.content for m in messages] + [s.text for s, _, _ in sources])


# ------------------------------------------------------------------ the level (Security levels)
def _level(
    session: Session,
    conv: Conversation,
    answers: Sequence[_Answer],
    sources: Sequence[SavedSourceOut],
    earlier: KnowledgeDoc | None = None,
) -> str:
    """The level a saved result gets (R9, B9, C13, C14): the highest of the answers it holds and
    the documents it is based on, never below its collection, and never below SECRET when it is
    saved from a Sensitive project (stored class ``restricted``). Saved again with Update, it
    keeps a higher level it already has (D5, R10, R12: a level is never lowered by itself)."""
    found = [levels.of_answer(session, a.message) for a in answers]
    if earlier is not None:
        found.append(earlier.level)
    found += list(levels.of_docs(session, [s.doc_id for s in sources if s.doc_id]).values())
    if conv.classification_effective == "restricted":
        found.append(levels.SECRET)
    found.append(levels.collection_level(session, saving.SAVED_COLLECTION))
    return levels.floored(levels.highest(found))


# ------------------------------------------------------------------ the window (F14)
def draft(
    session: Session,
    answers: Answers | None,
    busy: bool,
    conversation_id: str,
    message_id: str | None = None,
) -> SavedDraftOut:
    """What the save window shows. Stores nothing (R14)."""
    conv = _conversation(session, conversation_id)
    target = _target(session, conv, message_id)
    messages = _complete(repo.messages(session, conv.id))
    existing = _existing(session, conv, message_id)
    kept_before = _kept_ids(existing)
    one = message_id is not None
    newer = max(0, len(messages) - existing.covers_count) if existing else 0
    summary: dict[str, str] | None = None
    state = "none"
    flagged: list[str] = []
    if not one:
        if existing is not None and newer == 0 and existing.summary:
            summary = saving.from_json(existing.summary)
            if existing.summary_by == "aios":
                summary = saving.tidied(summary)  # nothing left: write a new one below
        if summary is not None:
            state = "kept"  # F23
        elif busy:
            state = "busy"
        elif (model := local_model(session, answers)) is None or answers is None:
            state = "no_local_ai"
        else:
            summary, state = write_summary(answers, model, messages)
            flagged = saving.flagged(summary, _held(session, messages))
            log_event(log, "saved_summary_written", state=state, messages=len(messages))
    earlier = repo.get(session, existing.doc_id) if existing is not None else None
    if earlier is not None:
        title = earlier.name  # the title the person gave it (F23)
    else:
        title = _title(target[0].question) if one else conv.title
    unticked = set(_keys(existing.unticked, "sources")) if existing else set()
    return SavedDraftOut(
        kind="answer" if one else "conversation",
        conversation_id=conv.id,
        message_id=message_id,
        title=str(title)[: saving.TITLE_MAX],
        summary=SavedSummary(**summary) if summary else None,
        summary_state=state,
        flagged=flagged,
        answers=[
            SavedAnswerOut(
                message_id=a.message.id,
                question=a.question,
                answer=a.message.content,
                kept=one or a.message.id in kept_before,
            )
            for a in target
        ],
        sources=_shown(_sources(session, target, existing.doc_id if existing else None), unticked),
        level=_level(
            session,
            conv,
            target,
            [
                s
                for s in _sources(session, target, existing.doc_id if existing else None)
                if s.key not in unticked
            ],
            earlier,
        ),
        messages=len(messages),
        project_name=repo.project_name(session, conv.project_id),
        saved=SavedBriefOut(doc_id=existing.doc_id, at=existing.updated_at, newer=newer)
        if existing
        else None,
    )


# ------------------------------------------------------------------ Save and Update (B21)
def _now() -> datetime:
    return datetime.now(UTC)


def _index(session: Session, doc: KnowledgeDoc) -> None:
    pieces = passages.split(doc.name, doc.text, None, saving.SAVED_KIND) if doc.text else []
    repo.replace_passages(session, doc.id, pieces)


def _write(session: Session, doc: KnowledgeDoc, title: str, text: str) -> None:
    """The document's name, text and passages; read in full again in the background."""
    data = text.encode("utf-8")
    doc.name = title
    doc.text = text
    doc.data = data
    doc.size_bytes = len(data)
    doc.content_hash = hashlib.sha256(data).hexdigest()
    doc.doc_date = doc.file_date = _now()
    doc.notes = doc.overview = doc.gist = None
    _index(session, doc)


def _kept_answers(saved: SavedResult) -> list[tuple[str, str]]:
    try:
        return [(str(a["question"]), str(a["answer"])) for a in json.loads(saved.answers or "[]")]
    except (ValueError, KeyError, TypeError):
        return []


def save(session: Session, body: SavedIn) -> SavedResultOut:
    """Save what the person kept in the window, or Update the earlier save (B21)."""
    conv = _conversation(session, body.conversation_id)
    target = _target(session, conv, body.message_id)
    one = body.message_id is not None
    messages = _complete(repo.messages(session, conv.id))
    keep = set(body.keep)
    kept = [a for a in target if a.message.id in keep]
    saved = _existing(session, conv, body.message_id)
    candidates = _sources(session, target, saved.doc_id if saved else None)
    ticked = set(body.sources)
    chosen = [s for s in candidates if s.key in ticked]
    summary = None if one else saving.cleaned(body.summary.model_dump() if body.summary else None)
    if summary is None and not kept:
        raise AppError("nothing_to_save", 422)
    by = body.summary_by or ("person" if body.summary_edited else "aios")
    title = " ".join(body.title.split())[: saving.TITLE_MAX] or conv.title
    text = saving.text_of(summary, [(a.question, a.message.content) for a in kept])

    update = saved is not None
    if saved is None:
        doc = KnowledgeDoc(
            id=str(uuid.uuid4()),
            name=title,
            kind=saving.SAVED_KIND,
            size_bytes=0,
            pages=None,
            collection=saving.SAVED_COLLECTION,
            origin="",
            status=READY,
            problem=None,
            text="",
            data=b"",
            text_format=TEXT_FORMAT,
        )
        doc.group_key = f"saved|{doc.id}"
        repo.add(session, doc)
        saved = SavedResult(doc_id=doc.id, kind="answer" if one else "conversation")
        session.add(saved)
    else:
        found = repo.get(session, saved.doc_id)
        if found is None:
            raise not_found("document")
        doc = found
    _write(session, doc, title, text)
    # Security levels B9: the level from its sources, kept on the document (above its
    # collection's; otherwise it follows the collection).
    level = _level(session, conv, target, chosen, doc if update else None)
    above = levels.rank(level) > levels.rank(levels.collection_level(session, doc.collection))
    if not above:
        doc.level, doc.level_by = None, None
    elif level != doc.level:
        doc.level, doc.level_by = level, "aios"
    # The same level as before keeps who set it: a level the person raised stays theirs.
    saved.conversation_id = conv.id
    saved.message_id = body.message_id
    saved.project_id = conv.project_id
    saved.project_name = repo.project_name(session, conv.project_id)
    saved.conversation_title = conv.title
    saved.covers_until = messages[-1].id if messages else None
    saved.covers_count = len(messages)
    unchanged = update and body.summary_by is None and saving.from_json(saved.summary) == summary
    if (
        not unchanged
    ):  # the earlier summary saved again keeps who wrote it and whether it was edited
        saved.summary_by = by if summary else "none"
        saved.edited = bool(summary) and body.summary_edited
    saved.summary = saving.as_json(summary)
    saved.answers = json.dumps(
        [
            {"message_id": a.message.id, "question": a.question, "answer": a.message.content}
            for a in kept
        ],
        ensure_ascii=False,
    )
    saved.unticked = json.dumps(
        {
            "answers": [a.message.id for a in target if a.message.id not in keep],
            "sources": [s.key for s in candidates if s.key not in ticked],
        }
    )
    saved.updated_at = _now()
    session.flush()
    repo.replace_saved_sources(session, doc.id, [_source_row(doc.id, s) for s in chosen])
    documents = sum(1 for s in chosen if s.kind == "document")
    repo.record_event(
        session,
        "knowledge_saved",
        actor="user",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "doc_id": doc.id,
            "kind": saved.kind,
            "update": update,
            "answers": len(kept),
            "sources": len(chosen),
            "documents": documents,
            "web_pages": len(chosen) - documents,
            "summary_by": saved.summary_by,
        },
    )
    session.flush()
    return result_out(session, saved)


def _source_row(saved_id: str, s: SavedSourceOut) -> SavedResultSource:
    if s.kind == "document":
        return SavedResultSource(
            saved_id=saved_id,
            kind="document",
            doc_id=s.doc_id,
            name=s.name,
            places=json.dumps(s.places, ensure_ascii=False),
            passages=s.passages,
            group_key=s.words,  # the document's group, carried in ``words`` by _sources
        )
    return SavedResultSource(
        saved_id=saved_id,
        kind="web",
        name=s.name,
        url=s.url,
        service=s.service,
        words=s.words,
        searched_at=s.date,
    )


# ------------------------------------------------------------------ in the library (F24, C16)
def _saved(session: Session, doc_id: str) -> SavedResult:
    saved = repo.saved_result(session, doc_id)
    if saved is None:
        raise not_found("saved_result")
    return saved


def result_out(session: Session, saved: SavedResult) -> SavedResultOut:
    doc = repo.get(session, saved.doc_id)
    if doc is None:
        raise not_found("document")
    summary = saving.from_json(saved.summary)
    sources = []
    for row in repo.saved_sources(session, saved.doc_id):
        if row.kind == "web":
            sources.append(
                SavedSourceOut(
                    key=f"web:{row.url}",
                    kind="web",
                    name=row.name,
                    url=row.url,
                    service=row.service,
                    date=row.searched_at,
                    words=row.words,
                    link_only=True,
                )
            )
        else:
            newest = repo.newest_in_group(session, row.group_key) if row.group_key else None
            sources.append(
                SavedSourceOut(
                    newer_version=newest.name
                    if newest is not None and row.doc_id and newest.id != row.doc_id
                    else None,
                    key=f"doc:{row.doc_id}" if row.doc_id else f"removed:{row.id}",
                    kind="document",
                    name=row.name,
                    doc_id=row.doc_id,
                    places=json.loads(row.places or "[]"),
                    passages=row.passages,
                    removed=row.doc_id is None,
                )
            )
    try:
        kept = json.loads(saved.answers or "[]")
    except ValueError:
        kept = []
    return SavedResultOut(
        doc_id=saved.doc_id,
        kind="answer" if saved.kind == "answer" else "conversation",
        title=doc.name,
        saved_at=saved.created_at,
        updated_at=saved.updated_at,
        conversation_id=saved.conversation_id,
        conversation_deleted=saved.conversation_id is None,
        conversation_title=saved.conversation_title,
        message_id=saved.message_id,
        project_id=saved.project_id,
        project_name=saved.project_name,
        summary=SavedSummary(**summary) if summary else None,
        summary_by=saved.summary_by if saved.summary_by in ("aios", "person") else "none",
        edited=saved.edited,
        answers=[
            SavedAnswerOut(message_id=a["message_id"], question=a["question"], answer=a["answer"])
            for a in kept
            if isinstance(a, dict)
        ],
        sources=sources,
        covers=saved.covers_count,
        level=levels.effective(levels.collection_level(session, doc.collection), doc.level),
    )


def get(session: Session, doc_id: str) -> SavedResultOut:
    return result_out(session, _saved(session, doc_id))


def edit(session: Session, doc_id: str, body: SavedPatchIn) -> SavedResultOut:
    """Edit the title or the summary in the library (F24); the passages follow."""
    saved = _saved(session, doc_id)
    doc = repo.get(session, doc_id)
    if doc is None:
        raise not_found("document")
    summary = saving.from_json(saved.summary)
    if body.summary is not None and saved.kind == "conversation":
        summary = saving.cleaned(body.summary.model_dump())
        if summary is None and not _kept_answers(saved):
            raise AppError("nothing_to_save", 422)
        saved.summary = saving.as_json(summary)
        saved.edited = summary is not None
        if summary is None:
            saved.summary_by = "none"
        elif saved.summary_by == "none":
            saved.summary_by = "person"
    title = " ".join(body.title.split())[: saving.TITLE_MAX] if body.title else doc.name
    _write(session, doc, title or doc.name, saving.text_of(summary, _kept_answers(saved)))
    saved.updated_at = _now()
    repo.record_event(session, "knowledge_saved_edited", actor="user", body={"doc_id": doc_id})
    session.flush()
    return result_out(session, saved)


def links(session: Session, doc_id: str) -> int:
    """Saved results that name a document as a source, counted before it is removed (C16)."""
    if repo.get(session, doc_id) is None:
        raise not_found("document")
    return repo.saved_links(session, doc_id)
