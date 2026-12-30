"""Chat rules: conversations, provider moves (M-09), sending and regenerating, commitments.

Answers come from an ``AnswerSource`` (see answers.py); chat only decides whether a message
may be sent, stores both sides, and queues the content-free ``inference_completed`` event with
hiding commitments (Evidence Wire Format v1, section 8). The commitment nonces stay in chats.db.
"""

import json
import math
import queue
import re
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from aios_backend import linked_config as linked
from aios_backend import prices, privacy, retrieval
from aios_backend.apps.chat import documents, files, linked_documents, searching, titles
from aios_backend.apps.chat import masking as masking_service
from aios_backend.apps.chat import repository as repo
from aios_backend.apps.chat.answers import AnswerSource, ModelInfo
from aios_backend.apps.chat.masking import Masking
from aios_backend.apps.chat.schemas import (
    CheckOut,
    CompanyStatus,
    ContinueOut,
    ConversationOut,
    Exchange,
    FindingOut,
    GenerationOut,
    MaskPreviewIn,
    MaskPreviewOut,
    MessageOut,
    ProviderMoveOut,
    ProvidersStatus,
    RunOut,
    SavedMarkOut,
    SearchResultOut,
    SourceOut,
    SuggestOut,
    SummaryOut,
    WebOut,
    WebSourceOut,
)
from aios_backend.config import Settings
from aios_backend.errors import AppError, not_found
from aios_backend.library import answers as library_answers
from aios_backend.library import catalogue, levels
from aios_backend.library import search as library_search
from aios_backend.privacy import detect as privacy_detect
from aios_backend.privacy import rules as _masking_rules
from aios_backend.privacy.masker import Part
from aios_backend.runtime import (
    STOP_WAIT_SECONDS,
    Busy,
    Generation,
    Generations,
    Stopped,
    giving_way,
)
from aios_backend.websearch import client as websearch
from aios_backend.websearch import services as search_services
from aios_common.canonical import b64url, jcs, tagged_hash
from aios_common.logging import get_logger, log_event
from db.lookups import prompt_speed
from db.models import (
    Conversation,
    KnowledgeCheck,
    Message,
    MessageFile,
    ProviderMove,
    SavedResult,
    Summary,
    WebSearch,
)
from db.session import Database

MAX_ANSWER_TOKENS = 1500
# Providers whose answers come from outside this computer: moving there asks first (PR-03).
LEAVES = frozenset({"company", "resource"})
SYSTEM_PROMPT_TOKENS = 220
NEW_TITLE = "New conversation"
INPUT_TAG = "aios/evidence/v1/commit/input"
OUTPUT_TAG = "aios/evidence/v1/commit/output"
EVIDENCE_STATUS = {
    "complete": "ok",
    "stopped": "cancelled",
    "partial": "cancelled",
    "error": "error",
}


# ------------------------------------------------------------------ text helpers (same as the UI)
def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 3.5)


Count = Callable[[str], int]
# MVP 11.2: without the engine's count, estimate with a safety margin (a tokenizer can make more
# tokens of a text than characters / 3.5).
ESTIMATE_MARGIN = 1.2


def safe_estimate(text: str) -> int:
    return math.ceil(estimate_tokens(text) * ESTIMATE_MARGIN)


def token_counter(answers: AnswerSource, provider: str, model_id: str) -> Count:
    """Tokens as the model counts them (G-04): the engine's own tokenizer while it has the model
    loaded (``count_tokens`` on the answer source), otherwise the estimate with its safety margin.
    Counting never starts the engine. After one miss the rest of the request uses the estimate."""
    count_tokens = getattr(answers, "count_tokens", None)
    exact = callable(count_tokens)
    known: dict[str, int] = {}

    def count(text: str) -> int:
        nonlocal exact
        if not exact:
            return safe_estimate(text)
        if text not in known:
            try:
                n = count_tokens(provider, model_id, text)  # type: ignore[misc]
            except Exception:
                n = None
            if not isinstance(n, int):
                exact = False
                return safe_estimate(text)
            known[text] = n
        return known[text]

    return count


def truncate(text: str, limit: int) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def preview(text: str) -> str:
    return truncate(re.sub(r"[#*`>|\-\[\]]", "", text), 140)


def context_budget(context_length: int) -> int:
    return context_length - MAX_ANSWER_TOKENS - SYSTEM_PROMPT_TOKENS


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


# Why a linked cloud model did not answer (Option 1, part 6). When nothing at all came back, the
# exchange is taken back and the person sees which reason, with nothing sent.
PROVIDER_REFUSALS = frozenset(
    {
        "resource_key_rejected",
        "resource_no_credit",
        "resource_busy",
        "resource_unreachable",
        # The company server dropped before any words came back: the exchange is taken back and
        # the person is asked whether to carry on on this computer (design 0.9.4, M-09).
        "company_unreachable",
    }
)


class ProviderRefused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# How often an answer being written is saved, so a crash keeps the words so far (G-03).
SAVE_EVERY_S = 1.0

log = get_logger("chat")


def _sent(
    answers: AnswerSource, provider: str, messages: list[dict[str, str]]
) -> list[dict[str, str]]:
    """The messages exactly as the source will send them (with its own system prompt, if it adds
    one), so the input commitment covers the bytes the model received (G-03)."""
    prepare = getattr(answers, "prepare", None)
    return list(prepare(provider, messages)) if callable(prepare) else messages


HEALTH_CHECK_PROMPT = (
    "Find every word or short phrase in the text that reveals someone's health: an illness, "
    "condition, symptom, injury, treatment, medication, disability or pregnancy. Reply with a "
    "JSON array of the exact phrases as they appear in the text, and nothing else. Reply [] if "
    "there are none."
)
HEALTH_CHECK_CHARS = 12_000  # the newest part of the conversation the local model reads
HEALTH_PHRASE_CHARS = 80
# The longest the person waits for the health check; past it the other layers still mask.
HEALTH_CHECK_SECONDS = 20.0

HealthReader = Callable[[list[dict[str, str]]], tuple[str, ...]]


def _policy(
    session: Session,
    conv: Conversation,
    answers: AnswerSource | None = None,
    *,
    first: str | None = None,
    send_once: list[str] | None = None,
    made: "Composed | None" = None,
    prepared: linked_documents.Prepared | None = None,
) -> Masking:
    """Prompt masking for this conversation (``masking.rules``): Settings, the workspace's lists,
    the organisation's, the person's choices in this conversation and what they send this time
    (``send_once``), with the conversation's placeholders. ``first``: the new message, numbered
    first. The local-model health check is added when it applies to the project (off unless an
    operator switched it on). ``made``: the request, with the parts of documents in it;
    ``prepared``: that request as the person was shown it, which it must still be."""
    project = repo.get_project(session, conv.project_id)
    _off, _hide, _allow, mode = repo.masking_rules(
        session, project.workspace_id if project else None
    )
    health = None
    rules = masking_service.rules(session, conv, send_once=send_once or ())
    if (
        answers is not None
        and "HEALTH" not in rules.off
        and privacy.health_check_applies(mode, project.classification if project else None)
    ):
        health = lambda sent: _health_details(session, answers, conv, sent)  # noqa: E731
    masking = masking_service.for_request(
        session, conv, health, first=first, send_once=send_once or ()
    )
    if made is not None:
        masking.parts = {made.asked: made.parts}
        masking.with_documents(made.documents)
        masking.searched = made.searched
    if prepared is not None:
        masking.given, masking.shown = prepared.new, prepared.shown
        if masking.health is not None:  # found once, for the preview: the same words now
            masking.health = lambda _sent: prepared.health
    return masking


def _health_details(
    session: Session, answers: AnswerSource, conv: Conversation, sent: list[dict[str, str]]
) -> tuple[str, ...]:
    """Layer D: the local model (on this computer) names the health details in the conversation;
    they are masked as HEALTH on top of the term list. Only phrases that really are in the text
    are used, so the model cannot add anything. Without a local model, or if it fails, the other
    layers still apply."""
    text = "\n\n".join(m["content"] for m in sent if m.get("role") in ("user", "assistant"))
    if not text.strip():
        return ()
    try:
        _, info = _local_model(session, answers, conv)
        request = [
            {"role": "system", "content": HEALTH_CHECK_PROMPT},
            {"role": "user", "content": text[-HEALTH_CHECK_CHARS:]},
        ]
        reply = _capped(
            _within(answers.answer("local", info.model_id, request), HEALTH_CHECK_SECONDS)
        )
    except TimeoutError:
        log_event(log, "health_check_timeout")
        return ()
    except Exception:
        log_event(log, "health_check_unavailable")
        return ()
    found = _phrases(reply)
    folded = text.casefold()
    kept = tuple(p for p in found if p.casefold() in folded)
    log_event(log, "health_check_done", found=len(kept))
    return kept


def _within(chunks: Iterator[str], seconds: float) -> Iterator[str]:
    """The chunks, until ``seconds`` have passed: then the request is closed (the engine stops)
    and ``TimeoutError`` is raised."""
    deadline = time.monotonic() + seconds
    try:
        for chunk in chunks:
            yield chunk
            if time.monotonic() > deadline:
                raise TimeoutError
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            close()


def _phrases(reply: str) -> list[str]:
    """The JSON array of phrases in the local model's reply; anything else gives nothing."""
    start, end = reply.find("["), reply.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(reply[start : end + 1])
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [
        p.strip() for p in data if isinstance(p, str) and 2 < len(p.strip()) <= HEALTH_PHRASE_CHARS
    ]


def _outgoing(
    answers: AnswerSource,
    provider: str,
    messages: list[dict[str, str]],
    masking: Masking | None = None,
) -> tuple[list[dict[str, str]], privacy.Masked | None]:
    """What goes out, and the table to restore the answer with. A linked third-party model gets
    every message masked (prompt masking): system prompt, history, earlier answers and the new
    message, so Ask again and a conversation moved there are masked too. The company server and
    the local model get ``_sent`` unchanged. If masking fails, nothing is sent (fail closed)."""
    sent = _sent(answers, provider, messages)
    if provider != "resource":
        return sent, None
    try:
        rules = masking.rules if masking is not None else None
        if masking is not None and masking.health is not None and _masking_rules.ENABLED:
            rules = replace(masking.rules, health=masking.health(sent))
        if masking is not None:
            # A placeholder the preview gave may stand for someone else by now (another send):
            # never two values under one placeholder.
            if any(masking.table.get(k, v) != v for k, v in masking.given.items()):
                raise AppError("prepare_again", 409)
            masked = privacy.mask(
                sent,
                rules,
                table={**masking.table, **masking.given},
                first=masking.first,
                parts=masking.parts,
                known=masking.known,
            )
            if masking.searched:
                _hold_back(masking.searched, masked)
            now = masking_service.shown(masked, masking.pages)
            if masking.shown is not None and now != masking.shown:
                log_event(log, "masking_not_as_shown")
                raise AppError("prepare_again", 409)
            masked.new.update(
                {
                    k: v
                    for k, v in masking.given.items()
                    if k in masked.table and k not in masking.table
                }
            )
            if masking.remember is not None:
                masking.remember(masked)
        else:
            masked = privacy.mask(sent, rules)
    except AppError:
        raise
    except Exception as exc:
        log_event(log, "masking_failed")
        raise AppError("masking_failed", 422) from exc
    if masked.counts:
        log_event(log, "prompt_masked", **{k.lower(): n for k, n in sorted(masked.counts.items())})
    if masked.repaired:
        log_event(log, "masking_repaired", copies=masked.repaired)
    return masked.messages, masked


def _hidden(masked: privacy.Masked) -> list[tuple[str, str]]:
    """What this request hides, as (kind, value): its table holds only the placeholders in it."""
    return [(k.rsplit("_", 1)[0], v) for k, v in masked.table.items()]


def _hold_back(searched: tuple[str, ...], masked: privacy.Masked) -> None:
    """Results of a search for something the request hides do not go: they say who it is."""
    if searching.holding(searched, _hidden(masked)):
        log_event(log, "search_names_hidden")
        raise AppError("search_names_hidden", 409)


def _record_sent(
    session: Session,
    conv: Conversation,
    message_id: str,
    masked: privacy.Masked | None,
    masking: Masking,
) -> None:
    """What the linked model received, kept with the question, and for Activity how many
    documents went with it: counts only (B13, B21)."""
    if masked is None:
        return
    hidden = masking_service.record(session, conv, message_id, masked, masking)
    if masking.pages:
        repo.record_event(
            session,
            "knowledge_sent",
            project_id=conv.project_id,
            conversation_id=conv.id,
            body={
                "message_id": message_id,
                "documents": len({p.doc_id for p in masking.pages if not p.file}),
                "files": sum(1 for p in masking.pages if p.file),
                "passages": len(masking.pages),
                "hidden": hidden,
            },
        )


def _masked_field(masked: privacy.Masked | None) -> dict[str, int]:
    """Optional event fields: how many details of each kind were hidden, counts only
    (AC-PM-06), as ``masked_<category>``. Absent when nothing was masked."""
    if masked is None:
        return {}
    return {f"masked_{k.lower()}": n for k, n in sorted(masked.counts.items())}


def _commitment(tag: str, data: bytes) -> tuple[str, str]:
    """(nonce for chats.db, commitment for evidence). A fresh 32-byte nonce every time."""
    nonce = secrets.token_bytes(32)
    return b64url(nonce), tagged_hash(tag, nonce + data)


# ------------------------------------------------------------------ output shapes
def conversation_out(session: Session, conversations: list[Conversation]) -> list[ConversationOut]:
    by_conv: dict[str, list[ProviderMoveOut]] = {}
    for move in repo.moves(session, [c.id for c in conversations]):
        by_conv.setdefault(move.conversation_id, []).append(
            ProviderMoveOut(
                to=move.to_provider,
                at=move.at,
                model_id=move.model_id,
                model_name=_model_name(move.model_id) if move.model_id else None,
            )
        )
    ids = [c.id for c in conversations]
    saved = repo.saved_conversations(session, ids)
    counts = repo.complete_counts(session, ids) if saved else {}
    return [
        ConversationOut.model_validate(
            {
                **{
                    k: getattr(c, k)
                    for k in ConversationOut.model_fields
                    if k not in ("moves", "saved")
                },
                "moves": by_conv.get(c.id, []),
                "saved": _saved_mark(saved.get(c.id), counts.get(c.id, 0)),
            }
        )
        for c in conversations
    ]


def _saved_mark(saved: SavedResult | None, complete: int) -> SavedMarkOut | None:
    """Saved to my knowledge (v1.1 F22), with the messages written since (F23)."""
    if saved is None:
        return None
    return SavedMarkOut(
        doc_id=saved.doc_id, at=saved.updated_at, newer=max(0, complete - saved.covers_count)
    )


