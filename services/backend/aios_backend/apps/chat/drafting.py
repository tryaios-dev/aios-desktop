"""Writing a document in a conversation (Documents as output v1.0, sections 02, 03 and 05).

The person asks in plain words or with Create a document (F2, F3). The conversation's model plans
it first (F4, B9) and nothing is written until the person presses Write; up to one page is written
at once. The parts are written one section a request, or four slides (B10), each from the same
material an answer would get (B11). Progress streams as Server-Sent Events (F5); Stop keeps what is
finished, Continue writes the rest (C11). A change by asking writes only that part again and keeps
the earlier version (F10, C16).

The same model rules as answers (R3): a linked model gets masked text, after Allow once, asked once
for the whole document with its estimated cost (R4); the monthly limit still stops it, and the
finished parts stay (C14). My secure knowledge is read by the AI on this computer only (R5, C15).
Nothing here builds or writes a file: the documents app does, when the person saves a copy (D5).
"""

import json
import math
import queue
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from aios_backend import linked_config as linked
from aios_backend import prices, retrieval
from aios_backend.apps.chat import documents, files, writing
from aios_backend.apps.chat import repository as repo
from aios_backend.apps.chat import service as chat
from aios_backend.apps.chat.answers import AnswerSource, ModelInfo
from aios_backend.apps.chat.schemas import (
    DocumentEstimateOut,
    DocumentIntentOut,
    DocumentPlanIn,
    DocumentPlanOut,
    DocumentPlanUpdateIn,
)
from aios_backend.config import Settings
from aios_backend.errors import AppError, not_found
from aios_backend.library import answers as library_answers
from aios_backend.library import levels
from aios_backend.runtime import STOP_WAIT_SECONDS, Generation, Generations
from aios_common.logging import get_logger, log_event
from db import drawn
from db.models import Conversation, Document, DocumentVersion, Message
from db.session import Database

log = get_logger("aios.chat.documents")

TOKENS_A_SECTION = 650  # about 450 words written
TOKENS_A_SLIDE = 160  # a title, six short points and the speaker notes
FIGURES_KEPT = 20


@dataclass
class Material:
    """What a part is written from (B11): notes for the model, the text figures are checked
    against (B12), and the sources found by code."""

    notes: str | None = None
    rules: str | None = None
    history: list[dict[str, str]] = field(default_factory=list)
    text: str = ""
    sources: list[dict[str, str | None]] = field(default_factory=list)
    library_documents: int = 0
    read_in_full: bool = False
    from_knowledge: bool = False
    doc_ids: list[str] = field(default_factory=list)
    # An earlier document of this conversation it is written from ("from the report"): its id,
    # title and version.
    from_document: dict[str, Any] | None = None
    details_hidden: int = 0
    # Security levels B11, R9: the highest level of the library material (documents, answers
    # from documents in the conversation, an earlier document); None when it holds none.
    level: str | None = None


# ------------------------------------------------------------------ helpers
def _card_meta(
    document_id: str, from_knowledge: bool, doc_ids: list[str], version: int | None = None
) -> str:
    """The knowledge field of a message about a document: which document (deleting it removes
    these lines too, R13) and, when it was written from My secure knowledge, ``used`` so it stays
    behind when the conversation moves to another model (R5, T13)."""
    meta: dict[str, Any] = {"kind": "document", "document_id": document_id, "used": from_knowledge}
    if version is not None:
        meta["version"] = version
    if doc_ids:
        meta["doc_ids"] = doc_ids
    return json.dumps(meta, separators=(",", ":"))


