"""Prompt masking for one conversation (AIOS: hiding private details before they reach a cloud
AI model).

Only what goes to a linked cloud AI model is masked; the AI model on this computer and the company
server get the conversation as it is. Everything here happens on this computer:

* ``rules``: what is hidden in this conversation: Settings, the workspace's two lists, what the
  organisation fixed, the person's choices in this conversation ("Always send in this
  conversation", "Hide this") and what they send this time only. Perplexity gets a lighter rule:
  new names, companies and places go as they are, because hidden names break its web search; one
  the conversation already hides keeps its placeholder.
* ``table`` and ``remember``: a value keeps its placeholder for the whole conversation
  ([PERSON_1] stays Sara Bianchi), so Review shows exactly what is sent.
* ``record``: what each message looked like when it left ("What Claude received"): its text
  with placeholders, never the values, which stay in ``masking_values`` of the conversation.
* ``preview``: what would be sent, for the line under the message box, "Allow once" and Review.

The values are content: kept only in the encrypted chats.db with the conversation, never logged,
sent or written to evidence or Activity (counts only).
"""

import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import replace

from sqlalchemy.orm import Session

from aios_backend import linked_config as linked
from aios_backend import privacy
from aios_backend.apps.chat import linked_documents
from aios_backend.apps.chat import repository as repo
from aios_backend.apps.chat.schemas import (
    MaskBlocked,
    MaskDetail,
    MaskDocument,
    MaskMessage,
    MaskPart,
    MaskPlaceholder,
    MaskPreviewIn,
    MaskPreviewOut,
    MaskRecordOut,
    MaskSegment,
    MaskUnsure,
)
from aios_backend.errors import AppError, not_found
from aios_backend.library import door
from aios_backend.privacy import rules as privacy_rules
from aios_backend.privacy.masker import Found, Masked, MaskedPart, Part
from aios_common.logging import get_logger, log_event
from db.models import Conversation, MaskingPart, MaskingRecord, MaskingValue, Message

log = get_logger("chat.masking")

# A move shows at most this many messages in Review (the newest).
PREVIEW_MESSAGES = 200

# ``MaskingValue.choice`` of a copy the person hid ("Hide this one"); its value is the copy's id.
HIDE_COPY = "hide_copy"


class Masking:
    """How one request to a cloud model is masked: the rules, the conversation's placeholders,
    the person's new message (numbered first) and what to keep afterwards."""

    def __init__(
        self,
        rules: privacy.Policy,
        health: Callable[[list[dict[str, str]]], tuple[str, ...]] | None = None,
        table: dict[str, str] | None = None,
        first: str | None = None,
        remember: Callable[[Masked], None] | None = None,
    ) -> None:
        self.rules = rules
        self.health = health
        self.table = table or {}
        self.first = first
        self.remember = remember
        # Documents in the question (Document masking specs): what the message is made of, the
        # private details of the documents, and the request the person was shown.
        self.parts: dict[str, list[Part]] = {}
        self.known: dict[str, str] = {}
        self.pages: list[door.Page] = []
        self.given: dict[str, str] = {}  # placeholders the preview gave
        self.shown: tuple[str, ...] | None = None  # must be what is sent, byte for byte (R11)
        # The words of the searches whose pages are in the request (``searching.holding``).
        self.searched: tuple[str, ...] = ()

    def with_documents(self, made: linked_documents.Documents | None) -> None:
        """The person's corrections on these documents apply to the whole request (F5, R9); a
        word on an always-hide list stays hidden."""
        if made is None:
            return
        hide = (*self.rules.hide, *made.hide)
        fixed = {h.strip().casefold() for h in hide}
        allow = [a for a in made.allow if a.strip().casefold() not in fixed]
        self.rules = replace(self.rules, hide=hide, allow=(*self.rules.allow, *allow))
        # A find switched off is not looked for in its other forms either ("Bianchi").
        never = {a.strip().casefold() for a in self.rules.allow}
        self.known = {
            value: category
            for value, category in made.known.items()
            if value.strip().casefold() not in never or self.rules.fixed(category, value)
        }
        self.pages = made.pages


def shown(masked: Masked, pages: list[door.Page]) -> tuple[str, ...]:
    """The parts of documents, each with its label, and the question, as they are sent: what
    Review shows."""
    parts = [p for p in masked.parts if p.part.finds is not None]
    return (
        *(f"{page.label}\n{p.text}" for page, p in zip(pages, parts, strict=True)),
        masked.parts[-1].text if masked.parts else "",
    )