def _model_name(model_id: str) -> str:
    """A linked cloud model's name, from its resource or the price list; else its id."""
    rid = linked.resource_for(model_id)
    if rid is not None:
        return linked.model_name(rid, model_id)
    for provider in prices.current().providers.values():
        for m in provider.models:
            if m.fits(model_id):
                return m.name
    return model_id


def _answer_cost(m: Message) -> float | None:
    """An answer's estimated cost in US dollars: tokens x the provider's list price (Option 1).
    The provider's bill is the real figure."""
    if m.role != "assistant" or m.provider != "resource" or not m.model_id:
        return None
    for rid in prices.current().providers:
        price_in, price_out = prices.current().price(rid, m.model_id)
        if price_in is not None and price_out is not None:
            return linked.cost(m.prompt_tokens, m.completion_tokens, price_in, price_out)
    return None


def _web_used(session: Session, message_ids: list[str]) -> dict[str, WebOut]:
    """For each answer that used the web: its service, the words searched and the pages AIOS
    gave the AI, each address once."""
    by_message: dict[str, list[WebSearch]] = {}
    for row in repo.message_searches(session, message_ids):
        if row.message_id is not None:
            by_message.setdefault(row.message_id, []).append(row)
    out = {}
    for mid, rows in by_message.items():
        sources: dict[str, WebSourceOut] = {}
        for row in rows:
            for page in json.loads(row.pages or "[]"):
                if isinstance(page, dict) and isinstance(page.get("url"), str):
                    sources.setdefault(
                        page["url"],
                        WebSourceOut(title=str(page.get("title") or ""), url=page["url"]),
                    )
        out[mid] = WebOut(
            service=rows[0].service,
            searches=len(rows),
            words=[r.words for r in rows],
            sources=list(sources.values()),
            pages_kept=searching.GIVEN.get(mid) is not None,
        )
    return out


def message_out(session: Session, messages: list[Message]) -> list[MessageOut]:
    seqs = repo.evidence_seqs(
        session, [m.evidence_outbox_id for m in messages if m.evidence_outbox_id]
    )
    hidden = masking_service.counts(session, messages)
    web = _web_used(session, [m.id for m in messages if m.role == "assistant"])
    saved = repo.sources(session, [m.id for m in messages if m.knowledge])
    kept = repo.saved_answers(session, [m.id for m in messages if m.role == "assistant"])
    asked = repo.message_files(session, [m.id for m in messages if m.role == "user"])
    cards = repo.documents_for_messages(session, [m.id for m in messages if m.role == "assistant"])
    conv = session.get(Conversation, messages[0].conversation_id) if messages else None
    provider = conv.current_provider if conv is not None else "local"
    doc_levels = levels.of_docs(session, [s.doc_id for rows in saved.values() for s, *_ in rows])
    out = []
    for m in messages:
        seq = seqs.get(m.evidence_outbox_id) if m.evidence_outbox_id else None
        shown = hidden.get(m.id)
        out.append(
            MessageOut.model_validate(
                {
                    **{k: getattr(m, k) for k in MessageOut.model_fields if hasattr(m, k)},
                    "evidence_pending": m.evidence_outbox_id is not None and seq is None,
                    "evidence_seq": seq,
                    "previous_versions": json.loads(m.previous_versions or "[]"),
                    "cost": _answer_cost(m),
                    "hidden": shown[0] if shown else None,
                    "sent_as_is": shown[1] if shown else None,
                    "parts_sent": shown[2] if shown else None,
                    "web": web.get(m.id),
                    "knowledge": _leveled(session, m, _shown_knowledge(m), provider),
                    "sources": _sources_out(saved.get(m.id, []), doc_levels),
                    "saved_doc_id": kept.get(m.id),
                    "files": [
                        {"file_id": f.file_id, "name": f.name, "kind": f.kind, "read": f.read}
                        for f in asked.get(m.id, [])
                    ],
                    **_document_line(m, cards.get(m.id)),
                }
            )
        )
    return out


_DOCUMENT_MARKS = ("document", "document_deleted", "asked_for")


def _shown_knowledge(m: Message) -> dict[str, object] | None:
    """What an answer says about My secure knowledge. A line about a document keeps its own
    mark (``drafting._card_meta``) for staying behind, not for the window."""
    meta = _knowledge_of(m)
    return None if meta is not None and meta.get("kind") in _DOCUMENT_MARKS else meta


def _document_line(m: Message, current: str | None) -> dict[str, object]:
    """A message about a document (Documents as output F6, F10, R13): which document and version
    a card or change line is about, a line left by a deleted document, or what was picked with
    Create a document."""
    meta = _knowledge_of(m) or {}
    kind = meta.get("kind")
    version = meta.get("version")
    asked = meta.get("asked_for")
    return {
        "document_id": current
        or (str(meta["document_id"]) if kind == "document" and meta.get("document_id") else None),
        "document_version": version
        if isinstance(version, int)
        else (1 if kind == "document" else None),
        "document_deleted": kind == "document_deleted",
        "asked_for": asked
        if kind == "asked_for" and asked in ("document", "workbook", "presentation")
        else None,
    }


def _knowledge_of(m: Message) -> dict[str, object] | None:
    if not m.knowledge:
        return None
    try:
        meta = json.loads(m.knowledge)
    except ValueError:
        return None
    return meta if isinstance(meta, dict) else None


def _leveled(
    session: Session, m: Message, meta: dict[str, object] | None, provider: str
) -> dict[str, object] | None:
    """An answer from documents with its level as it is now (Security levels F9, R10) and
    whether Send this answer too may be offered for the model the conversation is on (F10)."""
    if meta is None or not (meta.get("used") or meta.get("from_answers")):
        return meta
    level = documents.answer_level(session, m)
    if level is None:  # it repeats an answer from files of the conversation, which have no level
        return meta
    may_add = documents.may_go(session, m, level, provider) and not documents.answered_here(m)
    return {**meta, "level": level, "may_add": may_add}


def _sources_out(
    rows: list[repo.SourceRow], doc_levels: dict[str, str] | None = None
) -> list[SourceOut]:
    out = []
    for s, name, doc_date, file_date, doc_kind in rows:
        # The date each source is shown with: sources that disagree are told apart (C6).
        kind, when = catalogue.date_used(doc_date, file_date)
        out.append(
            SourceOut(
                n=s.n,
                doc_id=s.doc_id,
                name=name,
                page=s.page,
                place=s.place,
                text=s.text,
                date=catalogue.shown_day(when, doc_kind).isoformat() if when else None,
                date_kind=kind if when else None,
                kind=doc_kind,
                level=(doc_levels or {}).get(s.doc_id),
            )
        )
    return out


def _knowledge_started(session: Session, message: Message) -> dict[str, object]:
    """What the document step found, sent before the answer streams (F3, F4)."""
    meta = _knowledge_of(message)
    if meta is None:
        return {}
    rows = repo.sources(session, [message.id]).get(message.id, [])
    doc_levels = levels.of_docs(session, [s.doc_id for s, *_ in rows])
    return {
        "knowledge": meta,
        "sources": [s.model_dump(mode="json") for s in _sources_out(rows, doc_levels)],
    }


# ------------------------------------------------------------------ conversations
def _conversation(session: Session, conversation_id: str) -> Conversation:
    conv = repo.get_conversation(session, conversation_id)
    if conv is None:
        raise not_found("conversation")
    return conv


def list_conversations(session: Session, project_id: str) -> list[ConversationOut]:
    if repo.get_project(session, project_id) is None:
        raise not_found("project")
    return conversation_out(session, list(repo.conversations(session, project_id)))


def get_conversation(session: Session, conversation_id: str) -> ConversationOut:
    return conversation_out(session, [_conversation(session, conversation_id)])[0]


def create_conversation(
    session: Session, settings: Settings, project_id: str, title: str | None
) -> ConversationOut:
    project = repo.get_project(session, project_id)
    if project is None:
        raise not_found("project")
    use_company = settings.company_ai and project.company_ai_enabled
    provider = "company" if use_company else "local"
    named = (title or "").strip()
    conv = Conversation(
        id=_new_id(),
        project_id=project_id,
        title=named or NEW_TITLE,
        title_auto=not named,  # a title given here is the person's: never replaced
        classification_effective=project.classification,
        classification_source="review" if project.classification_source == "review" else "project",
        provider_mode=provider,
        current_provider=provider,
        model_id=None if use_company else repo.default_model_id(session),
        archived=False,
    )
    repo.add(session, conv)
    project.updated_at = _now()
    repo.record_event(
        session,
        "conversation_created",
        project_id=project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "project_id": project_id,
            "classification": project.classification,
        },
    )
    return conversation_out(session, [conv])[0]


def update_conversation(
    session: Session,
    conversation_id: str,
    title: str | None,
    archived: bool | None,
    model_id: str | None,
    web_search: bool | None = None,
) -> ConversationOut:
    conv = _conversation(session, conversation_id)
    if web_search:  # switching on needs web search allowed and a linked service (R1, F1)
        if _searches_itself(conv):
            raise AppError("searches_the_web_itself", 409)
        _search_service(session)
    if web_search is not None:
        conv.web_search = web_search
    if title is not None:
        conv.title = title.strip() or "Untitled conversation"
        conv.title_auto = False  # renamed by the person: AIOS never changes it again
    if archived is not None:
        conv.archived = archived
    if model_id is not None:
        conv.model_id = model_id
    conv.updated_at = _now()
    session.flush()
    return conversation_out(session, [conv])[0]


def delete_conversation(session: Session, conversation_id: str) -> None:
    conv = _conversation(session, conversation_id)
    project_id = conv.project_id
    repo.delete(session, conv)
    repo.record_event(
        session,
        "conversation_deleted",
        project_id=project_id,
        conversation_id=conversation_id,
        body={"conversation_id": conversation_id, "project_id": project_id},
    )


def change_provider(
    session: Session,
    settings: Settings,
    conversation_id: str,
    to: str,
    confirmed: bool,
    resource_id: str | None = None,
    model_id: str | None = None,
) -> ConversationOut:
    """Moving to Company (needs the operator flag) or to a linked resource (needs that resource
    linked on the Resources page; ``resource_id`` None: the first linked) asks first; moving back
    to Local never asks. ``model_id`` picks one of the resource's models (None: its default);
    picking another model of the resource a conversation is on asks again too."""
    conv = _conversation(session, conversation_id)
    current = conv.current_provider
    rid = (resource_id or linked.linked_id()) if to == "resource" else None
    if to == "resource" and (rid is None or not linked.is_linked(rid)):
        raise AppError("resource_not_linked", 409)
    models = linked.model_ids(rid) if rid is not None else []
    if model_id is not None and model_id not in models:
        raise AppError("resource_model_unknown", 400)
    model = (model_id or models[0]) if rid is not None else None
    if current == to and (to != "resource" or conv.model_id == model):
        return conversation_out(session, [conv])[0]
    leaves = to in LEAVES
    if to == "company" and not settings.company_ai:
        raise AppError("company_provider_disabled", 409)
    if leaves:
        if not confirmed:
            raise AppError("confirmation_required", 400)
        repo.record_event(
            session,
            "disclosure_confirmed",
            project_id=conv.project_id,
            conversation_id=conv.id,
            body={
                "conversation_id": conv.id,
                "provider": to,
                "classification": conv.classification_effective,
            },
        )
    conv.current_provider = to
    conv.provider_mode = to
    conv.model_id = (
        model if to == "resource" else None if leaves else repo.default_model_id(session)
    )
    conv.updated_at = _now()
    repo.add(
        session,
        ProviderMove(
            conversation_id=conv.id, to_provider=to, model_id=model if to == "resource" else None
        ),
    )
    repo.record_event(
        session,
        "provider_changed",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "from": current,
            "to": to,
            "history_sent": leaves,
        },
    )
    return conversation_out(session, [conv])[0]


def list_messages(session: Session, conversation_id: str) -> list[MessageOut]:
    _conversation(session, conversation_id)
    return message_out(session, list(repo.messages(session, conversation_id)))


# ------------------------------------------------------------------ sending
def _ready_model(settings: Settings, answers: AnswerSource | None, conv: Conversation) -> ModelInfo:
    provider = conv.current_provider
    if provider == "company" and not settings.company_ai:
        raise AppError("company_provider_disabled", 409)
    if provider == "resource" and linked.resource_for(conv.model_id) is None:
        raise AppError("resource_not_linked", 409)
    if answers is None:
        raise AppError("no_model" if provider == "local" else f"{provider}_unreachable", 409)
    info = answers.model(provider, conv.model_id)
    if info is None:
        raise AppError("model_missing" if provider == "local" else f"{provider}_unreachable", 409)
    return info


def _allow_once(session: Session, conv: Conversation, allowed: bool) -> None:
    """A linked resource is asked every time (Resources page: "Each time, AIOS shows you exactly
    what would be sent and where, and waits for you to allow it"). Each allowed send is recorded."""
    if conv.current_provider != "resource":
        return
    if not allowed:
        raise AppError("allow_once_required", 400)
    rid = linked.resource_for(conv.model_id)
    row = repo.linked_resource(session, rid) if rid is not None else None
    if row is not None and row.monthly_limit is not None:
        models = linked.model_ids(row.id)
        spent = linked.spend(
            repo.model_tokens(session, models, linked.month_start(_now())),
            prices.model_prices(row.id, models, repo.model_prices(session, models)),
            (row.price_in, row.price_out),
        )
        if spent >= row.monthly_limit:
            raise AppError("resource_limit_reached", 409)
    repo.record_event(
        session,
        "disclosure_confirmed",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "provider": "resource",
            "classification": conv.classification_effective,
        },
    )


def _own_answer(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    question: str,
    history: list[Message],
    mode: str | None,
    collection: str | None,
    asked_with: bool,
) -> documents.Plan | None:
    """What AIOS answers itself in a conversation with a linked model: a question about the
    library. Nothing leaves, so there is nothing to allow. ``asked_with``: the person chose
    documents or files, or searched the web, for it; then it is about those (C8)."""
    if conv.current_provider != "resource" or asked_with:
        return None
    budget = context_budget(info.context_length)
    return linked_documents.library_answer(
        session, info, question, mode, collection, history, budget
    )


def _where(conv: Conversation, info: ModelInfo) -> str:
    """Where an answer is made: on this computer when code writes it (``LIBRARY_MODEL``),
    whatever model the conversation is on."""
    return "local" if info.model_id == documents.LIBRARY_MODEL else conv.current_provider