def _json(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _document(session: Session, document_id: str) -> Document:
    found = session.get(Document, document_id)
    if found is None:
        raise not_found("document")
    return found


def _plan_items(document: Document) -> list[writing.PlanItem]:
    return [
        writing.PlanItem(str(p.get("title") or ""), str(p.get("note") or ""))
        for p in _json(document.plan, [])
        if isinstance(p, dict) and p.get("title")
    ]


def _sections(version: DocumentVersion | None) -> list[tuple[str, str]]:
    return [
        (str(s.get("title") or ""), str(s.get("text") or ""))
        for s in _json(version.sections if version else None, [])
        if isinstance(s, dict)
    ]


def _version(
    session: Session, document: Document, number: int | None = None
) -> DocumentVersion | None:
    return repo.document_version(session, document.id, number or document.version)


def _model(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    conv: Conversation,
    provider: str,
) -> ModelInfo:
    """The model that writes: the conversation's, or the one on this computer (C15)."""
    if provider == "local" and conv.current_provider != "local":
        return chat._local_model(session, answers, conv)[1]
    return chat._ready_model(settings, answers, conv)


def _limit_reached(session: Session, conv: Conversation, provider: str) -> bool:
    """The linked resource's monthly limit is reached (R4, C14)."""
    if provider != "resource":
        return False
    rid = linked.resource_for(conv.model_id)
    row = repo.linked_resource(session, rid) if rid is not None else None
    if row is None or row.monthly_limit is None:
        return False
    models = linked.model_ids(row.id)
    spent = linked.spend(
        repo.model_tokens(session, models, linked.month_start(chat._now())),
        prices.model_prices(row.id, models, repo.model_prices(session, models)),
        (row.price_in, row.price_out),
    )
    return bool(spent >= row.monthly_limit)


# ------------------------------------------------------------------ B11: the material
def _chosen(
    session: Session, info: ModelInfo, ids: list[str], question: str
) -> tuple[str | None, bool, list[str]]:
    """Library documents the person chose, as an answer reads them (``_knowledge_note``): the
    note, whether every one was read in full, and their names."""
    docs = repo.knowledge_docs(session, ids)
    if len(docs) != len(ids):
        raise not_found("document")
    ready = [d for d in docs if d.status == "ready" and d.text.strip()]
    if not ready:
        return None, False, []
    room = chat.context_budget(info.context_length) // chat.KNOWLEDGE_SHARE
    room = min(room - chat.estimate_tokens(chat.KNOWLEDGE_NOTE), chat.LOCAL_DOCUMENT_TOKENS)
    room_chars = max(room, 0) * 3
    picked = retrieval.select(
        [(d.name, d.text, d.pages) for d in ready],
        question,
        room_chars,
        [retrieval.reading(d.overview, d.notes) for d in ready],
    )
    full = sum(len(d.text) for d in ready) <= room_chars
    parts = [f"--- {name} ---\n{chat._plain_headings(body)}" for name, body in picked]
    return chat.KNOWLEDGE_NOTE + "\n\n".join(parts), full, [d.name for d in ready]


_FROM_DOCUMENT = (
    "report",
    "document",
    "briefing",
    "review",
    "memo",
    "letter",
    "minutes",
    "rapporto",
    "relazione",
    "documento",
    "verbale",
)


def earlier_document(
    session: Session, conv: Conversation, request: str, provider: str
) -> dict[str, Any] | None:
    """The earlier document a request is written from (B11): the one it names by its title, else
    the newest written one when the request says "from the report" or the like. A document written
    from My secure knowledge is used only on this computer (R5)."""
    docs = [d for d in repo.documents(session, conv.id) if d.version > 0 and d.kind == "document"]
    if not docs:
        return None
    folded = f" {request.casefold()} "
    named = next((d for d in reversed(docs) if d.title.casefold() in folded), None)
    found = named or (docs[-1] if any(f" {w}" in folded for w in _FROM_DOCUMENT) else None)
    if found is None or (found.from_knowledge and provider != "local"):
        return None
    return {"id": found.id, "title": found.title, "version": found.version}


def _spoken(history: list[Message]) -> list[Message]:
    """The conversation without the lines AIOS keeps for a document ("Report: Costs (version 2)")
    and the request before each: a small model copies them into the text. What was asked is in the
    request itself, and an earlier document comes with its text (B11)."""
    out: list[Message] = []
    for message in history:
        card = (
            message.role == "assistant" and _json(message.knowledge, {}).get("kind") == "document"
        )
        if not card:
            out.append(message)
        elif out and out[-1].role == "user":
            out.pop()
    return out


def _material(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    info: ModelInfo,
    provider: str,
    chosen: dict[str, Any],
    question: str,
) -> Material:
    """The conversation and the library documents chosen for it, the way they reach an answer,
    with the same room and the same limits (B11). Library and file text only on this computer."""
    out = Material()
    history = list(repo.messages(session, conv.id))
    knowledge_ids = [str(i) for i in chosen.get("knowledge_ids") or []]
    mode = chosen.get("mode")
    attachment_ids = [str(i) for i in chosen.get("attachment_ids") or []]
    notes: list[str] = []
    if knowledge_ids and provider == "local":
        note, full, names = _chosen(session, info, knowledge_ids, question)
        if note:
            notes.append(note)
            out.library_documents, out.read_in_full = len(names), full
            out.sources += [{"title": name, "place": None, "url": None} for name in names]
            out.from_knowledge, out.doc_ids = True, knowledge_ids
    elif mode == "auto" and provider == "local" and not attachment_ids:
        p = documents.plan(
            session,
            question,
            provider,
            info,
            chat.context_budget(info.context_length),
            history,
            mode,
            None,
        )
        if p is not None and p.note and p.written is None:
            notes.append(p.note)
            out.rules = p.rules
            seen: set[tuple[str, str]] = set()
            for f in p.sources:
                key = (f.doc.name, f.place or f"page {f.page}")
                if key not in seen:
                    seen.add(key)
                    out.sources.append({"title": key[0], "place": key[1], "url": None})
            ids = list(dict.fromkeys(f.doc.id for f in p.sources))
            out.library_documents = len(ids)
            out.from_knowledge, out.doc_ids = bool(ids), ids
    earlier = chosen.get("from_document")
    if isinstance(earlier, dict) and earlier.get("id"):
        source = session.get(Document, str(earlier["id"]))
        version = (
            repo.document_version(session, source.id, int(earlier.get("version") or 0))
            if source is not None
            else None
        )
        if source is not None and version is not None:
            body = "\n\n".join(f"## {t}\n\n{x}" for t, x in _sections(version))
            room = chat.context_budget(info.context_length) // chat.KNOWLEDGE_SHARE * 3
            notes.append(f"--- {source.title} (version {version.number}) ---\n{body[:room]}")
            out.from_document = {
                "id": source.id,
                "title": source.title,
                "version": version.number,
            }
    if attachment_ids:
        step = files.step(
            session,
            conv.id,
            attachment_ids,
            question,
            provider,
            chat._files_room(session, conv, info) * library_answers.CHARS_PER_TOKEN,
        )
        if step is not None and step.note:
            notes.append(step.note)
    out.notes = "\n\n".join(notes) or None
    out.level = _material_level(session, history, out)
    count = chat.token_counter(answers, provider, info.model_id)
    reserve = count(out.notes or "") + 1500
    out.history = chat._fit_history(
        session, answers, info, conv, _spoken(history), reserve=reserve, count=count
    )
    out.text = "\n".join([out.notes or "", *(m["content"] for m in out.history)])
    return out


def _material_level(session: Session, history: list[Message], out: Material) -> str | None:
    """The level of what a document is written from (B11, R9): the library documents it reads,
    the answers from documents in the conversation, and an earlier document it is written from.
    None when none of it comes from My secure knowledge."""
    found: list[str | None] = [levels.of_answer(session, m) for m in history]
    if out.doc_ids:
        found.append(levels.of_sources(session, out.doc_ids))
    if out.from_document:
        source = session.get(Document, str(out.from_document.get("id")))
        found.append(levels.of_document(session, source) if source is not None else None)
    return levels.highest(found)


def _raise_material(document: Document, material: Material) -> None:
    """Material read for a later part raises the document's level; it never lowers it."""
    kept = _json(document.material, {})
    if not isinstance(kept, dict):
        kept = {}
    level = levels.highest([kept.get("level"), material.level])
    ids = list(dict.fromkeys([*(kept.get("doc_ids") or []), *material.doc_ids]))
    if level != kept.get("level") or ids != (kept.get("doc_ids") or []):
        kept["level"], kept["doc_ids"] = level, ids
        document.material = json.dumps(kept)


# ------------------------------------------------------------------ requests to the model
def _ask(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    info: ModelInfo,
    provider: str,
    system: str,
    material: Material,
    user: str,
    purpose: str,
    send_once: list[str] | None,
    generation: Generation | None = None,
    json_schema: dict[str, Any] | None = None,
    seconds: float = writing.PART_SECONDS,
) -> tuple[str, tuple[int, int]]:
    """One plain side request to the writing model (B8), masked for a linked model (R3), recorded
    with its purpose. Returns the reply (details put back) and the tokens in and out."""
    system_text = "\n\n".join(p for p in (system, material.rules) if p)
    content = f"{material.notes}\n\n---\n{user}" if material.notes else user
    messages = [{"role": "system", "content": system_text}, *material.history]
    messages.append({"role": "user", "content": content})
    policy = (
        chat._policy(session, conv, answers, send_once=send_once)
        if provider == "resource"
        else None
    )
    sent, masked = chat._outgoing(answers, provider, messages, policy)
    if masked is not None:
        material.details_hidden = max(material.details_hidden, len(masked.table))
    if json_schema is not None and provider == "local" and getattr(answers, "shapes_json", False):
        chunks = answers.answer(provider, info.model_id, sent, json_schema=json_schema)  # type: ignore[call-arg]
    else:
        chunks = answers.answer(provider, info.model_id, sent)
    stop_watch = threading.Event()
    abort = getattr(chunks, "abort", None)
    if generation is not None and callable(abort):

        def watch() -> None:
            while not stop_watch.is_set():
                if generation.cancel.wait(0.2):
                    abort()
                    return

        threading.Thread(target=watch, name="aios-document-stop", daemon=True).start()
    parts: list[str] = []
    # The part so far, with the details put back, for the live view (F5). Memory only.
    restorer = masked.stream() if masked is not None and masked.table else None
    if generation is not None:
        generation.text = ""
    try:
        for chunk in chat._within(iter(chunks), seconds):
            if generation is not None and generation.cancel.is_set():
                raise _Stopped()
            parts.append(chunk)
            if generation is not None:
                generation.phase = "streaming"
                generation.text += restorer.feed(chunk) if restorer is not None else chunk
    except _Stopped:
        raise
    except Exception as exc:
        if generation is not None and generation.cancel.is_set():
            raise _Stopped() from exc
        # Why the provider did not answer (no credit, the key, busy, out of reach) is said as it
        # is, as for an answer: "no plan came back" would send the person looking elsewhere.
        code = getattr(exc, "code", None)
        if code in chat.PROVIDER_REFUSALS and not isinstance(exc, AppError):
            raise AppError(str(code), 502) from exc
        raise
    finally:
        stop_watch.set()
    reply = "".join(parts)
    usage = chat._usage(chunks) or (
        sum(chat.estimate_tokens(m["content"]) for m in sent),
        chat.estimate_tokens(reply),
    )
    restored = masked.restore(reply) if masked is not None else reply
    chat._record_side(session, conv, info, sent, reply, masked, purpose)
    return restored, usage


class _Stopped(Exception):
    """Stop was pressed while a part was written."""


# ------------------------------------------------------------------ B7: what a message asks for
def intent(session: Session, conversation_id: str, text: str) -> DocumentIntentOut:
    """The word rule (B7): a change to a document of this conversation (C17: the newest, unless
    the person names another), a request for a new one, or nothing."""
    conv = chat._conversation(session, conversation_id)
    docs = [d for d in repo.documents(session, conv.id) if d.version > 0]
    if docs:
        folded = text.casefold()
        named = next((d for d in reversed(docs) if d.title.casefold() in folded), None)
        target = named or docs[-1]
        titles = [t for t, _ in _sections(_version(session, target))]
        if writing.change(text, titles) is not None:
            return DocumentIntentOut(
                action="change",
                kind=target.kind,
                file_type=target.file_type,
                document_id=target.id,
            )
    found = writing.intent(text)
    if found is None:
        return DocumentIntentOut(action=None)
    return DocumentIntentOut(action="create", kind=found.kind, file_type=found.file_type)


# ------------------------------------------------------------------ F4, B9: the plan
def plan(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    body: DocumentPlanIn,
) -> DocumentPlanOut:
    """Plan a document before anything is written (F4, D4). The model says whether a file is
    wanted at all (B9); a reply that does not parse is asked for again, once, and after the
    second try AIOS says so (C12: ``plan_unavailable``; the window offers a normal answer)."""
    conv = chat._conversation(session, conversation_id)
    request = chat._clean(body.text)
    found = writing.intent(request)
    kind = body.kind or (found.kind if found else "document")
    file_type = body.file_type or (found.file_type if found else "docx")
    if kind == "presentation":
        file_type = "pptx"
    elif file_type == "pptx":
        kind = "presentation"
    provider = "local" if body.local else conv.current_provider
    uses_library = bool(body.knowledge_ids) or body.knowledge_mode == "chosen"
    if uses_library and provider != "local":
        # C15, R5: only the AI on this computer writes from My secure knowledge.
        raise AppError("knowledge_local_only", 409)
    info = _model(session, settings, answers, conv, provider)
    assert answers is not None  # checked above
    if provider == "resource":
        chat._allow_once(session, conv, body.allowed)
    if generations.busy():
        raise AppError("busy", 409)
    chosen = {
        "knowledge_ids": list(dict.fromkeys(body.knowledge_ids or [])),
        "mode": body.knowledge_mode,
        "attachment_ids": list(dict.fromkeys(body.attachment_ids or [])),
        "from_document": earlier_document(session, conv, request, provider),
    }
    picked = body.asked_for is not None  # F3: the pick settles that a file is wanted
    asked = writing.asked_parts(request, kind)  # "with 4 sections": that many, and never short
    # The plan begins before the library and files are read: reading them may ask the model on
    # this computer, and a title or summary it is still working on gives way first.
    generation = chat._begin(generations, conv, f"plan-{chat._new_id()}")
    try:
        material = _material(session, answers, conv, info, provider, chosen, request)
        parsed: writing.Plan | None = None
        tokens = (0, 0)
        for _ in range(2):  # B9: asked for again, once
            try:
                reply, used = _ask(
                    session,
                    answers,
                    conv,
                    info,
                    provider,
                    writing.plan_prompt(kind, file_type, picked, asked),
                    material,
                    request,
                    "document_plan",
                    body.send_once,
                    json_schema=writing.plan_schema(kind, picked, asked),
                    seconds=writing.PLAN_SECONDS,
                )
            except AppError:
                raise
            except Exception:
                log_event(log, "document_plan_failed")
                continue
            tokens = (tokens[0] + used[0], tokens[1] + used[1])
            parsed = writing.parse_plan(reply, kind, file_type, picked, asked)
            if parsed is not None:
                break
    finally:
        generations.end(generation)
    if parsed is None:
        raise AppError("plan_unavailable", 502)
    if not parsed.wanted:
        return DocumentPlanOut(wanted=False)
    first = not repo.messages(session, conv.id)
    position = repo.next_position(session, conv.id)
    common = chat._message_common(conv, info)
    common["provider"] = provider
    user = Message(
        id=chat._new_id(),
        position=position,
        role="user",
        content=request,
        status="complete",
        **common,
    )
    card = Message(
        id=chat._new_id(),
        position=position + 1,
        role="assistant",
        content=parsed.title,
        status="complete",
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        **common,
    )
    document_id = chat._new_id()
    # R5, T13: written from My secure knowledge, it stays behind when another model is used.
    card.knowledge = _card_meta(document_id, material.from_knowledge, material.doc_ids)
    if body.asked_for is not None:
        user.knowledge = json.dumps({"kind": "asked_for", "asked_for": body.asked_for})
    repo.add(session, user, card)
    if material.from_knowledge:  # MOB-KNOW-06: the collections it is written from
        drawn.record(session, conv.id, card.id, material.doc_ids)
    document = Document(
        id=document_id,
        conversation_id=conv.id,
        message_id=card.id,
        kind=kind,
        file_type=parsed.file_type,
        title=parsed.title,
        language=parsed.language,
        audience=writing.audience_said(parsed.audience, request),
        status="plan",
        plan=json.dumps([{"title": i.title, "note": i.note} for i in parsed.items]),
        request=request,
        from_knowledge=material.from_knowledge,
        provider=provider,
        model_id=info.model_id,
        version=0,
        material=json.dumps(
            {
                **chosen,
                # What the plan was made with, shown on its card before anything is written (F4).
                "plan_notes": {
                    "details_hidden": material.details_hidden,
                    "library_documents": material.library_documents,
                    "library_names": list(
                        dict.fromkeys(
                            str(s["title"])
                            for s in material.sources
                            if s.get("title") and not s.get("url")
                        )
                    )[:20],
                    "from_document": material.from_document,
                },
                "level": material.level,
                "doc_ids": material.doc_ids,
            }
        ),
        allowed=provider == "resource" and body.allowed,
    )
    session.add(document)
    if first and conv.title == chat.NEW_TITLE:
        conv.title = parsed.title[:120]
    session.flush()
    return DocumentPlanOut(
        wanted=True, document_id=document.id, message_id=card.id, short=parsed.short
    )


def update_plan(session: Session, document_id: str, body: DocumentPlanUpdateIn) -> None:
    """The person renamed, reordered, added or removed parts before Write (F4)."""
    document = _document(session, document_id)
    if document.status not in ("plan", "stopped"):
        raise AppError("document_written", 409)
    limit = writing.MAX_SLIDES if document.kind == "presentation" else writing.MAX_SECTIONS
    if len(body.items) > limit:
        raise AppError("plan_too_long", 422)
    done = _sections(_version(session, document)) if document.version else []
    if done and [i.title for i in body.items[: len(done)]] != [t for t, _ in done]:
        raise AppError("document_written", 409)  # finished parts stay as they are (C11)
    document.title = " ".join(body.title.split())[:120]
    document.plan = json.dumps(
        [{"title": i.title.strip(), "note": i.note.strip()} for i in body.items]
    )
    card = repo.message(session, document.message_id) if document.message_id else None
    if card is not None:
        card.content = document.title


# ------------------------------------------------------------------ R4: Allow once with the cost
def estimate(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    conversation_id: str,
    kind: str,
    sections: int | None,
    text: str,
) -> DocumentEstimateOut:
    """The requests a document needs and their estimated cost together (R4): the plan, then one
    request a section or four slides, each with the conversation as context. Without a plan yet,
    also the range from the fewest to the most sections AIOS proposes."""
    conv = chat._conversation(session, conversation_id)
    info = chat._ready_model(settings, answers, conv)
    history = sum(
        chat.estimate_tokens(m.content) for m in chat._usable(list(repo.messages(session, conv.id)))
    )
    context = (
        min(history, chat.context_budget(info.context_length)) + chat.estimate_tokens(text) + 600
    )
    price: tuple[float, float] | None = None
    if conv.current_provider == "resource" and info.model_id:
        for rid in prices.current().providers:
            price_in, price_out = prices.current().price(rid, info.model_id)
            if price_in is not None and price_out is not None:
                price = (price_in, price_out)
                break

    def counted(count: int) -> tuple[int, int, int, float | None]:
        parts = math.ceil(count / writing.SLIDES_A_REQUEST) if kind == "presentation" else count
        requests = 1 + parts
        tokens_in = requests * context
        tokens_out = 400 + count * (TOKENS_A_SECTION if kind != "presentation" else TOKENS_A_SLIDE)
        cost = linked.cost(tokens_in, tokens_out, *price) if price is not None else None
        return requests, tokens_in, tokens_out, cost

    low, high = writing.PLAN_SLIDES if kind == "presentation" else writing.PLAN_SECTIONS
    requests, tokens_in, tokens_out, cost = counted(
        sections or (12 if kind == "presentation" else 6)
    )
    out = DocumentEstimateOut(
        requests=requests, tokens_in=tokens_in, tokens_out=tokens_out, cost=cost
    )
    if sections is None:
        out.sections_low, out.sections_high = low, high
        out.cost_low, out.cost_high = counted(low)[3], counted(high)[3]
    return out


# ------------------------------------------------------------------ F5, B10, C11: writing
@dataclass
class _Job:
    document_id: str
    conversation_id: str
    provider: str
    info: ModelInfo
    send_once: list[str] | None
    # change: (section index or None for a new one, the person's words); None when writing
    change: tuple[int | None, str] | None = None
    change_all: bool = False
    remove: int | None = None
    user_text: str | None = None


def _check_ready(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    document: Document,
    conv: Conversation,
    provider: str,
    allowed: bool,
) -> ModelInfo:
    if document.from_knowledge and provider != "local":
        raise AppError("knowledge_local_only", 409)  # R5, C15, T13
    info = _model(session, settings, answers, conv, provider)
    if provider == "resource" and not document.allowed:
        chat._allow_once(session, conv, allowed)  # R4: asked once for the document
        document.allowed = True
    if _limit_reached(session, conv, provider):
        raise AppError("resource_limit_reached", 409)
    return info


def stream_write(
    db: Database,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    document_id: str,
    allowed: bool = False,
    send_once: list[str] | None = None,
) -> Iterator[str]:
    """Write the parts that are not written yet (Write, and Continue after Stop: C11, T17)."""
    with db.session() as session:
        document = _document(session, document_id)
        conv = chat._conversation(session, document.conversation_id)
        if document.status == "done":
            raise AppError("document_written", 409)
        provider = document.provider or conv.current_provider
        info = _check_ready(session, settings, answers, document, conv, provider, allowed)
        if generations.busy():
            raise AppError("busy", 409)
        document.status = "writing"
        generation = chat._begin(generations, conv, document.message_id or document.id)
        try:
            session.commit()
        except Exception:
            generations.end(generation)
            raise
        job = _Job(document.id, conv.id, provider, info, send_once)
    assert answers is not None
    return _run(db, answers, generations, generation, job)


def stream_change(
    db: Database,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    document_id: str,
    text: str,
    allowed: bool = False,
    send_once: list[str] | None = None,
) -> Iterator[str]:
    """A change by asking (F10, C16): only the part named is written again, the others stay word
    for word, and the earlier version is kept (F11). "Add a section ..." writes a new one;
    "Remove section 3" takes it out with no AI; a change to the whole document writes each part
    again."""
    with db.session() as session:
        document = _document(session, document_id)
        conv = chat._conversation(session, document.conversation_id)
        if document.version == 0 or document.status in ("plan", "writing"):
            raise AppError("document_not_written", 409)
        words = chat._clean(text)
        titles = [t for t, _ in _sections(_version(session, document))]
        asked = writing.change(words, titles)
        if asked is None:
            raise AppError("change_not_understood", 422)
        if asked.section is not None and not 1 <= asked.section <= len(titles):
            raise AppError("section_not_found", 404)
        provider = "local" if document.from_knowledge else conv.current_provider
        job = _Job(document.id, conv.id, provider, ModelInfo("", 0, ""), send_once, user_text=words)
        if asked.op == "remove" and asked.section is not None:
            job.remove = asked.section - 1
        else:
            job.info = _check_ready(session, settings, answers, document, conv, provider, allowed)
            if asked.op == "add":
                job.change = (None, words)
            elif asked.section is None:
                job.change, job.change_all = (0, words), True
            else:
                job.change = (asked.section - 1, words)
        if generations.busy():
            raise AppError("busy", 409)
        generation = chat._begin(generations, conv, document.message_id or document.id)
        try:
            session.commit()
        except Exception:
            generations.end(generation)
            raise
    assert answers is not None or job.remove is not None
    return _run(db, answers, generations, generation, job)  # type: ignore[arg-type]


def _new_title(words: str) -> str:
    """The title of a section added by asking: "Add a section about risks" -> "Risks"."""
    for mark in (" about ", " on ", " for ", " su ", " sui ", " sulla ", " sulle ", " per "):
        if mark in f" {words.casefold()} ":
            tail = words[f" {words.casefold()} ".index(mark) + len(mark) - 1 :].strip(" .!?")
            if tail:
                return tail[:1].upper() + tail[1:100]
    return words.strip(" .!?")[:100]


def _run(
    db: Database,
    answers: AnswerSource,
    generations: Generations,
    generation: Generation,
    job: _Job,
) -> Iterator[str]:
    events: queue.Queue[tuple[str, object] | None] = queue.Queue()

    def work() -> None:
        try:
            if job.change is not None or job.remove is not None:
                _change(db, answers, generation, job, events.put)
            else:
                _write(db, answers, generation, job, events.put)
        except AppError as exc:
            events.put(("error", {"error": exc.code}))
        except Exception:
            log_event(log, "document_write_failed")
            events.put(("error", {"error": "internal_error"}))
        finally:
            generations.end(generation)
            events.put(None)

    threading.Thread(target=work, name="aios-document", daemon=True).start()

    def frames() -> Iterator[str]:
        yield chat._sse("started", {"document_id": job.document_id})
        while (item := events.get()) is not None:
            yield chat._sse(*item)

    return frames()


def _keep_version(
    session: Session,
    document: Document,
    sections: list[tuple[str, str]],
    sources: list[dict[str, str | None]],
    notes: dict[str, Any],
    number: int,
) -> DocumentVersion:
    version = repo.document_version(session, document.id, number)
    if version is None:
        version = DocumentVersion(id=chat._new_id(), document_id=document.id, number=number)
        session.add(version)
    version.sections = json.dumps([{"title": t, "text": x} for t, x in sections])
    version.sources = json.dumps(sources)
    version.notes = json.dumps(notes)
    document.version = number
    for old in repo.document_versions(session, document.id)[: -writing.VERSIONS_KEPT]:
        session.delete(old)  # the last 10 are kept
    return version


def _figures(*lists: list[Any]) -> list[dict[str, str]]:
    """Figures not found in the material (R14), each with the section it is in, each once."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for items in lists:
        for item in items:
            if isinstance(item, dict) and item.get("figure") and item["figure"] not in seen:
                seen.add(str(item["figure"]))
                out.append(
                    {"figure": str(item["figure"]), "section": str(item.get("section") or "")}
                )
    return out[:FIGURES_KEPT]


def _notes(
    material: Material,
    figures: list[dict[str, str]],
    earlier: dict[str, Any] | None = None,
    changed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    before = earlier or {}
    return {
        "library_documents": max(
            material.library_documents, int(before.get("library_documents") or 0)
        ),
        "library_read_in_full": material.read_in_full or bool(before.get("library_read_in_full")),
        "web_pages": 0,
        "figures_not_found": _figures(before.get("figures_not_found") or [], figures),
        "details_hidden": max(material.details_hidden, int(before.get("details_hidden") or 0)),
        "from_document": material.from_document or before.get("from_document"),
        # What this version changed (F10, F11): None for the first version, from the plan.
        "changed": changed,
    }


def _merge_sources(*lists: list[dict[str, str | None]]) -> list[dict[str, str | None]]:
    out: list[dict[str, str | None]] = []
    seen: set[tuple[str | None, str | None, str | None]] = set()
    for items in lists:
        for item in items:
            key = (item.get("title"), item.get("place"), item.get("url"))
            if key not in seen and item.get("title"):
                seen.add(key)
                out.append(item)
    return out


def _part_prompt(document: Document, one: bool, change: bool = False) -> str:
    if document.kind == "presentation":
        return writing.slides_prompt(document.title, document.language, one)
    if document.file_type == "xlsx":
        return writing.sheet_prompt(document.title, document.language)
    return writing.section_prompt(document.title, document.language, change)


def _part(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    document: Document,
    job: _Job,
    generation: Generation,
    material: Material,
    items: list[writing.PlanItem],
    indexes: list[int],
    done: list[tuple[str, str]],
    request: str,
) -> tuple[list[tuple[str, str]], tuple[int, int]]:
    """One request: a section, or up to four slides (B10). A slide missing from the reply is asked
    for alone, so the presentation has every slide of its plan."""
    presentation = document.kind == "presentation"

    def ask(what: str, one: bool) -> tuple[str, tuple[int, int]]:
        return _ask(
            session,
            answers,
            conv,
            job.info,
            job.provider,
            _part_prompt(document, one),
            material,
            what,
            "document_part",
            job.send_once,
            generation,
        )

    reply, used = ask(request, len(indexes) == 1)
    first = items[indexes[0]]
    if not presentation:
        text = writing.clean_section(reply, first, items)
        if (
            job.provider == "local"
            and document.file_type != "xlsx"
            and writing.repeats_plan(reply, first, items)
        ):
            again, more = ask(request + writing.WRITE_IT, True)
            used = (used[0] + more[0], used[1] + more[1])
            # Copied twice: the list stays whole, so its numbers start at 1.
            copied = writing.repeats_plan(again, first, items)
            text = reply.strip() if copied else writing.clean_section(again, first, items)
        no_table = document.file_type == "xlsx" and not writing.has_table(text)
        if job.provider == "local" and no_table:
            reply, more = ask(request + writing.TABLE_ONLY, True)
            used = (used[0] + more[0], used[1] + more[1])
            again = writing.clean_section(reply, first, items)
            text = again if writing.has_table(again) else text
        return [(first.title, text)], used
    if len(indexes) == 1:
        text = writing.clean_slide(reply, first, items)
        if job.provider == "local" and not writing.shows_something(text):
            reply, more = ask(request + writing.POINTS_FIRST, True)
            used = (used[0] + more[0], used[1] + more[1])
            again = writing.clean_slide(reply, first, items)
            text = again if writing.shows_something(again) else text
        return [(first.title, text)], used
    slides = writing.split_slides(reply, [items[i] for i in indexes])
    written: list[tuple[str, str]] = []
    for index, text in zip(indexes, slides, strict=True):
        item = items[index]
        if not text:
            alone = writing.part_request(items, [index], [*done, *written], document.request)
            reply, more = ask(alone, True)
            used = (used[0] + more[0], used[1] + more[1])
            text = writing.clean_slide(reply, item, items)
        written.append((item.title, text))
    return written, used


def _write(
    db: Database,
    answers: AnswerSource,
    generation: Generation,
    job: _Job,
    emit: Callable[[tuple[str, object]], None],
) -> None:
    with db.session() as session:
        document = _document(session, job.document_id)
        conv = chat._conversation(session, job.conversation_id)
        items = _plan_items(document)
        number = document.version or 1
        first = document.version == 0
        earlier = _version(session, document)
        done = _sections(earlier) if earlier else []
        notes_before = _json(earlier.notes if earlier else None, {})
        chosen = _json(document.material, {})
        material = _material(
            session, answers, conv, job.info, job.provider, chosen, document.request
        )
        sources = _merge_sources(_json(earlier.sources if earlier else None, []), material.sources)
        _raise_material(document, material)
        figures: list[dict[str, str]] = []
        total = len(items)
        # Up to four slides a request (B10); the small model of this computer runs four together.
        several = document.kind == "presentation" and job.provider != "local"
        step = writing.SLIDES_A_REQUEST if several else 1
        card = repo.message(session, document.message_id) if document.message_id else None
        status = "done"
        try:
            index = len(done)
            while index < total:
                if generation.cancel.is_set():
                    raise _Stopped()
                if _limit_reached(session, conv, job.provider):
                    emit(("error", {"error": "resource_limit_reached"}))  # C14
                    status = "stopped"
                    break
                indexes = list(range(index, min(index + step, total)))
                emit(
                    (
                        "progress",
                        {"section": index + 1, "total": total, "title": items[index].title},
                    )
                )
                request = writing.part_request(items, indexes, done, document.request)
                written, used = _part(
                    session,
                    answers,
                    conv,
                    document,
                    job,
                    generation,
                    material,
                    items,
                    indexes,
                    done,
                    request,
                )
                for title, text in written:
                    figures += [
                        {"figure": f, "section": title}
                        for f in library_answers.figures_not_in(
                            writing.without_numbering(text),
                            f"{material.text}\n{document.request}",
                        )
                    ]
                done += written
                index += len(indexes)
                if card is not None:
                    card.prompt_tokens += used[0]
                    card.completion_tokens += used[1]
                _keep_version(
                    session,
                    document,
                    done,
                    sources,
                    _notes(material, figures, notes_before),
                    number,
                )
                document.status = "writing"
                if first and len(done) == len(written):
                    repo.record_event(
                        session,
                        "document_created",
                        project_id=conv.project_id,
                        conversation_id=conv.id,
                        body={
                            "document_id": document.id,
                            "kind": document.kind,
                            "file_type": document.file_type,
                            "provider": job.provider,
                            # Counts only (R12): "Word, 6 sections", "PowerPoint, 8 slides".
                            "parts": total,
                            "short": total == 1 and document.version == 1 and first,
                        },
                    )
                session.commit()
                for i, (title, text) in enumerate(written):
                    emit(
                        (
                            "section",
                            {
                                "section": indexes[0] + i + 1,
                                "total": total,
                                "title": title,
                                "text": text,
                            },
                        )
                    )
        except _Stopped:
            session.rollback()
            status = "stopped"
        except AppError:
            session.rollback()
            status = "stopped" if done else "failed"
            raise
        except Exception:
            session.rollback()
            status = "stopped" if done else "failed"
            emit(("error", {"error": "document_interrupted"}))
        finally:
            document = _document(session, job.document_id)
            document.status = status
            session.commit()
        emit(
            (
                "done" if status == "done" else "stopped",
                {"document_id": document.id, "status": status},
            )
        )


def _change(
    db: Database,
    answers: AnswerSource | None,
    generation: Generation,
    job: _Job,
    emit: Callable[[tuple[str, object]], None],
) -> None:
    with db.session() as session:
        document = _document(session, job.document_id)
        conv = chat._conversation(session, job.conversation_id)
        current = _version(session, document)
        sections = _sections(current)
        notes_before = _json(current.notes if current else None, {})
        sources = _json(current.sources if current else None, [])
        items = _plan_items(document)
        changed: list[int] = []
        figures: list[dict[str, str]] = []
        material = Material()
        what: dict[str, Any]
        tokens = (0, 0)
        if job.remove is not None:
            removed = sections.pop(job.remove)
            items = [i for i in items if i.title != removed[0]] or items
            summary = f"Removed: {removed[0]}"
            what = {"op": "remove", "sections": [{"number": job.remove + 1, "title": removed[0]}]}
        else:
            assert answers is not None and job.change is not None
            target, words = job.change
            material = _material(
                session, answers, conv, job.info, job.provider, _json(document.material, {}), words
            )
            # The figures the person gives in the change itself are theirs, not made up.
            figures_source = f"{material.text}\n{document.request}\n{words}\n" + "\n".join(
                t for _, t in sections
            )
            if target is None:  # a new section (F10: "Add a section about risks")
                title = _new_title(words)
                items.append(writing.PlanItem(title, words))
                todo = [len(sections)]
                sections.append((title, ""))
            else:
                todo = list(range(len(sections))) if job.change_all else [target]
            generation.changing = {
                "op": "add" if target is None else ("all" if job.change_all else "change"),
                "sections": [{"number": i + 1, "title": sections[i][0]} for i in todo],
            }
            presentation = document.kind == "presentation"
            clean = writing.clean_slide if presentation else writing.clean_section
            try:
                for index in todo:
                    if generation.cancel.is_set():
                        raise _Stopped()
                    generation.section = index + 1
                    title, text = sections[index]
                    emit(
                        ("progress", {"section": index + 1, "total": len(sections), "title": title})
                    )
                    item = next((i for i in items if i.title == title), writing.PlanItem(title))
                    if text:
                        # An earlier version may hold text that ran on into the next section.
                        text = clean(text, item, items)
                        requests = [writing.change_request(title, text, words)]
                        if job.provider == "local":  # a linked model costs: asked once (R4)
                            requests.append(writing.change_request(title, text, words, again=True))
                    else:
                        done = [s for s in sections if s[1]]
                        requests = [writing.part_request(items, [len(items) - 1], done, words)]
                    prompt = _part_prompt(document, True, change=bool(text))
                    new_text = ""
                    for request in requests:
                        reply, used = _ask(
                            session,
                            answers,
                            conv,
                            job.info,
                            job.provider,
                            prompt,
                            material,
                            request,
                            "document_change",
                            job.send_once,
                            generation,
                        )
                        tokens = (tokens[0] + used[0], tokens[1] + used[1])
                        new_text = clean(reply, item, items)
                        if not text or writing.change_made(text, new_text, words):
                            break
                    else:
                        continue  # the same text again: not a change
                    figures += [
                        {"figure": f, "section": title}
                        for f in library_answers.figures_not_in(
                            writing.without_numbering(new_text), figures_source
                        )
                    ]
                    sections[index] = (title, new_text)
                    changed.append(index)
            except _Stopped:
                session.rollback()
                emit(("stopped", {"document_id": document.id, "status": document.status}))
                return
            if not changed:
                # No version that says "written again" over the same words (F10).
                session.commit()  # the record of what was asked of the model stays
                raise AppError("change_not_made", 422)
            sources = _merge_sources(sources, material.sources)
            summary = ", ".join(sections[i][0] for i in changed)
            op = "add" if target is None else ("all" if job.change_all else "change")
            what = {
                "op": op,
                "sections": [{"number": i + 1, "title": sections[i][0]} for i in changed],
            }
        number = document.version + 1
        notes = dict(notes_before)
        titles_changed = {sections[i][0] for i in changed}
        kept_figures = [
            f
            for f in notes_before.get("figures_not_found") or []
            if isinstance(f, dict) and f.get("section") not in titles_changed
        ]
        notes["figures_not_found"] = _figures(kept_figures, figures)
        notes["details_hidden"] = max(
            material.details_hidden, int(notes_before.get("details_hidden") or 0)
        )
        notes["changed"] = what
        _keep_version(session, document, sections, sources, notes, number)
        document.plan = json.dumps([{"title": i.title, "note": i.note} for i in items])
        # The person's words and a line saying what changed; the card moves to the newest line.
        position = repo.next_position(session, conv.id)
        common = (
            chat._message_common(conv, job.info)
            if job.info.model_id
            else {
                "conversation_id": conv.id,
                "classification_effective": conv.classification_effective,
                "classification_source": conv.classification_source,
                "provider": job.provider,
                "model_id": document.model_id or "",
            }
        )
        common["provider"] = job.provider
        user = Message(
            id=chat._new_id(),
            position=position,
            role="user",
            content=job.user_text or "",
            status="complete",
            **common,
        )
        line = Message(
            id=chat._new_id(),
            position=position + 1,
            role="assistant",
            content=f"{document.title}: {summary} (version {number})",
            status="complete",
            prompt_tokens=tokens[0],
            completion_tokens=tokens[1],
            **common,
        )
        line.knowledge = _card_meta(document.id, document.from_knowledge, [], number)
        repo.add(session, user, line)
        document.message_id = line.id
        repo.record_event(
            session,
            "document_changed",
            project_id=conv.project_id,
            conversation_id=conv.id,
            body={
                "document_id": document.id,
                "version": number,
                "sections_changed": len(changed) or (1 if job.remove is not None else 0),
                "provider": job.provider,
                "file_type": document.file_type,
                "kind": document.kind,
                "op": what["op"],
                "section": what["sections"][0]["number"] if len(what["sections"]) == 1 else None,
            },
        )
        session.commit()
        emit(("done", {"document_id": document.id, "status": document.status, "version": number}))


def stop(generations: Generations, db: Database, document_id: str) -> None:
    """Stop: what is finished is kept, marked Not finished (C11)."""
    with db.session() as session:
        document = _document(session, document_id)
        conversation_id = document.conversation_id
    generation = generations.for_conversation(conversation_id)
    if generation is None:
        raise AppError("not_generating", 409)
    generation.cancel.set()
    if not generation.finished.wait(STOP_WAIT_SECONDS):
        raise AppError("stop_timeout", 504)