def resource_of(
    conv: Conversation, resource_id: str | None = None, model_id: str | None = None
) -> str | None:
    if resource_id:
        return resource_id
    return linked.resource_for(model_id or conv.model_id)


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def rules(
    session: Session,
    conv: Conversation,
    *,
    resource_id: str | None = None,
    model_id: str | None = None,
    send_once: Iterable[str] = (),
) -> privacy.Policy:
    project = repo.get_project(session, conv.project_id)
    off, hide, allow, _mode = repo.masking_rules(session, project.workspace_id if project else None)
    values = repo.masking_values(session, conv.id)
    send = [v.value for v in values if v.choice == "send"]
    hidden = [v.value for v in values if v.choice == "hide"]
    copies = [v.value for v in values if v.choice == HIDE_COPY]
    light = (
        privacy_rules.LIGHT_RULE_OFF
        if resource_of(conv, resource_id, model_id) == "perplexity"
        else frozenset()
    )
    return privacy.policy(
        off, (*hide, *hidden), allow, (), (*send, *send_once), light_off=light, hide_here=copies
    )


def table(session: Session, conversation_id: str) -> dict[str, str]:
    return {
        v.placeholder: v.value
        for v in repo.masking_values(session, conversation_id)
        if v.placeholder
    }


def remember(session: Session, conversation_id: str, masked: Masked) -> None:
    """Keep the placeholders this request gave for the first time, with the conversation."""
    if not masked.new:
        return
    rows = repo.masking_values(session, conversation_id)
    for key, value in masked.new.items():
        category = key.rsplit("_", 1)[0]
        row = next((r for r in rows if r.placeholder is None and _same(r.value, value)), None)
        if row is not None:
            row.placeholder, row.category = key, category
            continue
        row = MaskingValue(
            id=str(uuid.uuid4()),
            conversation_id=conversation_id,
            value=value,
            category=category,
            placeholder=key,
        )
        repo.add_masking_value(session, row)
        rows.append(row)
    session.flush()


def for_request(
    session: Session,
    conv: Conversation,
    health: Callable[[list[dict[str, str]]], tuple[str, ...]] | None = None,
    *,
    first: str | None = None,
    send_once: Iterable[str] = (),
) -> Masking:
    return Masking(
        rules(session, conv, send_once=send_once),
        health,
        table(session, conv.id),
        first,
        lambda masked: remember(session, conv.id, masked),
    )


# ------------------------------------------------------------------ what each message looked like
def _distinct_keys(found: Iterable[Found]) -> list[str]:
    keys: list[str] = []
    for f in found:
        if f.key and f.key not in keys:
            keys.append(f.key)
    return keys


def record(
    session: Session, conv: Conversation, message_id: str, masked: Masked, masking: Masking
) -> int:
    """Keep what the person's message looked like when it went out: the text with placeholders,
    the parts of documents with it, and which placeholders they hold (B13). Nothing is kept when
    nothing was hidden or sent as it is and no document went with it. Returns how many details
    were hidden."""
    # What the person typed is the last part of the last message, whatever stands before it.
    typed = masked.parts[-1]
    parts = [p for p in masked.parts if p.part.finds is not None]
    found = [f for p in (typed, *parts) for f in p.found]
    keys = _distinct_keys(found)
    sent = len({(f.category, f.value.casefold()) for f in found if f.action == "sent"})
    repo.set_masking_parts(
        session,
        message_id,
        [
            MaskingPart(
                message_id=message_id,
                doc_id=None if page.file else page.doc_id,
                file_id=page.doc_id if page.file else None,
                passage_id=None if page.file else page.passage_id,
                n=n,
                label=page.label,
                text=part.text,
            )
            for n, (page, part) in enumerate(zip(masking.pages, parts, strict=True), start=1)
        ],
    )
    existing = repo.masking_record(session, message_id)
    if not keys and not sent and not parts:
        if existing is not None:
            session.delete(existing)
        return 0
    repo.put_masking_record(
        session,
        MaskingRecord(
            message_id=message_id,
            conversation_id=conv.id,
            sent_text=typed.text,
            placeholders=",".join(keys),
            sent_as_is=sent,
            model_id=conv.model_id,
        ),
    )
    log_event(log, "masking_recorded", hidden=len(keys), sent=sent, parts=len(parts))
    return len(keys)


def counts(session: Session, messages: list[Message]) -> dict[str, tuple[int, int, int]]:
    """Per message sent to a cloud model: (details hidden, details sent as they are, parts of
    documents that went with it)."""
    ids = [m.id for m in messages if m.role == "user"]
    parts = Counter(p.message_id for p in repo.masking_parts(session, ids))
    return {
        r.message_id: (
            len([k for k in r.placeholders.split(",") if k]),
            r.sent_as_is,
            parts[r.message_id],
        )
        for r in repo.masking_records(session, ids)
    }


_KEY = re.compile(r"\[([A-Z_]+_\d+)\]")