def _prepared(
    conv: Conversation, prepared_id: str | None, question: str, send_once: list[str] | None
) -> linked_documents.Prepared | None:
    """The request the person allowed, with the parts of documents they were shown (B12). None:
    no documents go with it. A linked model only, and only what was shown (R11)."""
    if prepared_id is None or conv.current_provider != "resource":
        return None
    found = linked_documents.PREPARED.take(prepared_id, conv.id, question)
    # Shown for one model: another one was not allowed, and may be masked by other rules.
    if found.send_once != tuple(send_once or ()) or found.model_id != conv.model_id:
        raise AppError("prepare_again", 409)
    return found


def _begin(
    generations: Generations, conv: Conversation, message_id: str, provider: str | None = None
) -> Generation:
    """``provider``: where the answer is made, when not the conversation's (``_where``)."""
    try:
        return generations.begin(conv.id, message_id, provider or conv.current_provider)
    except Busy as exc:
        raise AppError("busy", 409) from exc


def _produce(
    answers: AnswerSource,
    info: ModelInfo,
    provider: str,
    context: list[dict[str, str]],
    generation: Generation,
    on_chunk: Callable[[str], None] | None = None,
    masked: privacy.Masked | None = None,
) -> tuple[str, str, tuple[int, int] | None]:
    """Collect the answer. Returns (text, status, usage): status is complete, stopped, partial or
    error; usage is the engine's own (prompt, completion) token counts when it reported them.
    With ``masked``, placeholders in the answer become the real values as it streams, so the
    person sees, and chats.db keeps, the real answer."""
    parts: list[str] = []
    restorer = masked.stream() if masked is not None and masked.table else None

    def emit(text: str) -> None:
        generation.phase = "streaming"
        parts.append(text)
        generation.text += text
        if on_chunk is not None:
            on_chunk(text)

    def rest() -> None:
        if restorer is not None and (tail := restorer.flush()):
            emit(tail)

    if generation.cancel.is_set():  # Stop while the summary was made: nothing is sent
        return "", "stopped", None
    chunks = answers.answer(provider, info.model_id, context)
    finished = _closed_on_stop(chunks, generation.cancel)
    try:
        for chunk in chunks:
            if generation.cancel.is_set():
                rest()
                return "".join(parts), "stopped", None
            if restorer is None:
                emit(chunk)
            elif text := restorer.feed(chunk):
                emit(text)
        rest()
        status = "stopped" if generation.cancel.is_set() else "complete"
        return "".join(parts), status, _usage(chunks)
    except Exception as exc:
        rest()
        if generation.cancel.is_set():  # closed by Stop: what was written is kept
            return "".join(parts), "stopped", None
        code = getattr(exc, "code", None)
        if not parts and code in PROVIDER_REFUSALS:
            raise ProviderRefused(str(code)) from exc
        return "".join(parts), "partial" if parts else "error", None
    finally:
        finished.set()
        close = getattr(chunks, "close", None)
        if callable(close):
            close()


def _closed_on_stop(chunks: object, cancel: threading.Event) -> threading.Event:
    """Stop must work before the first word too, while the engine still reads a long prompt
    (found in testing: "stop_timeout"). A watcher closes the request as soon as ``cancel`` is
    set; setting the returned event ends the watcher."""
    finished = threading.Event()
    abort = getattr(chunks, "abort", None)
    if callable(abort):

        def watch() -> None:
            while not finished.is_set():
                if cancel.wait(0.2):
                    abort()
                    return

        threading.Thread(target=watch, name="aios-stop-watch", daemon=True).start()
    return finished


def _usage(chunks: object) -> tuple[int, int] | None:
    usage = getattr(chunks, "usage", None)
    if isinstance(usage, tuple) and len(usage) == 2 and all(isinstance(n, int) for n in usage):
        return usage[0], usage[1]
    return None


def _saver(save: Callable[[str], None], generation: Generation) -> Callable[[str], None]:
    """Save the answer so far at most every SAVE_EVERY_S seconds while it is written."""
    last = [time.monotonic()]

    def on_chunk(_chunk: str) -> None:
        now = time.monotonic()
        if now - last[0] >= SAVE_EVERY_S:
            last[0] = now
            try:
                save(generation.text)
            except Exception:
                # A failed save never ends the answer; the next save or ``_finish`` stores it.
                log_event(log, "answer_save_failed")

    return on_chunk


def _finish(
    session: Session,
    info: ModelInfo,
    conv: Conversation,
    assistant: Message,
    context: list[dict[str, str]],
    content: str,
    status: str,
    regenerate: bool,
    usage: tuple[int, int] | None = None,
    masked: privacy.Masked | None = None,
) -> None:
    """Store the answer and queue the content-free ``inference_completed`` event. ``context`` is
    what was sent (``_outgoing``); ``usage`` the engine's token counts, else an estimate;
    ``masked`` adds how many details of each kind were hidden (counts only, never values)."""
    assistant.content = content
    assistant.status = status
    assistant.model_id = info.model_id
    # Asked again after a move, the answer is the new model's (found in testing: a local answer
    # asked again on Claude kept "This computer" and showed "No AI model").
    assistant.provider = _where(conv, info)
    documents.check(session, assistant)  # B10: the sources it cites, figures not in them
    if usage is not None:
        assistant.prompt_tokens, assistant.completion_tokens = usage
    else:
        has_prompt = bool(context) and context[0]["role"] == "system"
        assistant.prompt_tokens = sum(estimate_tokens(m["content"]) for m in context) + (
            0 if has_prompt else SYSTEM_PROMPT_TOKENS
        )
        assistant.completion_tokens = estimate_tokens(assistant.content)

    input_nonce, input_commitment = _commitment(
        INPUT_TAG, jcs({"model": info.model_id, "messages": context})
    )
    output_nonce, output_commitment = _commitment(OUTPUT_TAG, assistant.content.encode("utf-8"))
    assistant.input_nonce, assistant.output_nonce = input_nonce, output_nonce
    event = repo.record_event(
        session,
        "inference_completed",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "message_id": assistant.id,
            "provider": assistant.provider,
            "model_id": evidence_model_id(info.model_id),
            "input_commitment": input_commitment,
            "output_commitment": output_commitment,
            "tokens_in": assistant.prompt_tokens,
            "tokens_out": assistant.completion_tokens,
            "status": EVIDENCE_STATUS[status],
            "regenerate": regenerate,
            **_masked_field(masked),
        },
    )
    assistant.evidence_outbox_id = event.id
    now = _now()
    conv.updated_at = now
    conv.last_message_preview = preview(assistant.content or context[-1]["content"])
    project = repo.get_project(session, conv.project_id)
    if project is not None:
        project.updated_at = now
    session.flush()


def _generate(
    session: Session,
    answers: AnswerSource,
    generations: Generations,
    info: ModelInfo,
    conv: Conversation,
    assistant: Message,
    context: list[dict[str, str]],
    regenerate: bool,
    asked: tuple[str, str] | None = None,
    send_once: list[str] | None = None,
    producer: AnswerSource | None = None,
    made: "Composed | None" = None,
    prepared: linked_documents.Prepared | None = None,
    generation: Generation | None = None,
) -> MessageOut:
    """Produce and store a whole answer in this request. Stop can end it early. ``asked``: the
    person's message (id, text), numbered first and recorded when it goes to a cloud model.
    ``producer``: what writes this answer when it is not ``answers`` (a list written by code).
    ``generation``: the one the summary was made under (``_summary_first``), if it was."""
    provider = _where(conv, info)
    generation = generation or _begin(generations, conv, assistant.id, provider)
    result: MessageOut | None = None
    try:
        # Masked before anything is stored: if masking fails, the message is not kept or sent.
        masking = _policy(
            session,
            conv,
            answers,
            first=asked[1] if asked else None,
            send_once=send_once,
            made=made,
            prepared=prepared,
        )
        sent, masked = _outgoing(answers, provider, context, masking)
        if asked is not None:
            _record_sent(session, conv, asked[0], masked, masking)
        assistant.status = "partial"  # what is left if the process stops mid-answer
        session.commit()

        def save(text: str) -> None:
            assistant.content = text
            session.commit()

        try:
            content, status, usage = _produce(
                producer or answers,
                info,
                provider,
                sent,
                generation,
                _saver(save, generation),
                masked,
            )
        except ProviderRefused as refused:
            _take_back(session, conv, assistant, regenerate)
            log_event(log, "answer_refused", error_code=refused.code)
            raise AppError(refused.code, 502) from refused
        _finish(session, info, conv, assistant, sent, content, status, regenerate, usage, masked)
        result = message_out(session, [assistant])[0]
        session.commit()  # stored before the summary job reads the conversation
        sessions = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
        _refresh_later(sessions, answers, generations, conv.id, info, generation)
        answered = Answered(conv.current_provider, info.model_id, sent, content)
        _title_later(sessions, answers, generations, conv.id, answered, generation)
        return result
    finally:
        generations.end(generation, result)


def _take_back(session: Session, conv: Conversation, assistant: Message, regenerate: bool) -> None:
    """The provider refused before writing anything: undo the exchange so it reads as never sent.
    A new question and its empty answer are removed (the text goes back into the box); asked
    again, the previous answer comes back."""
    if regenerate:
        versions = json.loads(assistant.previous_versions or "[]")
        assistant.content = versions.pop() if versions else ""
        documents.old_text_is_back(assistant)
        assistant.previous_versions = json.dumps(versions) if versions else None
        assistant.status = "complete"
    else:
        history = list(repo.messages(session, conv.id))
        at = next((i for i, m in enumerate(history) if m.id == assistant.id), None)
        doomed = [assistant]
        if at is not None and at > 0 and history[at - 1].role == "user":
            doomed.append(history[at - 1])
        for m in doomed:
            record = repo.masking_record(session, m.id)
            if record is not None:
                session.delete(record)
            repo.delete(session, m)
    session.commit()


def _usable(history: list[Message]) -> list[Message]:
    return [m for m in history if m.content and m.status in ("complete", "partial", "stopped")]


def _context(history: list[Message]) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in _usable(history)]


# ------------------------------------------------------------------ long conversations (M-07)
SUMMARY_INSTRUCTION = (
    "Summarise the conversation below so the assistant can carry on helping without it. Keep "
    "names, figures, dates, decisions and open questions. Plain sentences, at most 200 words."
)
SUMMARY_NOTE = "Summary of the earlier part of this conversation:\n"
SUMMARY_MAX_TOKENS = 400  # about 300 words: a longer summary is cut at its last full sentence
# Summaries made one after the other when the part to summarise is bigger than the model can read
# at once (the person kept writing while summaries gave way): each covers the oldest part left.
SUMMARY_ROUNDS = 8


def _summary_note(summary: Summary | None) -> list[dict[str, str]]:
    return [{"role": "system", "content": SUMMARY_NOTE + summary.content}] if summary else []


def _tokens(messages: list[Message], count: Count) -> int:
    return sum(count(m.content) for m in messages)


def _fit_history(
    session: Session,
    answers: AnswerSource,
    info: ModelInfo,
    conv: Conversation,
    history: list[Message],
    reserve: int = 0,
    count: Count | None = None,
) -> list[dict[str, str]]:
    """The context for a request, rebuilt each time (M-07, MVP 11.2): the latest summary, then
    the messages after it, newest to oldest while they fit. Nothing is summarised here, so the
    answer starts at once; ``refresh_summary`` runs in the background after the answer.

    ``reserve``: tokens kept free for what follows (the question being sent now). The newest
    message is always kept, so a regenerated answer still sees the question it answers.
    ``count``: how tokens are counted (G-04, ``token_counter``).
    """
    count = count or token_counter(answers, conv.current_provider, info.model_id)
    budget = max(context_budget(info.context_length) - reserve, 0)
    summary, after = _after_summary(session, conv, history, conv.current_provider)
    note = count(SUMMARY_NOTE + summary.content) if summary else 0
    keep = _newest_within(after, budget - note, count)
    return _summary_note(summary) + _context(keep)


def _after_summary(
    session: Session, conv: Conversation, history: list[Message], provider: str = "local"
) -> tuple[Summary | None, list[Message]]:
    """The latest summary and the usable messages it does not cover. For a model off this
    computer, answers written from documents stay behind, and so does a summary made from them
    (whole-library spec R3, T15), unless the person added them and their level allows that
    model (Security levels R11, B8; checked at the level they have now, R10, C11). A summary
    made off this computer stays too once an answer it read must. The rest is as
    ``documents.as_sent`` gives it."""
    usable = _usable(history)
    summary = repo.latest_summary(session, conv.id)
    if provider != "local":
        ids = [m.id for m in usable]
        if summary is not None:
            until = summary.covers_until_message_id
            covered = usable[: ids.index(until) + 1] if until in ids else usable
            if summary.read_answers is not None:  # else from before 0036: it may have read any
                read = set(json.loads(summary.read_answers))
                covered = [m for m in covered if m.id in read]
            elif summary.provider != "local":  # it never read those AIOS wrote here
                covered = [m for m in covered if not documents.answered_here(m)]
            if any(documents.stays_behind(session, m, provider) for m in covered):
                summary = None
        sent = (documents.as_sent(session, m, provider) for m in usable)
        usable = [m for m in sent if m is not None]
    if summary is None:
        return None, usable
    ids = [m.id for m in usable]
    if summary.covers_until_message_id in ids:
        return summary, usable[ids.index(summary.covers_until_message_id) + 1 :]
    return summary, usable


def _newest_within(messages: list[Message], room: int, count: Count) -> list[Message]:
    """The newest messages whose tokens fit ``room``; always at least the newest one."""
    keep: list[Message] = []
    used = 0
    for m in reversed(messages):
        cost = count(m.content)
        if keep and used + cost > room:
            break
        keep.insert(0, m)
        used += cost
    return keep


def refresh_summary(
    session: Session,
    answers: AnswerSource,
    info: ModelInfo,
    conv: Conversation,
    gives_way: tuple[Generations, Generation | None] | None = None,
    cancel: threading.Event | None = None,
) -> Summary | None:
    """After an answer (MVP 11.2): once the messages after the latest summary take more than
    three quarters of the budget, summarise all but the newest quarter. The next request then has
    a current summary and room for the question, and the next refresh is half a budget of new
    messages away (not after every answer). When the part to summarise does not fit the model at
    once, its oldest part is summarised first, then the rest with that summary, until none is
    due. Each round is stored at once, so the database is not held while the next one is
    written. Returns the newest summary made, or None."""
    made = None
    for _ in range(SUMMARY_ROUNDS):
        due = _summary_due(session, answers, info, conv)
        if due is None:
            break
        summary, older = due
        if made is not None and (summary is None or summary.id != made.id):
            break  # the next round would not build on it: the same request would be sent again
        new = _summarise(session, answers, info, conv, summary, older, gives_way, cancel)
        if new is None:
            break
        session.commit()
        made = new
    return made


def _summary_due(
    session: Session, answers: AnswerSource, info: ModelInfo, conv: Conversation
) -> tuple[Summary | None, list[Message]] | None:
    """The latest summary and the messages to summarise now, or None when no summary is due:
    the messages after the latest summary take more than three quarters of the budget."""
    if info.model_id == documents.LIBRARY_MODEL:
        return None  # a list or summary written by code: no model to summarise with
    count = token_counter(answers, conv.current_provider, info.model_id)
    budget = context_budget(info.context_length)
    summary, after = _after_summary(
        session, conv, list(repo.messages(session, conv.id)), conv.current_provider
    )
    note = count(SUMMARY_NOTE + summary.content) if summary else 0
    if note + _tokens(after, count) <= budget * 3 // 4:
        return None
    keep = _newest_within(after, budget // 4, count)
    older = after[: len(after) - len(keep)]
    return (summary, older) if older else None


def _summary_first(
    session: Session,
    answers: AnswerSource,
    generations: Generations,
    info: ModelInfo,
    conv: Conversation,
    message_id: str,
) -> Generation | None:
    """Before an answer, when the summary is due and was not made in the background (the person
    kept writing, and the background summary gave way): make it now, then answer with it. MVP
    11.2 would otherwise leave the oldest messages out with nothing covering them, and on the
    local engine a prompt whose start moves on every message is read again in full each time.

    The answer is shown at once as "preparing" under ``message_id``, the id it keeps (MVP: a
    "Preparing context" indicator while a long prompt is processed). A summary already being
    made in the background is waited for, not stopped and made again.

    Returns the generation the answer goes on under, so Stop works all through: pressed while
    the summary is made or waited for, the summary is not kept, and the caller sends no answer
    request (``_stopped_early``). None when no summary was due. The caller ends it if it fails
    before the answer is written."""
    if _summary_due(session, answers, info, conv) is None:
        return None
    # A write still pending here (the Allow once record) would hold the database: the background
    # summary could not store itself until it timed out, and was then made again.
    session.commit()
    try:
        generation = generations.begin(conv.id, message_id, conv.current_provider, spare=conv.id)
    except Busy as exc:
        raise AppError("busy", 409) from exc
    try:
        # The background summary, if it is being made. Stopped while waiting: it is stopped too.
        if not generations.background.join(conv.id, until=generation.cancel):
            generations.background.stop_all()
            log_event(log, "summary_stopped")
            return generation
        session.expire_all()  # what it stored
        if refresh_summary(session, answers, info, conv, cancel=generation.cancel) is not None:
            session.commit()
    except BaseException:
        generations.end(generation)
        raise
    return generation


def _stopped_early(generation: Generation | None) -> bool:
    return generation is not None and generation.cancel.is_set()


def _stopped_exchange(
    session: Session, conv: Conversation, info: ModelInfo, text: str, answer_id: str
) -> tuple[Message, Message]:
    """Stop was pressed before the answer was asked for: the question is kept, with an empty
    answer marked stopped. Nothing was sent to the model."""
    position = repo.next_position(session, conv.id)
    common = _message_common(conv, info)
    user = Message(
        id=_new_id(), position=position, role="user", content=text, status="complete", **common
    )
    assistant = Message(
        id=answer_id,
        position=position + 1,
        role="assistant",
        content="",
        status="stopped",
        **common,
    )
    repo.add(session, user, assistant)
    session.commit()
    return user, assistant


def _refresh_later(
    sessions: Callable[[], Session],
    answers: AnswerSource,
    generations: Generations,
    conversation_id: str,
    info: ModelInfo,
    after: Generation | None = None,
) -> None:
    """Refresh the conversation's summary in the background, after the answer is stored (the
    answer ``after``). A question in this conversation waits for it (``_summary_first``): it is
    the summary that question needs. An answer in another conversation stops it (``giving_way``);
    nothing of it is kept, and it is made later, first thing when this conversation is asked."""
    if info.model_id == documents.LIBRARY_MODEL:
        return  # a list or summary written by code: no model to summarise with

    def work() -> None:
        with sessions() as session:
            conv = repo.get_conversation(session, conversation_id)
            made = (
                refresh_summary(session, answers, info, conv, (generations, after))
                if conv
                else None
            )
            if made is not None:
                session.commit()

    generations.background.start(conversation_id, work)


@dataclass(frozen=True)
class Answered:
    """The request an answer was written for, as sent, and the answer: a title request can then
    continue the conversation the local engine holds (``titles.follow_up``)."""

    provider: str
    model_id: str
    messages: list[dict[str, str]]
    answer: str


def _title_later(
    sessions: Callable[[], Session],
    answers: AnswerSource,
    generations: Generations,
    conversation_id: str,
    answered: Answered | None = None,
    after: Generation | None = None,
) -> None:
    """Title the conversation in the background after an answer, with the local model only when it
    is already running: never a cloud or company model (an extra request the person did not
    allow), never loading a model only for a title. ``after``: the answer this title follows,
    which may still be ending when the job starts. Tried after each of the first answers until a
    title is made; a title the person typed is never replaced. Logs hold no title.

    The engine has one slot, so the person's next message would wait for a title being written:
    no title starts while another answer is being written, and one being written is stopped when
    an answer begins (``runtime.giving_way``). It is tried again after that answer."""
    loaded = getattr(answers, "loaded_local", None)

    def work() -> None:
        with sessions() as session:
            conv = repo.get_conversation(session, conversation_id)
            if conv is None or not conv.title_auto:
                return
            done = [m for m in repo.messages(session, conv.id) if m.status == "complete"]
            replies = [m for m in done if m.role == "assistant" and m.content.strip()]
            first = next((m for m in done if m.role == "user"), None)
            if first is None or not replies or len(replies) > titles.TITLE_TRIES:
                return
            model_id = loaded() if callable(loaded) else None
            if not isinstance(model_id, str) or answers.model("local", model_id) is None:
                return  # not running now: the title by rules stays; tried after the next answer
            if (
                answered is not None
                and answered.provider == "local"
                and answered.model_id == model_id
            ):
                messages = titles.follow_up(answered.messages, answered.answer)
            else:
                messages = titles.request(first.content, replies[0].content)
            try:
                with giving_way(
                    generations, answers.answer("local", model_id, messages), after
                ) as chunks:
                    reply: str | None = _capped_to(chunks, titles.TITLE_MAX * 4)
            except Stopped:
                log_event(log, "title_stopped")
                return
            except Exception:
                reply = None
            if reply is None:
                log_event(log, "title_failed")
                return
            title = titles.clean(reply)
            if title is None:
                log_event(log, "title_odd")
                return
            session.refresh(conv)
            if not conv.title_auto:
                return  # renamed while the title was being written
            conv.title = title
            conv.title_auto = False
            session.commit()
            log_event(log, "title_made")

    generations.background.start(f"title:{conversation_id}", work)


def _capped_to(chunks: Iterator[str], limit: int) -> str:
    """The reply, at most ``limit`` characters: past it the request is closed (the engine stops)."""
    parts: list[str] = []
    length = 0
    try:
        for chunk in chunks:
            parts.append(chunk)
            length += len(chunk)
            if length > limit:
                break
    finally:
        close = getattr(chunks, "close", None)
        if callable(close):
            close()
    return "".join(parts)[:limit]


def _until_set(chunks: Iterable[str], cancel: threading.Event) -> Iterator[str]:
    for chunk in chunks:
        if cancel.is_set():
            return
        yield chunk


def _capped(chunks: Iterator[str]) -> str:
    """The summary text, at most ``SUMMARY_MAX_TOKENS``: past the cap the request is closed (the
    engine stops) and the text ends at its last full sentence."""
    parts: list[str] = []
    length = 0
    limit = int(SUMMARY_MAX_TOKENS * 3.5)
    try:
        for chunk in chunks:
            parts.append(chunk)
            length += len(chunk)
            if length > limit:
                text = "".join(parts)[:limit]
                end = max(text.rfind(". "), text.rfind(".\n"))
                return (text[: end + 1] if end > 0 else text).strip()
    finally:
        close = getattr(chunks, "close", None)
        if callable(close):
            close()
    return "".join(parts).strip()


def _summarise(
    session: Session,
    answers: AnswerSource,
    info: ModelInfo,
    conv: Conversation,
    previous: Summary | None,
    older: list[Message],
    gives_way: tuple[Generations, Generation | None] | None = None,
    cancel: threading.Event | None = None,
) -> Summary | None:
    """Summarise ``older`` (after the previous summary) with the same model, through the router
    and the gateway like any answer. Stored, and recorded as a content-free inference event.
    Returns None when the model gave nothing; the request then goes on with the newest messages.
    ``cancel``: Stop, pressed while the summary is made before an answer. The request is closed
    at once and nothing of it is kept.

    The previous summary and the oldest messages are what the model reads: they hold what was
    said first (who the person is, what they want) and everything summarised before. Messages
    that do not fit are left for the next summary (``refresh_summary``), never cut from the start.
    Counted with the safety margin (``safe_estimate``): a tokenizer can make more tokens of a text
    than the estimate, and a request filled to the last estimated token would then not fit.
    """
    room = context_budget(info.context_length) - safe_estimate(SUMMARY_INSTRUCTION)
    lines = [f"Earlier summary: {previous.content}"] if previous else []
    used = sum(safe_estimate(line) + 1 for line in lines)  # + 1: the blank line between
    taken: list[Message] = []
    for m in older:
        line = f"{'User' if m.role == 'user' else 'Assistant'}: {m.content}"
        cost = safe_estimate(line) + 1
        if taken and used + cost > room:
            break
        taken.append(m)
        lines.append(line)
        used += cost
    older = taken
    transcript = "\n\n".join(lines)
    if safe_estimate(transcript) > room:  # one message alone is too long: its start is kept
        transcript = transcript[: int(room * 3.5 / ESTIMATE_MARGIN)]
    messages = [
        {"role": "system", "content": SUMMARY_INSTRUCTION},
        {"role": "user", "content": transcript},
    ]
    try:
        messages, masked = _outgoing(
            answers, conv.current_provider, messages, _policy(session, conv, answers)
        )
        if cancel is not None and cancel.is_set():
            raise Stopped
        chunks = answers.answer(conv.current_provider, info.model_id, messages)
        if gives_way is not None:
            with giving_way(gives_way[0], chunks, gives_way[1]) as reading:
                text = _capped(reading)
        elif cancel is not None:
            finished = _closed_on_stop(chunks, cancel)
            try:
                text = _capped(_until_set(chunks, cancel))
            finally:
                finished.set()
                close = getattr(chunks, "close", None)
                if callable(close):
                    close()
            if cancel.is_set():
                raise Stopped
        else:
            text = _capped(chunks)
    except Stopped:
        log_event(log, "summary_stopped")
        return None
    except Exception:
        return None
    if masked is not None:
        text = masked.restore(text)  # the summary is kept with the real values, like answers
    if not text:
        return None
    # The answers it holds something of, also through the summary it was built on. A line AIOS put
    # in an answer's place says nothing of it.
    read = [m.id for m in older if m.role == "assistant" and m.content != documents.ANSWERED_HERE]
    known = previous is None or previous.read_answers is not None
    if previous is not None and previous.read_answers is not None:
        read = [*json.loads(previous.read_answers), *read]
    summary = Summary(
        id=_new_id(),
        conversation_id=conv.id,
        read_answers=json.dumps(read) if known else None,
        covers_until_message_id=older[-1].id,
        content=text,
        classification_effective=conv.classification_effective,
        classification_source=conv.classification_source,
        model_id=info.model_id,
        provider=conv.current_provider,
    )
    repo.add(session, summary)
    _, input_commitment = _commitment(
        INPUT_TAG, jcs({"model": info.model_id, "messages": messages})
    )
    _, output_commitment = _commitment(OUTPUT_TAG, text.encode("utf-8"))
    repo.record_event(
        session,
        "inference_completed",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "message_id": summary.id,
            "provider": conv.current_provider,
            "model_id": evidence_model_id(info.model_id),
            "input_commitment": input_commitment,
            "output_commitment": output_commitment,
            "tokens_in": sum(estimate_tokens(m["content"]) for m in messages),
            "tokens_out": estimate_tokens(text),
            "status": "ok",
            "regenerate": False,
            "purpose": "summary",
            **_masked_field(masked),
        },
    )
    session.flush()
    return summary


def summary_of(session: Session, conversation_id: str) -> SummaryOut | None:
    _conversation(session, conversation_id)
    row = repo.latest_summary(session, conversation_id)
    if row is None:
        return None
    return SummaryOut(
        id=row.id,
        conversation_id=row.conversation_id,
        covers_until_message_id=row.covers_until_message_id,
        content=row.content,
        classification_effective=row.classification_effective,
        classification_source=row.classification_source,
        model_id=row.model_id,
        provider=row.provider,
        created_at=row.created_at,
    )


def _check_size(
    session: Session, conv: Conversation, info: ModelInfo, text: str, count: Count = estimate_tokens
) -> None:
    """A local message that cannot fit the model's context is refused, and the refusal recorded."""
    if conv.current_provider != "local":
        return
    needed, budget = count(text), context_budget(info.context_length)
    if needed > budget:
        repo.record_event(
            session,
            "refusal",
            actor="app",
            project_id=conv.project_id,
            conversation_id=conv.id,
            body={"reason": "message_too_large", "tokens": needed, "budget": budget},
        )
        session.commit()  # the refusal is recorded even though the request fails
        raise AppError("message_too_large", 413)


# Said to the model when documents go with a question and the document step gave no rules of its
# own: small models otherwise repeat an earlier "I cannot access your files" from the
# conversation (found in testing).
DOCUMENTS_NOTE = (
    "The person's own documents from My secure knowledge are below, as text AIOS read on this "
    "computer. You can read them: answer from them. Never say that you cannot access, open or "
    "read their files, even if an earlier answer in this conversation said so."
)


def _document_rules(plan: "documents.Plan | None", found: bool) -> str | None:
    """How to answer from the documents that go with this question (``found``), or what AIOS
    searched when it found nothing. They go in the question with the passages, not in the
    system message: the start of the prompt then stays the same, so the local engine does not
    read the whole conversation again on a document question and on the one after it. Measured
    on Light and Standard (2026-12-18): no refusals and no rule repeated either way, and
    Standard cited its passages 10 times in 10 here against 3 in 10 from the system message."""
    rules = plan.rules if plan is not None and plan.rules else None
    return (rules or DOCUMENTS_NOTE) if found else rules


KNOWLEDGE_NOTE = (
    "You can read the person's documents: their text is below. Never say you cannot access "
    "their files. "
    "Here is the document text the person attached from My secure knowledge. Answer the "
    "question below from it and say which document and page you used.\n"
)
KNOWLEDGE_SHARE = 2  # documents take at most 1/2 of the context budget
# On this computer the engine reads a long prompt slowly (a few tokens a second on a small CPU):
# a document question sends at most this much of the document, the parts that match best.
LOCAL_DOCUMENT_TOKENS = 2_000