def _as_sent(text: str, keys: list[str]) -> list[MaskSegment]:
    """A stored text, with the placeholders AIOS put in it told apart from the rest."""
    segments: list[MaskSegment] = []
    last = 0
    for m in _KEY.finditer(text):
        if m.group(1) not in keys:
            continue
        if m.start() > last:
            segments.append(MaskSegment(text=text[last : m.start()]))
        key = m.group(1)
        segments.append(
            MaskSegment(text=m.group(0), key=key, category=key.rsplit("_", 1)[0], action="hidden")
        )
        last = m.end()
    if last < len(text):
        segments.append(MaskSegment(text=text[last:]))
    return segments


def record_out(session: Session, conversation_id: str, message_id: str) -> MaskRecordOut:
    row = repo.masking_record(session, message_id)
    if row is None or row.conversation_id != conversation_id:
        raise not_found("masking_record")
    keys = [k for k in row.placeholders.split(",") if k]
    values = table(session, conversation_id)
    parts = repo.masking_parts(session, [message_id])
    names = {
        i: n[0] for i, n in repo.doc_names(session, [p.doc_id for p in parts if p.doc_id]).items()
    }
    names |= {
        f.id: f.name
        for f in repo.chat_files(session, conversation_id, [p.file_id for p in parts if p.file_id])
    }
    # A document removed since took its parts with it, and the placeholders only they held (R15).
    left = {m.group(1) for t in (row.sent_text, *(p.text for p in parts)) for m in _KEY.finditer(t)}
    keys = [k for k in keys if k in left]
    rid = linked.resource_for(row.model_id) if row.model_id else None
    return MaskRecordOut(
        message_id=row.message_id,
        sent_at=row.created_at,
        model_id=row.model_id,
        model_name=linked.model_name(rid, row.model_id) if rid and row.model_id else row.model_id,
        text=_as_sent(row.sent_text, keys),
        parts=[
            MaskPart(
                label=p.label,
                doc_id=p.doc_id,
                name=names.get(p.doc_id or p.file_id or ""),
                segments=_as_sent(p.text, keys),
            )
            for p in parts
        ],
        placeholders=[MaskPlaceholder(key=k, value=values[k]) for k in keys if k in values],
        hidden=len(keys),
        sent_as_is=row.sent_as_is,
    )


# ------------------------------------------------------------------ the person's choices
def set_choice(session: Session, conv: Conversation, value: str, choice: str | None) -> None:
    """ "Always send in this conversation" (``send``), "Hide this" (``hide``) or neither. The
    choice is kept with the conversation, so the person is not asked the same thing twice."""
    clean = value.strip()
    if not clean:
        raise AppError("masking_value_empty", 400)
    rows = [r for r in repo.masking_values(session, conv.id) if _same(r.value, clean)]
    fixed = privacy.policy().fixed
    if choice == "send" and (
        fixed("TERM", clean) or fixed("URL", clean) or any(fixed(r.category, r.value) for r in rows)
    ):
        raise AppError("masking_value_locked", 400)
    if rows:
        for r in rows:
            r.choice = choice
    elif choice is not None:
        repo.add_masking_value(
            session,
            MaskingValue(
                id=str(uuid.uuid4()),
                conversation_id=conv.id,
                value=clean,
                category="TERM" if choice == "hide" else "",
                choice=choice,
            ),
        )
    session.flush()
    log_event(log, "masking_choice", choice=choice or "none")


def set_copy(session: Session, conv: Conversation, copy: str, hide: bool) -> None:
    """ "Hide this one": a copy of a name typed in lower case, hidden in this conversation's
    requests from now on; or sent as written again. Kept as the copy's id, never its text."""
    rows = [r for r in repo.masking_values(session, conv.id) if r.choice == HIDE_COPY]
    row = next((r for r in rows if r.value == copy), None)
    if hide and row is None:
        repo.add_masking_value(
            session,
            MaskingValue(
                id=str(uuid.uuid4()),
                conversation_id=conv.id,
                value=copy,
                category="",
                choice=HIDE_COPY,
            ),
        )
    elif not hide and row is not None:
        session.delete(row)
    session.flush()
    log_event(log, "masking_copy", hide=hide)


# ------------------------------------------------------------------ what would be sent
def _segments(text: str, found: list[Found]) -> list[MaskSegment]:
    out: list[MaskSegment] = []
    last = 0
    for f in sorted(found, key=lambda f: f.start):
        if f.start > last:
            out.append(MaskSegment(text=text[last : f.start]))
        shown = f"[{f.key}]" if f.key else f.value
        out.append(
            MaskSegment(
                text=shown, key=f.key, category=f.category, action=f.action, original=f.value
            )
        )
        last = f.end
    if last < len(text):
        out.append(MaskSegment(text=text[last:]))
    return out