# The question as the model reads it: how to answer from the documents, the document text, then
# this and the question. Small models find a document in the question far more reliably than in a
# system note.
ASKED = "\n\n---\nQuestion: "


SKILLS_NOTE = "Skills the person has turned on. Follow each one when it applies:\n"


def _skills_note(session: Session) -> str | None:
    """The instructions of the skills that are on (Add skills to my AI)."""
    instructions = [i for i in repo.enabled_skill_instructions(session) if i.strip()]
    return SKILLS_NOTE + "\n".join(f"- {i.strip()}" for i in instructions) if instructions else None


def _knowledge_note(
    session: Session,
    info: ModelInfo,
    knowledge_ids: list[str] | None,
    question: str = "",
    provider: str = "local",
) -> str | None:
    """The chosen documents as one note: whole when they fit, else the parts that answer the
    question, by page (``aios_backend.retrieval``; up to 50 pages each). Unknown ids are
    refused. Documents are used only on this computer: a conversation on the company server
    or a linked cloud resource never sends them, whatever the window asks for."""
    ids = list(dict.fromkeys(knowledge_ids or []))
    if not ids or provider != "local":
        return None
    docs = repo.knowledge_docs(session, ids)
    if len(docs) != len(ids):
        raise not_found("document")
    ready = [d for d in docs if d.status == "ready" and d.text.strip()]
    if not ready:
        return None
    room = context_budget(info.context_length) // KNOWLEDGE_SHARE - estimate_tokens(KNOWLEDGE_NOTE)
    if provider == "local":
        room = min(room, LOCAL_DOCUMENT_TOKENS)
    room_chars = max(room, 0) * 3  # about 3 characters a token
    chosen = retrieval.select(
        [(d.name, d.text, d.pages) for d in ready],
        question,
        room_chars,
        [retrieval.reading(d.overview, d.notes) for d in ready],
    )
    parts = [f"--- {name} ---\n{_plain_headings(body)}" for name, body in chosen]
    return KNOWLEDGE_NOTE + "\n\n".join(parts)


# The reader's heading lines ("[Heading: Notice]", ``library.reader.heading_mark``). Found in
# testing: a small model copied the mark into its answer, so the model reads the heading alone.
_HEADING_LINE = re.compile(r"^\[Heading: (.*)\]$", re.M)


def _plain_headings(text: str) -> str:
    return _HEADING_LINE.sub(r"\1", text)


def _search_off_note(session: Session, conv: Conversation) -> str | None:
    """Search the web is off (F9): the model says so in one line instead of guessing."""
    if conv.web_search or _searches_itself(conv):
        return None
    return searching.OFF_NOTE if repo.web_search_allowed(session) else searching.APP_OFF_NOTE


def _document_step(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    question: str,
    knowledge_ids: list[str] | None,
    mode: str | None,
    collection: str | None,
    history: list[Message],
) -> tuple[str | None, documents.Plan | None]:
    """The documents for a question: the files chosen in the composer (Chosen files), else the
    library in Auto (whole-library spec v1.0). Returns the note for the model and the plan. A
    linked model gets none here (``linked_documents``); the plan then says what stayed."""
    if conv.current_provider == "resource":
        budget = context_budget(info.context_length)
        stays = linked_documents.pick(
            session, conv, info, question, knowledge_ids, mode, collection, history, budget
        )
        if stays is not None:
            left = stays.left_out + len(stays.blocked)
            meta = {**stays.meta, "local_only": True, "used": False, "left_out": left}
            return None, documents.Plan(stays.kind, meta=meta)
    chosen = _knowledge_note(session, info, knowledge_ids, question, conv.current_provider)
    if chosen is not None:
        ids = list(dict.fromkeys(knowledge_ids or []))
        level = levels.of_sources(session, ids)  # Security levels R9, C5
        return chosen, documents.Plan(documents.Kind.ANSWER, meta=documents.chosen_meta(ids, level))
    if knowledge_ids:
        return None, None
    p = documents.plan(
        session,
        question,
        conv.current_provider,
        info,
        context_budget(info.context_length),
        history,
        mode,
        collection,
    )
    if p is not None and p.whole:  # the summary of one document, read like a chosen file (C9)
        return _knowledge_note(session, info, p.whole, question, conv.current_provider), p
    return (p.note if p is not None else None), p


def _files_step(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    question: str,
    ids: list[str] | None,
    results: str | None = None,
    pick: linked_documents.Pick | None = None,
) -> files.Step | None:
    """The files of the conversation the question is asked with (Files in a conversation v1.0).
    On this computer the room follows ``room_tokens`` (B8): what the engine reads in about 30
    seconds. A linked model gets the files of the ``pick``, which the person was shown."""
    if pick is not None and pick.files:
        if set(ids or []) != set(pick.files):  # one was added or removed since
            raise AppError("prepare_again", 409)
        room = min(linked_documents.FILE_TOKENS, context_budget(info.context_length) // 2)
        chars = room * linked_documents.CHARS_PER_TOKEN
        return files.step(
            session, conv.id, pick.files, question, conv.current_provider, chars, allowed=True
        )
    if not ids:
        return None
    room = _files_room(session, conv, info)
    return files.step(
        session,
        conv.id,
        ids,
        question,
        conv.current_provider,
        room * library_answers.CHARS_PER_TOKEN,
        taken=len(results or ""),  # C16: web results and file text share the room
    )


def _files_room(session: Session, conv: Conversation, info: ModelInfo) -> int:
    """Tokens of file text for a question on this computer (B8): what the engine reads in about
    30 seconds (``room_tokens``)."""
    speed = prompt_speed(session, info.model_id)
    budget = context_budget(info.context_length)
    return library_answers.room_tokens(info.context_length, budget, speed)


def _mark_files(message: Message, step: files.Step | None) -> None:
    """An answer the local AI wrote from files is marked (R11): it stays behind when the
    conversation moves to another model, unless the person adds it."""
    if step is None or not step.used or message.provider != "local":
        return  # R11: only an answer the local AI wrote from files is marked
    meta = _knowledge_of(message) or {"kind": "none", "used": False}
    meta["from_files"] = step.used
    message.knowledge = json.dumps(meta)


def _files_used(session: Session, conv: Conversation, step: files.Step) -> None:
    """Activity: how many files a question was asked with and how many were read (R12)."""
    repo.record_event(
        session,
        "file_used",
        actor="app",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "files": len(step.rows),
            "read": step.used,
            "local_only": step.local_only,
            # R12: the question's ID; its message_files rows hold each file's ID and kind. An
            # evidence body holds flat values only, never a list.
            "message_id": next((r.message_id for r in step.rows if r.message_id), None),
        },
    )


@dataclass
class Composed:
    """A request before masking: the messages, and what the last one is made of."""

    context: list[dict[str, str]]
    plan: documents.Plan | None
    asked: str  # the content of the last message: notes, documents, then the question
    parts: list[Part] = field(default_factory=list)
    documents: linked_documents.Documents | None = None
    searched: tuple[str, ...] = ()  # the words of the searches whose pages are in it


def _compose(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    info: ModelInfo,
    text: str,
    history: list[Message],
    count: Count,
    *,
    knowledge_ids: list[str] | None = None,
    mode: str | None = None,
    collection: str | None = None,
    results: str | None = None,
    fstep: files.Step | None = None,
    pick: linked_documents.Pick | None = None,
    own: documents.Plan | None = None,
) -> Composed:
    """The request for a question: a new one, one asked again, or the preview of either. Nothing
    is stored. ``results``: the web pages for it, in front of it with any documents; ``fstep``:
    the files of the conversation it is asked with; while there are any, Auto does not also
    search the library (C8). ``pick``: the parts of documents for a linked model; ``own``: the
    answer, when AIOS writes it itself (``_own_answer``)."""
    off = None if results else _search_off_note(session, conv)
    extra = "\n\n".join(n for n in (_skills_note(session), off) if n)
    opened = None
    if pick is not None:
        given = fstep.given if fstep else []
        opened = linked_documents.open_(session, conv, pick, given, history)
        note, plan = "".join(p.text for p in opened.parts), opened.plan
    elif own is not None:
        note, plan = None, own
    elif fstep is not None and not knowledge_ids:
        note, plan = None, None  # C8: the files answer it; the library is not searched too
    else:
        note, plan = _document_step(
            session, conv, info, text, knowledge_ids, mode, collection, history
        )
    file_note = fstep.note if fstep is not None else None
    rules = _document_rules(plan, bool(note or file_note))
    before = [[Part(rules)]] if rules else []
    # Web pages are public: masked with the lighter rule (Document masking R16, B18).
    before += [[Part(results, light=True)]] if results else []
    before += [[Part(file_note)]] if file_note else []
    before += [opened.parts if opened is not None else [Part(note)]] if note else []
    parts = [p for n, group in enumerate(before) for p in ([Part("\n\n")] if n else []) + group]
    parts += [Part(ASKED), Part(text)] if parts else [Part(text)]
    asked = "".join(p.text for p in parts)
    reserve = count(asked) + (count(extra) if extra else 0)
    earlier = _fit_history(session, answers, info, conv, history, reserve=reserve, count=count)
    if extra:
        if earlier and earlier[0]["role"] == "system":  # one note: skills, documents, summary
            earlier[0] = {"role": "system", "content": f"{extra}\n\n{earlier[0]['content']}"}
        else:
            earlier.insert(0, {"role": "system", "content": extra})
    return Composed([*earlier, {"role": "user", "content": asked}], plan, asked, parts, opened)


def _new_exchange(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    info: ModelInfo,
    text: str,
    knowledge_ids: list[str] | None = None,
    count: Count | None = None,
    mode: str | None = None,
    collection: str | None = None,
    results: str | None = None,
    attachment_ids: list[str] | None = None,
    pick: linked_documents.Pick | None = None,
    own: documents.Plan | None = None,
    assistant_id: str | None = None,
) -> tuple[Message, Message, Composed]:
    """Add the user's message and an empty answer; returns them with the request to send
    (``_compose``). ``attachment_ids``: the files of the conversation it is asked with."""
    count = count or token_counter(answers, conv.current_provider, info.model_id)
    history = list(repo.messages(session, conv.id))
    fstep = _files_step(session, conv, info, text, attachment_ids, results, pick)
    made = _compose(
        session,
        answers,
        conv,
        info,
        text,
        history,
        count,
        knowledge_ids=knowledge_ids,
        mode=mode,
        collection=collection,
        results=results,
        fstep=fstep,
        pick=pick,
        own=own,
    )
    plan = made.plan
    position = repo.next_position(session, conv.id)
    common = _message_common(conv, documents.written_model(info) if own is not None else info)
    user = Message(
        id=_new_id(), position=position, role="user", content=text, status="complete", **common
    )
    assistant = Message(
        id=assistant_id or _new_id(),
        position=position + 1,
        role="assistant",
        content="",
        status="error",
        **common,
    )
    repo.add(session, user, assistant)
    if plan is not None:
        documents.save(session, assistant, conv.project_id, conv.id, plan)
    if fstep is not None:
        for row in fstep.rows:
            row.message_id = user.id
        repo.set_message_files(session, user.id, fstep.rows)
        _files_used(session, conv, fstep)
        _mark_files(assistant, fstep)
    if plan is None or plan.written is None:  # code that writes a list reads no earlier answer
        documents.mark_repeats(session, assistant, history, conv.current_provider)
    if not history and conv.title == NEW_TITLE:
        # At once, by rules: the topic of the first message without "hi" or "my name is"; the
        # local model may give a better one after the answer (_title_later).
        conv.title = titles.rule_title(text)
    return user, assistant, made


def _producer(
    answers: AnswerSource, info: ModelInfo, plan: documents.Plan | None
) -> tuple[AnswerSource, ModelInfo]:
    """What writes the answer: the model, or code for a list or a summary of the library (R7)."""
    if plan is not None and plan.written is not None:
        made = documents.written_model(info)
        return documents.Written(plan.written, made), made
    return answers, info


# What the evidence outbox accepts (db.outbox): an id that already fits is recorded unchanged.
_OUTBOX_SAFE = re.compile(r"[A-Za-z0-9_.:+\-]{1,128}")


def evidence_model_id(model_id: str) -> str:
    """A model id the evidence record can hold. Every id that could be recorded before is kept
    exactly as it is. Only an id the outbox would refuse, such as a provider's own name with a
    "/" ("perplexity/sonar"), is written in the Evidence Wire Format v1 form: lower case, other
    characters as "-". The provider is always sent its own name; the input commitment covers that
    name exactly as sent."""
    if _OUTBOX_SAFE.fullmatch(model_id):
        return model_id
    value = re.sub(r"[^a-z0-9._-]", "-", model_id.lower()).lstrip("._-")[:64]
    return value if re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", value) else "unknown"


def _message_common(conv: Conversation, info: ModelInfo) -> dict[str, str]:
    return {
        "conversation_id": conv.id,
        "classification_effective": conv.classification_effective,
        "classification_source": conv.classification_source,
        "provider": _where(conv, info),
        "model_id": info.model_id,
    }


def _clean(text: str) -> str:
    clean = text.strip()
    if not clean:
        raise AppError("empty_message", 422)
    return clean


def send(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    text: str,
    knowledge_ids: list[str] | None = None,
    allowed: bool = False,
    send_once: list[str] | None = None,
    mode: str | None = None,
    collection: str | None = None,
    search_id: str | None = None,
    attachment_ids: list[str] | None = None,
    prepared_id: str | None = None,
) -> Exchange:
    conv = _conversation(session, conversation_id)
    clean = _clean(text)
    info = _ready_model(settings, answers, conv)
    history = list(repo.messages(session, conv.id))
    asked_with = bool(knowledge_ids or attachment_ids or search_id or prepared_id)
    own = _own_answer(session, conv, info, clean, history, mode, collection, asked_with)
    if own is None:
        _allow_once(session, conv, allowed)
    assert answers is not None  # checked by _ready_model
    count = token_counter(answers, conv.current_provider, info.model_id)
    _check_size(session, conv, info, clean, count)
    if generations.busy():
        raise AppError("busy", 409)
    prepared = _prepared(conv, prepared_id, clean, send_once)
    found = searching.ROUNDS.get(search_id, conv.id) if search_id else None
    results, given = (
        searching.note(found.found, _search_room(conv, info, found.rounds, prepared))
        if found is not None
        else (None, {})
    )
    answer_id = _new_id()
    # An answer AIOS writes itself sends nothing, so no summary is made for it either (F8).
    generation = (
        None
        if own is not None
        else _summary_first(session, answers, generations, info, conv, answer_id)
    )
    try:
        if _stopped_early(generation):
            asked, stopped = _stopped_exchange(session, conv, info, clean, answer_id)
            exchange = Exchange(
                user=message_out(session, [asked])[0], assistant=message_out(session, [stopped])[0]
            )
            assert generation is not None
            generations.end(generation, exchange.assistant)
            return exchange
        # Begun before the documents are read and the words masked: both may ask the local
        # model, and the background gives way to the question from here (``Generations.begin``).
        where = "local" if own is not None else conv.current_provider
        generation = generation or _begin(generations, conv, answer_id, where)
        user, assistant, made = _new_exchange(
            session,
            answers,
            conv,
            info,
            clean,
            knowledge_ids,
            count,
            mode=mode,
            collection=collection,
            results=results,
            attachment_ids=attachment_ids,
            pick=prepared.pick if prepared is not None else None,
            own=own,
            assistant_id=answer_id,
        )
        if found is not None:  # the answer keeps its words and the pages the AI was given (B8)
            made.searched = tuple(f.words for f in found.found)
            kept = []
            for row in repo.web_searches(session, [f.row_id for f in found.found]):
                row.message_id = assistant.id
                # Only titles and addresses for good: Brave allows only temporary storage of
                # results.
                row.pages = json.dumps([{"title": p.title, "url": p.url} for p in given[row.id]])
                kept.append(searching.Found(row.words, given[row.id], row.id))
            # The page text stays in memory for a while, so Ask again reads the same pages.
            searching.GIVEN.keep(assistant.id, kept)
            session.flush()
        producer, made_by = _producer(answers, info, made.plan)
        assistant_out = _generate(
            session,
            answers,
            generations,
            made_by,
            conv,
            assistant,
            made.context,
            False,
            (user.id, clean),
            send_once,
            producer,
            made,
            prepared,
            generation,
        )
        if found is not None:  # only now: a request refused before it left is shown again
            searching.ROUNDS.end(found.id)
        return Exchange(user=message_out(session, [user])[0], assistant=assistant_out)
    finally:
        if generation is not None:
            generations.end(generation)  # ended already, unless it failed before the answer


# ------------------------------------------------------------------ web search
def _search_service(session: Session) -> str:
    """The linked search service, if web search can run at all: allowed in Settings (R1) and a
    service linked (its key in the key store)."""
    if not repo.web_search_allowed(session):
        raise AppError("web_search_off", 409)
    service = linked.search_id()
    if service is None:
        raise AppError("search_not_linked", 409)
    return service


def _searches_itself(conv: Conversation) -> bool:
    """Perplexity searches the web itself: AIOS search stays off there, so the person does not
    search, and pay, twice (decision 6 of the flows document)."""
    return conv.current_provider == "resource" and masking_service.resource_of(conv) == "perplexity"


def _search_ready(session: Session, conv: Conversation) -> str:
    """The service to search with in this conversation: Search the web must be on here too."""
    if _searches_itself(conv):
        raise AppError("searches_the_web_itself", 409)
    service = _search_service(session)
    if not conv.web_search:
        raise AppError("web_search_switched_off", 409)
    return service


def _search_room(
    conv: Conversation,
    info: ModelInfo,
    rounds: int,
    prepared: linked_documents.Prepared | None = None,
) -> int:
    """How many characters of web text this question may take (B3). The text the person allowed
    (``prepared``) goes as they saw it, so for a linked model the web results give way to it,
    and to the newest messages of the conversation."""
    budget = context_budget(info.context_length)
    tokens = searching.room_tokens(conv.current_provider == "local", budget, rounds)
    room = tokens * searching.CHARS_PER_TOKEN
    if prepared is None:
        return room
    # Counted as ``safe_estimate`` does, or the messages it leaves room for would not fit.
    left = int(budget * 3.5 / ESTIMATE_MARGIN) - prepared.size - len(searching.NOTE)
    return max(0, min(room, left))


def _language(session: Session, service: str) -> str:
    row = repo.linked_resource(session, service)
    return (row.language if row else None) or search_services.SERVICES[service].default_language


def suggest_searches(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    conversation_id: str,
    text: str,
    search_id: str | None = None,
    allowed: bool = False,
    send_once: list[str] | None = None,
    knowledge_ids: list[str] | None = None,
) -> SuggestOut:
    """Ask the conversation's own model what to search for (F3, F5, B2). A plain side request,
    20 seconds at most, through the router and the gateway like any answer; a linked model gets
    it masked, after Allow once (asked once for the question). Nothing usable at the first round:
    the message as typed. At a later round: none, or no room left, means done (R6)."""
    conv = _conversation(session, conversation_id)
    question = _clean(text)
    service = _search_ready(session, conv)
    info = _ready_model(settings, answers, conv)
    assert answers is not None  # checked by _ready_model
    found = searching.ROUNDS.get(search_id, conv.id) if search_id else None
    if search_id and found is None:
        raise AppError("search_not_found", 404)
    if found is None:
        _allow_once(session, conv, allowed)
        found = searching.ROUNDS.start(conv.id, question)
    language = _language(session, service)
    out = SuggestOut(
        search_id=found.id,
        service=service,
        language=language,
        words=[],
        searches_so_far=len(found.searched),
    )
    room = _search_room(conv, info, found.rounds + 1)
    used = sum(len(p.text) for f in found.found for p in f.pages)
    if found.rounds and used >= room:  # the model has no room for more (R6)
        return out.model_copy(update={"done": True})
    name = search_services.language_name(service, language) or language
    if found.rounds:
        user = (
            f"Question: {question}\n\nSearches so far: {json.dumps(found.searched)}\n\n"
            f"What they found:\n{searching.findings(found.found, room)}"
        )
        prompt = searching.MORE_PROMPT.format(language=name)
    else:
        user, prompt = question, searching.WORDS_PROMPT.format(language=name)
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": user}]
    words: list[str] = []
    flagged: list[str] = []
    masking = _policy(session, conv, answers, send_once=send_once)
    masking.searched = tuple(f.words for f in found.found)
    try:
        try:
            sent, masked = _outgoing(answers, conv.current_provider, messages, masking)
        except AppError as exc:
            if exc.code != "search_names_hidden":
                raise
            return out.model_copy(update={"done": True})  # the window asks the person
        if masked is not None:
            send = {v.strip().casefold() for v in masking.rules.send}
            found.hidden = {
                v: kind for kind, v in _hidden(masked) if v.strip().casefold() not in send
            } | {
                v: k.rsplit("_", 1)[0]
                for k, v in masking.table.items()
                if v.strip().casefold() not in send
            }
        reply = _capped(
            _within(
                answers.answer(conv.current_provider, info.model_id, sent),
                searching.WORDS_SECONDS,
            )
        )
        words = searching.parse_words(masked.restore(reply) if masked else reply, found.searched)
        if masked is not None:  # a detail hidden from the model, now in the words: say so (B7)
            hidden = [v for v in masked.table.values() if v]
            flagged = [w for w in words if any(v.casefold() in w.casefold() for v in hidden)]
        taken = _taken_from_conversation(session, conv, question, words, knowledge_ids)
        flagged = [w for w in words if w in flagged or w in taken]
        _record_side(session, conv, info, sent, reply, masked, "search_words")
    except AppError:
        raise
    except Exception:
        log_event(log, "search_words_unavailable")
    if not found.rounds and not words:
        typed = [searching.as_typed(question)]
        flagged = _taken_from_conversation(session, conv, question, typed, knowledge_ids)
        return out.model_copy(update={"words": typed, "flagged": flagged, "as_typed": True})
    return out.model_copy(update={"words": words, "flagged": flagged, "done": not words})


def _details(text: str) -> list[tuple[str, str]]:
    """The private details in one search, as (category, value): the masking finders, with the
    names model when it can be loaded."""
    try:
        spans = privacy_detect.find(text, entities=_masking_rules.ENTITIES)
    except Exception:  # no names model: the patterns still find emails, numbers and the like
        log_event(log, "search_names_unavailable")
        spans = privacy_detect.find(text)
    return [(s.category, text[s.start : s.end]) for s in spans]


def _taken_from_conversation(
    session: Session,
    conv: Conversation,
    question: str,
    words: list[str],
    knowledge_ids: list[str] | None,
) -> list[str]:
    """The suggested searches holding an email, number, name or other private detail that is
    also in the question, an earlier message or a chosen document (decision 4 of the flows
    document). Shown marked, for every model, so a hostile page cannot get the AI to search for
    private text unnoticed."""
    details = [d for w in words for d in _details(w)]
    if not details:
        return []
    texts = [question, *(m.content for m in repo.messages(session, conv.id))]
    if knowledge_ids:
        texts += [d.text for d in repo.knowledge_docs(session, list(dict.fromkeys(knowledge_ids)))]
    return searching.taken(words, details, texts)


def _record_side(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    messages: list[dict[str, str]],
    reply: str,
    masked: privacy.Masked | None,
    purpose: str,
) -> None:
    """A side request to the conversation's model, as a content-free inference event."""
    _, input_commitment = _commitment(
        INPUT_TAG, jcs({"model": info.model_id, "messages": messages})
    )
    _, output_commitment = _commitment(OUTPUT_TAG, reply.encode("utf-8"))
    repo.record_event(
        session,
        "inference_completed",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "conversation_id": conv.id,
            "provider": conv.current_provider,
            "model_id": evidence_model_id(info.model_id),
            "input_commitment": input_commitment,
            "output_commitment": output_commitment,
            "tokens_in": sum(estimate_tokens(m["content"]) for m in messages),
            "tokens_out": estimate_tokens(reply),
            "status": "ok",
            "regenerate": False,
            "purpose": purpose,
            **_masked_field(masked),
        },
    )


def _within_limit(session: Session, service: str, more: int) -> None:
    """Counted before anything is sent (R7, T7): if this round would pass the monthly limit,
    none of it goes."""
    row = repo.linked_resource(session, service)
    if row is None or row.monthly_limit is None:
        return
    done = repo.searches_since(session, service, linked.month_start(_now()))
    if search_services.cost(service, done + more) > row.monthly_limit + 1e-9:
        raise AppError("search_limit_reached", 409)


def run_searches(
    session: Session,
    conversation_id: str,
    search_id: str,
    words: list[str],
    client: dict[str, Any] | None = None,
) -> RunOut:
    """Send exactly the checked words to the linked service (R2, R3, T3), each search on its
    own, 10 seconds at most. Each search that ran counts once towards the month and is one
    Activity entry, never the words (R8, B8). Searches that failed are said; the AI carries on
    with those that worked."""
    conv = _conversation(session, conversation_id)
    service = _search_ready(session, conv)
    found = searching.ROUNDS.get(search_id, conv.id)
    if found is None:
        raise AppError("search_not_found", 404)
    clean = [" ".join(w.split())[: searching.WORDS_CHARS] for w in words]
    clean = [w for w in clean if w]
    if not clean:
        raise AppError("empty_search", 422)
    _within_limit(session, service, len(clean))
    key = linked.stored_key(service)
    if not key:
        raise AppError("search_not_linked", 409)
    language = _language(session, service)

    def one(w: str) -> list[websearch.Page] | str:
        try:
            return websearch.search(service, key, w, language, **(client or {}))
        except websearch.SearchError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=searching.MAX_WORDS) as pool:
        answers = list(pool.map(one, clean))
    found.rounds += 1
    results = []
    for w, got in zip(clean, answers, strict=True):
        found.searched.append(w)
        status = got if isinstance(got, str) else "ok"
        if not isinstance(got, str):
            row = WebSearch(
                id=_new_id(), service=service, conversation_id=conv.id, words=w, pages="[]"
            )
            repo.add(session, row)
            found.found.append(searching.Found(w, got, row.id))
        repo.record_event(
            session,
            "web_search",
            project_id=conv.project_id,
            conversation_id=conv.id,
            body={
                "conversation_id": conv.id,
                "provider": service,
                "status": status,
                "results": 0 if isinstance(got, str) else len(got),
            },
        )
        results.append(
            SearchResultOut(words=w, status=status, pages=0 if isinstance(got, str) else len(got))
        )
    log_event(
        log, "web_searched", searches=len(clean), failed=sum(r.status != "ok" for r in results)
    )
    failed = next((r.status for r in results if r.status != "ok"), None)
    session.flush()
    return RunOut(
        search_id=found.id,
        results=results,
        searches_so_far=len(found.searched),
        failed=failed if all(r.status != "ok" for r in results) else None,
        held=searching.holding(
            [r.words for r in results if r.status == "ok"],
            ((k, v) for v, k in found.hidden.items()),
        ),
    )


def _regenerate_target(session: Session, conv: Conversation) -> tuple[Message, list[Message]]:
    history = list(repo.messages(session, conv.id))
    if len(history) < 2 or history[-1].role != "assistant" or history[-2].role != "user":
        raise AppError("nothing_to_regenerate", 409)
    return history[-1], history[:-1]


def _files_again(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    asked: Message | None,
    question: str,
    results: str | None = None,
    pick: linked_documents.Pick | None = None,
) -> files.Step | None:
    """Ask again uses the same files as the first time (F9). A file removed since is left out,
    and its line says so (C19)."""
    if asked is None:
        return None
    before = repo.message_files(session, [asked.id]).get(asked.id, [])
    if not before:
        return None
    ids = [r.file_id for r in before if r.file_id is not None]
    fstep = _files_step(session, conv, info, question, ids, results, pick) if ids else None
    rows = {r.file_id: r for r in (fstep.rows if fstep is not None else [])}
    again = [
        rows.get(r.file_id)
        if r.file_id is not None and r.file_id in rows
        else MessageFile(file_id=None, name=r.name, kind=r.kind, read=files.REMOVED)
        for r in before
    ]
    for row in again:
        if row is not None:
            row.message_id = asked.id
    kept = [r for r in again if r is not None]
    repo.set_message_files(session, asked.id, kept)
    result = fstep or files.Step(None)
    result.rows = kept
    _files_used(session, conv, result)
    return result