NOTHING = MaskPreviewOut(
    applies=False, messages=[], details=[], hidden=0, sent=0, counts={}, password=False
)


def preview(session: Session, conv: Conversation, body: MaskPreviewIn) -> MaskPreviewOut:
    """What a send, an Ask again or a move would send to a cloud model, with every detail found.
    The real values are returned only to this computer's window, to show in Review."""
    to_cloud = body.scope == "move" or conv.current_provider == "resource"
    if not to_cloud or not privacy_rules.ENABLED:
        return NOTHING.model_copy()
    if body.scope == "send":
        messages = [{"role": "user", "content": body.text or ""}]
        first = body.text or ""
    elif body.scope == "regenerate":
        last = next(
            (m for m in reversed(list(repo.messages(session, conv.id))) if m.role == "user"), None
        )
        if last is None:
            return NOTHING.model_copy()
        messages = [{"role": "user", "content": last.content}]
        first = last.content
    else:
        history = [m for m in repo.messages(session, conv.id) if m.role in ("user", "assistant")]
        messages = [{"role": m.role, "content": m.content} for m in history[-PREVIEW_MESSAGES:]]
        first = None
    policy = rules(
        session,
        conv,
        resource_id=body.resource_id if body.scope == "move" else None,
        model_id=body.model_id if body.scope == "move" else None,
        send_once=body.send_once,
    )
    try:
        masked = privacy.mask(
            messages, policy, instruct=False, table=table(session, conv.id), first=first
        )
    except Exception as exc:
        log_event(log, "masking_failed")
        raise AppError("masking_failed", 422) from exc
    return preview_out(
        session, conv, policy, [(m["role"], p) for m, p in zip(messages, masked.parts, strict=True)]
    )


def preview_out(
    session: Session,
    conv: Conversation,
    policy: privacy.Policy,
    messages: list[tuple[str, MaskedPart]],
    parts: list[tuple[door.Page, MaskedPart]] | None = None,
) -> MaskPreviewOut:
    """What the window shows before a send: each message and each part of a document, with every
    detail found in them."""
    choices = {
        v.value.strip().casefold(): v.choice
        for v in repo.masking_values(session, conv.id)
        if v.choice
    }
    details: list[MaskDetail] = []
    seen: set[tuple[str, str]] = set()
    shown = [p for _, p in (*messages, *(parts or []))]
    unsure = [u for p in shown for u in p.unsure]
    copies = {(id(p), u.start, u.end) for p in shown for u in p.unsure}
    found = [f for p in shown for f in p.found]
    for f in (f for p in shown for f in p.found if (id(p), f.start, f.end) not in copies):
        if f.action == "age":
            continue
        mark = (f.category, f.value.strip().casefold())
        if mark in seen:
            continue
        seen.add(mark)
        choice = choices.get(mark[1])
        details.append(
            MaskDetail(
                value=f.value,
                category=f.category,
                key=f.key,
                action=f.action,
                locked=policy.fixed(f.category, f.value),
                always_send=choice == "send",
                hidden_by_you=choice == "hide",
            )
        )
    documents: dict[str, MaskDocument] = {}
    in_document: dict[str, set[str]] = {}
    for page, p in parts or []:
        documents.setdefault(
            page.doc_id, MaskDocument(doc_id=page.doc_id, name=page.name, hidden=0)
        )
        in_document.setdefault(page.doc_id, set()).update(f.key for f in p.found if f.key)
        documents[page.doc_id].hidden = len(in_document[page.doc_id])
    counts: dict[str, int] = {}
    for key in _distinct_keys(found):
        category = key.rsplit("_", 1)[0]
        counts[category] = counts.get(category, 0) + 1
    return MaskPreviewOut(
        applies=True,
        messages=[
            MaskMessage(role=r, segments=_segments(p.part.text, p.found)) for r, p in messages
        ],
        details=details,
        hidden=sum(counts.values()),
        sent=len({(f.category, f.value.casefold()) for f in found if f.action == "sent"}),
        counts=dict(sorted(counts.items())),
        password=any(f.category in privacy_rules.LOCKED for f in found),
        documents=list(documents.values()),
        parts=[
            MaskPart(
                label=page.label,
                doc_id=page.doc_id,
                name=page.name,
                segments=_segments(p.part.text, p.found),
            )
            for page, p in parts or []
        ],
        unsure=[
            MaskUnsure(
                id=u.id, value=u.value, name=u.name, key=u.key, before=u.before, after=u.after
            )
            for u in unsure
        ],
    )


def blocked_out(pick: linked_documents.Pick) -> list[MaskBlocked]:
    return [MaskBlocked(doc_id=i, name=name, reason=reason) for i, name, reason in pick.blocked]