def _again_context(
    session: Session,
    answers: AnswerSource,
    info: ModelInfo,
    conv: Conversation,
    earlier: list[Message],
    knowledge_ids: list[str] | None,
    last: Message,
    mode: str | None = None,
    collection: str | None = None,
    results: str | None = None,
    pick: linked_documents.Pick | None = None,
    own: documents.Plan | None = None,
) -> Composed:
    """The request for asking the last question again, made as for a new question
    (``_compose``), with the documents chosen in the composer (``knowledge_ids``) or the library
    in Auto, the same files (F9) and the web pages the answer was given (``results``). The
    answer's sources are made again (``last``)."""
    count = token_counter(answers, conv.current_provider, info.model_id)
    asked = next((m for m in reversed(earlier) if m.role == "user"), None)
    question = asked.content if asked is not None else ""
    history = earlier[:-1] if earlier and earlier[-1].role == "user" else earlier
    fstep = _files_again(session, conv, info, asked, question, results, pick)
    made = _compose(
        session,
        answers,
        conv,
        info,
        question,
        history,
        count,
        knowledge_ids=knowledge_ids,
        mode=mode,
        collection=collection,
        results=results,
        fstep=fstep,
        pick=pick,
        own=own,
    )
    old_mark = documents.mark_of_old_text(session, last)
    repo.clear_sources(session, last.id)
    last.knowledge = None
    if made.plan is not None:
        documents.save(session, last, conv.project_id, conv.id, made.plan)
    _mark_files(last, fstep)
    if made.plan is None or made.plan.written is None:
        documents.mark_repeats(session, last, earlier, conv.current_provider)
    documents.keep_old_mark(last, old_mark)
    return made


def _results_again(
    session: Session,
    conv: Conversation,
    info: ModelInfo,
    last: Message,
    search_id: str | None = None,
    prepared: linked_documents.Prepared | None = None,
) -> str | None:
    """The web pages for the answer being asked again. ``search_id``: a new search the window ran
    for the question, because the earlier pages were gone; the new answer reads and keeps those.
    Otherwise the pages the earlier answer was given, so the new one reads the same results and
    keeps the same sources and words (nothing is searched again). The page text is kept in memory
    only (``searching.GIVEN``): once it is gone (the app closed, or a day passed) and nothing was
    searched again, the new answer is written without pages and is no longer marked."""
    rows = repo.message_searches(session, [last.id])
    if search_id is not None:
        new = searching.ROUNDS.get(search_id, conv.id)
        if new is None:
            raise AppError("search_not_found", 404)
        for row in rows:
            row.message_id = None  # still counted in the month's searches
        results, given = searching.note(new.found, _search_room(conv, info, new.rounds, prepared))
        kept = []
        for row in repo.web_searches(session, [f.row_id for f in new.found]):
            row.message_id = last.id
            row.pages = json.dumps([{"title": p.title, "url": p.url} for p in given[row.id]])
            kept.append(searching.Found(row.words, given[row.id], row.id))
        searching.GIVEN.keep(last.id, kept)
        session.flush()
        return results
    if not rows:
        return None
    found = searching.GIVEN.get(last.id)
    if not found:
        for row in rows:
            row.message_id = None  # still counted in the month's searches
        session.flush()
        return None
    return searching.note(found, _search_room(conv, info, len(found), prepared))[0]


def _searched(session: Session, last: Message, results: str | None) -> tuple[str, ...]:
    """The words of the searches whose pages go with an answer asked again (``_results_again``
    has put the new ones, if any, on it)."""
    return tuple(r.words for r in repo.message_searches(session, [last.id])) if results else ()


def _had_files(session: Session, question: Message) -> bool:
    return bool(repo.message_files(session, [question.id]).get(question.id))


def _keep_previous_version(last: Message) -> None:
    versions = json.loads(last.previous_versions or "[]")
    last.previous_versions = json.dumps([*versions, last.content])
    last.created_at = _now()


def regenerate(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    allowed: bool = False,
    knowledge_ids: list[str] | None = None,
    send_once: list[str] | None = None,
    mode: str | None = None,
    collection: str | None = None,
    search_id: str | None = None,
    prepared_id: str | None = None,
) -> Exchange:
    """Answer the last question again; the old answer is kept in ``previous_versions`` (A-03).
    ``knowledge_ids``: the documents to ask it with again (those chosen in the composer).
    ``search_id``: a new web search for the question, when the earlier pages were gone."""
    conv = _conversation(session, conversation_id)
    last, earlier = _regenerate_target(session, conv)
    info = _ready_model(settings, answers, conv)
    question = earlier[-1]
    asked_with = bool(knowledge_ids or search_id or prepared_id) or _had_files(session, question)
    own = _own_answer(
        session, conv, info, question.content, earlier[:-1], mode, collection, asked_with
    )
    if own is None:
        _allow_once(session, conv, allowed)
    assert answers is not None
    if generations.busy():
        raise AppError("busy", 409)
    prepared = _prepared(conv, prepared_id, question.content, send_once)
    # An answer AIOS writes itself sends nothing, so no summary is made for it either (F8).
    generation = (
        None
        if own is not None
        else _summary_first(session, answers, generations, info, conv, last.id)
    )
    try:
        if _stopped_early(generation):  # the earlier answer stays as it was
            kept = message_out(session, [last])[0]
            assert generation is not None
            generations.end(generation, kept)
            return Exchange(user=None, assistant=kept)
        where = "local" if own is not None else conv.current_provider
        generation = generation or _begin(generations, conv, last.id, where)  # as in ``send``
        results = _results_again(session, conv, info, last, search_id, prepared)
        pick = prepared.pick if prepared is not None else None
        made = _again_context(
            session,
            answers,
            info,
            conv,
            earlier,
            knowledge_ids,
            last,
            mode,
            collection,
            results,
            pick,
            own,
        )
        made.searched = _searched(session, last, results)
        producer, made_by = _producer(answers, info, made.plan)
        _keep_previous_version(last)
        assistant_out = _generate(
            session,
            answers,
            generations,
            made_by,
            conv,
            last,
            made.context,
            True,
            (question.id, question.content),
            send_once,
            producer,
            made,
            prepared,
            generation,
        )
        if search_id is not None:
            searching.ROUNDS.end(search_id)
        return Exchange(user=None, assistant=assistant_out)
    finally:
        if generation is not None:
            generations.end(generation)


# ------------------------------------------------------------------ streaming
def _sse(event: str, data: object) -> str:
    """One Server-Sent Events frame. Electron main reads these and forwards them over IPC."""
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _stream(
    db: Database,
    answers: AnswerSource,
    generations: Generations,
    generation: Generation,
    info: ModelInfo,
    conversation_id: str,
    assistant_id: str,
    provider: str,
    sent: list[dict[str, str]],
    masked: privacy.Masked | None,
    regenerate: bool,
    started: dict[str, object],
    producer: AnswerSource | None = None,
) -> Iterator[str]:
    """Generate in a worker thread; the response streams what it produces. ``sent`` is what
    goes out (``_outgoing``, masked for a linked model before the stream starts). ``producer``:
    what writes this answer when it is not ``answers`` (a list written by code).

    The answer is stored even if the client goes away mid-way, so nothing is lost.
    """
    events: queue.Queue[tuple[str, object] | None] = queue.Queue()
    first_chunk = threading.Event()

    def on_chunk(chunk: str) -> None:
        if not first_chunk.is_set():
            first_chunk.set()
            events.put(("phase", {"phase": "streaming"}))
        events.put(("delta", {"text": chunk}))

    def save(text: str) -> None:
        with db.session() as session:
            row = session.get(Message, assistant_id)
            if row is not None:
                row.content = text
                session.commit()

    keep = _saver(save, generation)

    def on_chunk_and_save(chunk: str) -> None:
        on_chunk(chunk)
        keep(chunk)

    def work() -> None:
        result: MessageOut | None = None
        try:
            content, status, usage = _produce(
                producer or answers, info, provider, sent, generation, on_chunk_and_save, masked
            )
            with db.session() as session:
                conv = repo.get_conversation(session, conversation_id)
                assistant = session.get(Message, assistant_id)
                if conv is None or assistant is None:
                    events.put(("error", {"error": "conversation_not_found"}))
                    return
                _finish(
                    session, info, conv, assistant, sent, content, status, regenerate, usage, masked
                )
                result = message_out(session, [assistant])[0]
                session.commit()
            _refresh_later(db.session, answers, generations, conversation_id, info, generation)
            answered = Answered(provider, info.model_id, sent, content)
            _title_later(db.session, answers, generations, conversation_id, answered, generation)
            data = {"assistant": result.model_dump(mode="json")}
            if status in ("partial", "error"):
                events.put(("error", {"error": "answer_interrupted", **data}))
            else:
                events.put(("done", data))
        except ProviderRefused as refused:
            # Nothing came back: the exchange is taken back and the reason named, as in send.
            with db.session() as session:
                conv = repo.get_conversation(session, conversation_id)
                assistant = session.get(Message, assistant_id)
                if conv is not None and assistant is not None:
                    _take_back(session, conv, assistant, regenerate)
            log_event(log, "answer_refused", error_code=refused.code)
            events.put(("error", {"error": refused.code}))
        except Exception:
            events.put(("error", {"error": "internal_error"}))
        finally:
            generations.end(generation, result)
            events.put(None)

    threading.Thread(target=work, name="aios-generation", daemon=True).start()

    def frames() -> Iterator[str]:
        yield _sse("started", started)
        yield _sse("phase", {"phase": "preparing"})
        while (item := events.get()) is not None:
            yield _sse(*item)

    return frames()


def _stopped_stream(started: dict[str, object], result: MessageOut) -> Iterator[str]:
    """Stop was pressed while the summary was made, before the answer was asked for."""
    yield _sse("started", started)
    yield _sse("done", {"assistant": result.model_dump(mode="json")})


def stream_send(
    db: Database,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    text: str,
    knowledge_ids: list[str] | None = None,
    allowed: bool = False,
    send_once: list[str] | None = None,
    mode: str | None = None,
    collection: str | None = None,
    attachment_ids: list[str] | None = None,
    prepared_id: str | None = None,
) -> Iterator[str]:
    """Checks run before the stream starts, so they still answer with an HTTP error. The
    ``started`` event carries what the document step found, so the sources are on screen before
    the answer starts (whole-library spec F3, F4)."""
    with db.session() as session:
        conv = _conversation(session, conversation_id)
        clean = _clean(text)
        info = _ready_model(settings, answers, conv)
        history = list(repo.messages(session, conv.id))
        asked_with = bool(knowledge_ids or attachment_ids or prepared_id)
        own = _own_answer(session, conv, info, clean, history, mode, collection, asked_with)
        if own is None:
            _allow_once(session, conv, allowed)
        assert answers is not None
        count = token_counter(answers, conv.current_provider, info.model_id)
        _check_size(session, conv, info, clean, count)
        if generations.busy():
            raise AppError("busy", 409)
        prepared = _prepared(conv, prepared_id, clean, send_once)
        answer_id = _new_id()
        # An answer AIOS writes itself sends nothing, so no summary is made for it either (F8).
        generation = (
            None
            if own is not None
            else _summary_first(session, answers, generations, info, conv, answer_id)
        )
        try:
            if _stopped_early(generation):
                assert generation is not None
                asked, stopped = _stopped_exchange(session, conv, info, clean, answer_id)
                user_out, stopped_out = message_out(session, [asked, stopped])
                generations.end(generation, stopped_out)
                return _stopped_stream(
                    {"user": user_out.model_dump(mode="json"), "assistant_id": answer_id},
                    stopped_out,
                )
            where = "local" if own is not None else conv.current_provider
            generation = generation or _begin(generations, conv, answer_id, where)  # as in ``send``
            user, assistant, made = _new_exchange(
                session,
                answers,
                conv,
                info,
                clean,
                knowledge_ids,
                count,
                mode,
                collection,
                attachment_ids=attachment_ids,
                pick=prepared.pick if prepared is not None else None,
                own=own,
                assistant_id=answer_id,
            )
            producer, info = _producer(answers, info, made.plan)
            # Masked before anything is stored: if masking fails, nothing is kept or sent.
            masking = _policy(
                session,
                conv,
                answers,
                first=clean,
                send_once=send_once,
                made=made,
                prepared=prepared,
            )
            provider = _where(conv, info)
            sent, masked = _outgoing(answers, provider, made.context, masking)
            _record_sent(session, conv, user.id, masked, masking)
            assistant.status = "partial"  # what is left if the process stops mid-answer
            session.commit()
            user_out = message_out(session, [user])[0]
            knowledge_started = _knowledge_started(session, assistant)
        except BaseException:
            if generation is not None:
                generations.end(generation)
            raise
    started: dict[str, object] = {
        "user": user_out.model_dump(mode="json"),
        "assistant_id": assistant.id,
        **knowledge_started,
    }
    return _stream(
        db,
        answers,
        generations,
        generation,
        info,
        conversation_id,
        assistant.id,
        provider,
        sent,
        masked,
        False,
        started,
        producer,
    )


def stream_regenerate(
    db: Database,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    allowed: bool = False,
    knowledge_ids: list[str] | None = None,
    send_once: list[str] | None = None,
    mode: str | None = None,
    collection: str | None = None,
    search_id: str | None = None,
    prepared_id: str | None = None,
) -> Iterator[str]:
    with db.session() as session:
        conv = _conversation(session, conversation_id)
        last, earlier = _regenerate_target(session, conv)
        info = _ready_model(settings, answers, conv)
        question = earlier[-1]
        asked_with = bool(knowledge_ids or search_id or prepared_id) or _had_files(
            session, question
        )
        own = _own_answer(
            session, conv, info, question.content, earlier[:-1], mode, collection, asked_with
        )
        if own is None:
            _allow_once(session, conv, allowed)
        assert answers is not None
        if generations.busy():
            raise AppError("busy", 409)
        prepared = _prepared(conv, prepared_id, question.content, send_once)
        # An answer AIOS writes itself sends nothing, so no summary is made for it either (F8).
        generation = (
            None
            if own is not None
            else _summary_first(session, answers, generations, info, conv, last.id)
        )
        try:
            if _stopped_early(generation):  # the earlier answer stays as it was
                assert generation is not None
                kept = message_out(session, [last])[0]
                generations.end(generation, kept)
                return _stopped_stream({"user": None, "assistant_id": last.id}, kept)
            where = "local" if own is not None else conv.current_provider
            generation = generation or _begin(generations, conv, last.id, where)  # as in ``send``
            results = _results_again(session, conv, info, last, search_id, prepared)
            pick = prepared.pick if prepared is not None else None
            made = _again_context(
                session,
                answers,
                info,
                conv,
                earlier,
                knowledge_ids,
                last,
                mode,
                collection,
                results,
                pick,
                own,
            )
            made.searched = _searched(session, last, results)
            producer, info = _producer(answers, info, made.plan)
            masking = _policy(
                session,
                conv,
                answers,
                first=question.content,
                send_once=send_once,
                made=made,
                prepared=prepared,
            )
            provider = _where(conv, info)
            sent, masked = _outgoing(answers, provider, made.context, masking)
            _record_sent(session, conv, question.id, masked, masking)
            if search_id is not None:
                searching.ROUNDS.end(search_id)
            _keep_previous_version(last)
            last.content, last.status = "", "partial"
            session.commit()
            knowledge_started = _knowledge_started(session, last)
        except BaseException:
            if generation is not None:
                generations.end(generation)
            raise
        assistant_id = last.id
    return _stream(
        db,
        answers,
        generations,
        generation,
        info,
        conversation_id,
        assistant_id,
        provider,
        sent,
        masked,
        True,
        {"user": None, "assistant_id": assistant_id, **knowledge_started},
        producer,
    )


# ------------------------------------------------------------------ stop and state
def stop(generations: Generations, conversation_id: str) -> MessageOut:
    """Ask the running answer to end; the words so far are kept with status ``stopped``."""
    generation = generations.for_conversation(conversation_id)
    if generation is None:
        raise AppError("not_generating", 409)
    generation.cancel.set()
    if not generation.finished.wait(STOP_WAIT_SECONDS) or generation.result is None:
        raise AppError("stop_timeout", 504)
    result: MessageOut = generation.result
    return result


def generation_state(
    session: Session, generations: Generations, conversation_id: str
) -> GenerationOut:
    _conversation(session, conversation_id)
    current = generations.for_conversation(conversation_id)
    if current is None:
        return GenerationOut(generating=False, message_id=None, phase=None, provider=None)
    found: dict[str, object] = {}
    message = session.get(Message, current.message_id)
    if message is not None:
        found = _knowledge_started(session, message)
    return GenerationOut(
        generating=True,
        message_id=current.message_id,
        phase=current.phase,
        provider=current.provider,
        text=current.text,
        **found,
    )


# ------------------------------------------------------------------ continue locally (M-09)
def _local_model(
    session: Session, answers: AnswerSource | None, conv: Conversation
) -> tuple[str | None, ModelInfo]:
    model_id = conv.model_id if conv.current_provider == "local" else repo.default_model_id(session)
    info = answers.model("local", model_id) if answers is not None else None
    if info is None:
        raise AppError("model_missing" if model_id else "no_model", 409)
    return model_id, info


def continue_locally(
    session: Session,
    settings: Settings,
    answers: AnswerSource | None,
    generations: Generations,
    conversation_id: str,
    partial_message_id: str | None,
    text: str | None,
) -> ContinueOut:
    """Move to Local (never asks) and carry on there: an interrupted answer, or a pending send."""
    if (partial_message_id is None) == (text is None):
        raise AppError("invalid_request", 422)
    conv = _conversation(session, conversation_id)
    _, info = _local_model(session, answers, conv)
    assert answers is not None
    if generations.busy():
        raise AppError("busy", 409)

    partial: Message | None = None
    if partial_message_id is not None:
        partial = session.get(Message, partial_message_id)
        if partial is None or partial.conversation_id != conv.id or partial.role != "assistant":
            raise not_found("message")
        if partial.status not in ("partial", "stopped", "error"):
            raise AppError("not_partial", 409)

    if conv.current_provider != "local":
        change_provider(session, settings, conv.id, "local", True)
        conv.model_id = info.model_id

    if text is not None:
        exchange = send(session, settings, answers, generations, conv.id, text)
        return ContinueOut(
            conversation=conversation_out(session, [conv])[0],
            user=exchange.user,
            assistant=exchange.assistant,
        )

    assert partial is not None
    history = [m for m in repo.messages(session, conv.id) if m.position <= partial.position]
    assistant = Message(
        id=_new_id(),
        position=repo.next_position(session, conv.id),
        role="assistant",
        content="",
        status="error",
        continued_from=partial.id,
        **_message_common(conv, info),
    )
    repo.add(session, assistant)
    documents.mark_repeats(session, assistant, history, "local")
    repo.record_event(
        session,
        "continuation",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={
            "reason": "local_continuation",
            "conversation_id": conv.id,
            "message_id": assistant.id,
            "continued_from": partial.id,
        },
    )
    assistant_out = _generate(
        session,
        answers,
        generations,
        info,
        conv,
        assistant,
        _fit_history(session, answers, info, conv, history),
        False,
    )
    return ContinueOut(
        conversation=conversation_out(session, [conv])[0], user=None, assistant=assistant_out
    )


# ------------------------------------------------------------------ providers
def providers_status(
    session: Session, settings: Settings, answers: AnswerSource | None
) -> ProvidersStatus:
    local = (
        answers is not None and answers.model("local", repo.default_model_id(session)) is not None
    )
    company = None
    if settings.company_ai:
        company = CompanyStatus(
            reachable=answers is not None and answers.model("company", None) is not None,
            base_url=settings.company_base_url,
            model_name=settings.company_model_name,
            checked_at=_now(),
        )
    return ProvidersStatus(local_ready=local, company_enabled=settings.company_ai, company=company)


# ------------------------------------------------------------------ prompt masking
def masking_preview(
    session: Session, answers: AnswerSource | None, conversation_id: str, body: MaskPreviewIn
) -> MaskPreviewOut:
    conv = _conversation(session, conversation_id)
    if body.scope == "move" and body.resource_id and not linked.is_linked(body.resource_id):
        raise AppError("resource_not_linked", 409)
    pick = None
    to_linked = conv.current_provider == "resource" and body.scope != "move"
    info = answers.model("resource", conv.model_id) if answers is not None and to_linked else None
    if answers is not None and info is not None:
        history = list(repo.messages(session, conv.id))
        question, file_ids = (body.text or "").strip(), body.attachment_ids or []
        asked = None
        if body.scope == "regenerate":
            _, earlier = _regenerate_target(session, conv)
            asked, history, question = earlier[-1], earlier[:-1], earlier[-1].content
            before = repo.message_files(session, [asked.id]).get(asked.id, [])
            file_ids = [r.file_id for r in before if r.file_id]
        mode, collection = body.knowledge_mode, body.collection
        asked_with = bool(body.knowledge_ids or file_ids or body.search_id)
        if question and _own_answer(
            session, conv, info, question, history, mode, collection, asked_with
        ):
            return masking_service.NOTHING.model_copy(update={"here": True})
    if answers is not None and info is not None and _masking_rules.ENABLED:
        if asked is not None:
            pick = linked_documents.again(session, conv, asked.id)
        if pick is None and question and (body.knowledge_ids or not file_ids):  # C8
            pick = linked_documents.pick(
                session,
                conv,
                info,
                question,
                body.knowledge_ids,
                mode,
                collection,
                history,
                context_budget(info.context_length),
            )
        if question:
            pick = linked_documents.with_files(session, conv, pick, file_ids)
        if pick is not None and (pick.passages or pick.files):
            return _prepare(session, answers, conv, info, question, history, pick, body.send_once)
    out = masking_service.preview(session, conv, body)
    if pick is not None:
        out.left_out, out.blocked = pick.left_out, masking_service.blocked_out(pick)
    return out


def _prepare(
    session: Session,
    answers: AnswerSource,
    conv: Conversation,
    info: ModelInfo,
    question: str,
    history: list[Message],
    pick: linked_documents.Pick,
    send_once: list[str],
) -> MaskPreviewOut:
    """Make the whole request, masked, and keep it for the send (B12). The window gets the
    question and the parts of documents, exactly as they will go."""
    count = token_counter(answers, conv.current_provider, info.model_id)
    try:
        fstep = _files_step(session, conv, info, question, pick.files, pick=pick)
        made = _compose(
            session, answers, conv, info, question, history, count, fstep=fstep, pick=pick
        )
    except AppError:
        raise
    except Exception as exc:  # a file could not be checked for private details: it stays here
        log_event(log, "masking_failed")
        raise AppError("masking_failed", 422) from exc
    session.commit()  # the private details found in a file: only once
    masking = _policy(session, conv, answers, first=question, send_once=send_once, made=made)
    masking.remember = None  # nothing was sent: no placeholder is kept with the conversation
    health: list[str] = []
    if (check := masking.health) is not None:

        def kept(sent: list[dict[str, str]]) -> tuple[str, ...]:
            health.extend(check(sent))
            return tuple(health)

        masking.health = kept
    _, masked = _outgoing(answers, conv.current_provider, made.context, masking)
    assert masked is not None  # the provider is a linked model
    parts = [p for p in masked.parts if p.part.finds is not None]
    out = masking_service.preview_out(
        session,
        conv,
        masking.rules,
        [("user", masked.parts[-1])],
        list(zip(masking.pages, parts, strict=True)),
    )
    # Web results come later and leave room for these: the skills, and as much of the conversation
    # as a summary keeps word for word (``_summary_due``).
    skills = len(_skills_note(session) or "")
    earlier = sum(len(m["content"]) for m in masked.messages[:-1])
    newest = context_budget(info.context_length) // 4 * searching.CHARS_PER_TOKEN
    out.left_out, out.blocked = pick.left_out, masking_service.blocked_out(pick)
    out.part_tokens = sum(estimate_tokens(p.text) for p in parts)
    out.prepared_id = linked_documents.PREPARED.keep(
        linked_documents.Prepared(
            conversation_id=conv.id,
            model_id=conv.model_id,
            question=question,
            pick=pick,
            shown=masking_service.shown(masked, masking.pages),
            size=len(masked.messages[-1]["content"]) + skills + min(earlier - skills, newest),
            new=masked.new,
            send_once=tuple(send_once),
            health=tuple(health),
        )
    )
    return out


def masking_choice(session: Session, conversation_id: str, value: str, choice: str | None) -> None:
    masking_service.set_choice(session, _conversation(session, conversation_id), value, choice)


def masking_copy(session: Session, conversation_id: str, copy: str, hide: bool) -> None:
    masking_service.set_copy(session, _conversation(session, conversation_id), copy, hide)


def add_answer(session: Session, conversation_id: str, message_id: str, added: bool) -> MessageOut:
    """An answer written from documents stays behind when the conversation moves to another
    model, unless the person adds it (whole-library spec R3): asked for each answer, by the
    person, and recorded without content."""
    conv = _conversation(session, conversation_id)
    message = session.get(Message, message_id)
    if message is None or message.conversation_id != conv.id or message.role != "assistant":
        raise not_found("message")
    meta = _knowledge_of(message)
    if meta is None or not (meta.get("used") or meta.get("from_answers")):
        raise AppError("not_from_documents", 409)
    # Security levels R11, T7: refused when the model the conversation is on may not have it. No
    # level: it repeats an answer from files of the conversation only.
    level = documents.answer_level(session, message) or levels.GENERAL_RELEASE
    if added and not documents.may_go(session, message, level, conv.current_provider):
        raise AppError("level_not_allowed", 409)
    meta["added"] = added
    message.knowledge = json.dumps(meta, separators=(",", ":"))
    repo.record_event(
        session,
        "knowledge_answer_added" if added else "knowledge_answer_kept_back",
        actor="user",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={"message_id": message.id},
    )
    session.flush()
    return message_out(session, [message])[0]


# ------------------------------------------------------------------ checks across many files
CHECK_MAX_FILES = 500


def _check_out(session: Session, check: KnowledgeCheck, paused: bool) -> CheckOut:
    found = json.loads(check.findings)
    ids = json.loads(check.doc_ids)
    names = repo.doc_names(session, [f["doc_id"] for f in found])
    findings = [
        FindingOut(doc_id=f["doc_id"], name=names[f["doc_id"]][0], text=f["text"])
        for f in found
        if f["doc_id"] in names  # a document removed since is gone from the result too (R8)
    ]

    def dated(f: FindingOut) -> str:
        # Each file with its date, figures side by side and never added up (C7).
        _, doc_date, file_date = names[f.doc_id]
        kind, when = catalogue.date_used(doc_date, file_date)
        return f" ({when.strftime('%d %b %Y')}, {kind})" if when else ""

    lines = [f"- **{f.name}**{dated(f)}: {' '.join(f.text.split())}" for f in findings]
    if lines:
        lines.append("AIOS lists what each file says; it does not add figures up.")
    head = (
        f"Checked {check.done} of {len(ids)} files; found something in {len(findings)}."
        if lines
        # Found in QA: "Checked 0 of 0 files; nothing found yet." when no file matched.
        else "No other file matches this question, so there was nothing more to check."
        if not ids
        else f"Checked {check.done} of {len(ids)} files; nothing found yet."
    )
    return CheckOut(
        id=check.id,
        message_id=check.message_id,
        status=check.status,
        paused=paused and check.status == "running",
        done=check.done,
        total=len(ids),
        findings=findings,
        result="\n".join([head, *lines]),
    )


def start_check(
    session: Session, generations: Generations, conversation_id: str, message_id: str
) -> CheckOut:
    """The person agreed to check every matching file (F11). Only for an answer that offered it,
    in a conversation with the local model (R2)."""
    conv = _conversation(session, conversation_id)
    history = list(repo.messages(session, conv.id))
    at = next((i for i, m in enumerate(history) if m.id == message_id), None)
    if at is None or at == 0 or history[at].role != "assistant":
        raise not_found("message")
    meta = _knowledge_of(history[at]) or {}
    if not meta.get("offer_check"):
        raise AppError("no_check_offered", 409)
    if conv.current_provider != "local":
        raise AppError("local_model_only", 409)
    question = history[at - 1].content
    where = library_search.scope(session)
    match = library_search.match_query(question, library_search.ASKING_WORDS)
    found = library_search.keyword(session, match, where, 5_000) if match else []
    ids = [d.id for d in library_search.matching_docs(found)][:CHECK_MAX_FILES]
    check = KnowledgeCheck(
        id=_new_id(),
        conversation_id=conv.id,
        message_id=message_id,
        question=question,
        status="running" if ids else "done",
        doc_ids=json.dumps(ids),
        done=0,
        findings="[]",
    )
    repo.add(session, check)
    repo.record_event(
        session,
        "knowledge_check_started",
        actor="user",
        project_id=conv.project_id,
        conversation_id=conv.id,
        body={"documents": len(ids)},
    )
    return _check_out(session, check, generations.busy())


def list_checks(session: Session, generations: Generations, conversation_id: str) -> list[CheckOut]:
    conv = _conversation(session, conversation_id)
    busy = generations.busy()
    return [_check_out(session, c, busy) for c in repo.checks(session, conv.id)]


def stop_check(
    session: Session, generations: Generations, conversation_id: str, check_id: str
) -> CheckOut:
    """Stop a check at any time (F11); what it found is kept."""
    check = repo.get_check(session, check_id)
    if check is None or check.conversation_id != conversation_id:
        raise not_found("check")
    if check.status == "running":
        check.status = "stopped"
        found = json.loads(check.findings)
        repo.record_event(
            session,
            "knowledge_check_ended",
            actor="user",
            conversation_id=check.conversation_id,
            body={
                "status": "stopped",
                "documents": len(json.loads(check.doc_ids)),
                "read": check.done,
                "found_in": len({f["doc_id"] for f in found}),
            },
        )
        session.flush()
    return _check_out(session, check, generations.busy())
