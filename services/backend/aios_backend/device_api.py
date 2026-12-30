"""The device API v1 (contracts/device-api/v1): the eleven calls a paired phone can make.

The connector posts each call to ``/device/v1/<call>`` with its own token and ``AIOS-Device``,
the key the link proved (process-ipc v2, IPC-71, IPC-72). Each call is checked against that
device's permissions (apps/devices service), then runs the very route the desktop uses, called
inside this process without the network (DEV-03): the same policy, classification, retrieval,
masking and evidence. This module only narrows what goes in and filters what comes out.

Rules: DEV-01 to DEV-09 of the contract. Nothing outside the phone's permissions exists for it
(``not_found``), a conversation is shown whole or not at all, a phone sends only in local
conversations and never with Allow once, chosen documents, files or web search.
"""

import asyncio
import json
import platform
from collections.abc import AsyncIterator
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Header, Request
from fastapi.middleware.asyncexitstack import AsyncExitStackMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.types import ASGIApp, Message, Scope

from aios_backend.apps.devices import service as devices
from aios_backend.errors import AppError
from db.session import DbSession

API_VERSIONS = (1,)  # DEV-08: the current and the previous major version are served
ID = r"^[A-Za-z0-9_-]{1,64}$"
ENDPOINT = r"^[0-9a-f]{64}$"

router = APIRouter(prefix="/device/v1", include_in_schema=False)


def current(
    session: DbSession, aios_device: Annotated[str | None, Header(pattern=ENDPOINT)] = None
) -> devices.Caller:
    return devices.caller(session, aios_device)


Caller = Annotated[devices.Caller, Depends(current)]


# Calling the desktop's own routes inside this process --------------------------------------------


class Inner:
    """One request to the app's router, past the authentication middleware but with the app's
    own error handlers. Only this module builds such a request, for a device that was checked."""

    def __init__(self, request: Request) -> None:
        app = request.app
        handlers = {k: v for k, v in app.exception_handlers.items() if k not in (500, Exception)}
        # The order FastAPI builds: its error handlers, then the exit stack routes need.
        self.asgi: ASGIApp = ExceptionMiddleware(
            AsyncExitStackMiddleware(app.router), handlers=handlers
        )
        self.base: Scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "http",
            "server": ("127.0.0.1", 0),
            "client": ("127.0.0.1", 0),
            "root_path": "",
            "app": app,
            "state": dict(request.scope.get("state") or {}),
        }

    def _scope(self, method: str, path: str, query: dict[str, Any] | None) -> Scope:
        qs = urlencode({k: v for k, v in (query or {}).items() if v is not None}, doseq=True)
        return {
            **self.base,
            "method": method,
            "path": path,
            "raw_path": path.encode(),
            "query_string": qs.encode(),
            "headers": [(b"content-type", b"application/json")],
        }

    async def json(
        self, method: str, path: str, body: Any = None, query: dict[str, Any] | None = None
    ) -> Any:
        status, chunks = 500, []
        payload = b"" if body is None else json.dumps(body).encode()
        sent = False

        async def receive() -> Message:
            nonlocal sent
            if sent:
                await asyncio.sleep(3600)  # nothing more to read: the route is done with us
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}

        async def send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await self.asgi(self._scope(method, path, query), receive, send)
        raw = b"".join(chunks)
        data = json.loads(raw) if raw else None
        if status >= 400:
            code = data.get("error") if isinstance(data, dict) else None
            raise _mapped(status, str(code or ""))
        return data

    async def stream(self, path: str, body: Any) -> AsyncIterator[bytes]:
        """The route's Server-Sent Events as they come. If the phone goes away the answer goes
        on at the host and is stored (C5): only this reader stops."""
        queue: asyncio.Queue[bytes | None | tuple[int, bytes]] = asyncio.Queue()
        payload = json.dumps(body).encode()
        state = {"sent": False, "status": 500}

        async def receive() -> Message:
            if state["sent"]:
                await asyncio.sleep(3600)
            state["sent"] = True
            return {"type": "http.request", "body": payload, "more_body": False}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if state["status"] >= 400:
                    await queue.put((int(state["status"]), chunk))
                elif chunk:
                    await queue.put(chunk)
                if not message.get("more_body"):
                    await queue.put(None)

        async def run() -> None:
            await self.asgi(self._scope("POST", path, None), receive, send)

        task = asyncio.create_task(run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    return
                if isinstance(item, tuple):
                    status, raw = item
                    try:
                        code = str(json.loads(raw).get("error") or "")
                    except (ValueError, AttributeError):
                        code = ""
                    raise _mapped(status, code)
                yield item
        finally:
            if not task.done():
                task.cancel()


def _mapped(status: int, code: str) -> AppError:
    """A local API error, as the contract's codes. Never the route's own detail."""
    if status == 404 or code.endswith("_not_found") or code == "not_generating":
        return AppError("not_found", 404)
    if code in ("generation_in_progress", "busy", "answering"):
        return AppError("busy", 409)
    if code in ("no_model", "engine_unavailable", "engine_failed", "model_missing"):
        return AppError("unavailable", 503)
    if status == 422:
        return AppError("invalid", 422)
    if status in (409, 503):
        return AppError("unavailable", 503)
    return AppError("internal", 500)


# Shapes the phone sees --------------------------------------------------------------------------


def _conversation(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": c["id"],
        "title": c["title"],
        "classification": c["classification_effective"],
        "updated_at": c["updated_at"],
        "preview": c.get("last_message_preview"),
        "read_only": c.get("current_provider") != "local",  # DEV-05
    }


SIZE_WORDS = {
    "small": "Light",
    "medium": "Standard",
}  # anything larger: "Large" (the desktop's words)
PLACES = {"local": "This computer", "company": "Company server", "resource": "Linked AI model"}
Labels = dict[str, str]


async def _labels(inner: "Inner") -> Labels:
    """MOB-CHAT-07: the desktop badge's words for each installed model ("Light · MiniCPM5 2B").
    A failed read only leaves the label out."""
    try:
        models = await inner.json("GET", "/models")
    except AppError:
        return {}
    return {
        str(m["id"]): f"{SIZE_WORDS.get(str(m.get('tier')), 'Large')} · {m.get('name')}"
        for m in models
        if isinstance(m, dict) and m.get("id") and m.get("name")
    }


def _badge(m: dict[str, Any], labels: Labels) -> tuple[str | None, str | None]:
    """The model and the place an answer was written, as the desktop badge shows them."""
    if m.get("role") != "assistant":
        return None, None
    provider = str(m.get("provider") or "")
    model_id = m.get("model_id")
    if model_id == "aios-library":
        return "AIOS · from your library", PLACES["local"]
    if provider == "local":
        model = labels.get(str(model_id)) if model_id else None
    else:
        model = str(model_id) if model_id else None
    return model, PLACES.get(provider)


def _message(m: dict[str, Any], labels: Labels | None = None) -> dict[str, Any]:
    """DEV-06: documents and files are a line that names them, never their content."""
    lines = []
    knowledge = m.get("knowledge") or {}
    if m.get("document_id"):
        lines.append("Document: " + str(m.get("content") or "")[:300])
    for f in m.get("files") or []:
        name = f.get("name") if isinstance(f, dict) else None
        if name:
            lines.append("File: " + str(name)[:260])
    is_card = bool(m.get("document_id"))
    return {
        "id": m["id"],
        "role": m["role"],
        "text": "" if is_card else m.get("content", ""),
        "status": m.get("status"),
        "created_at": m.get("created_at"),
        "classification": m.get("classification_effective"),
        "knowledge": bool(isinstance(knowledge, dict) and knowledge.get("used")),
        "sources": [
            {
                "n": s.get("n"),
                "name": s.get("name"),
                "page": s.get("page"),
                "place": s.get("place"),
                "text": s.get("text"),
            }
            for s in (m.get("sources") or [])
            if isinstance(s, dict)
        ],
        "lines": lines,
        **dict(zip(("model", "place"), _badge(m, labels or {}), strict=True)),
    }


# The eleven calls ------------------------------------------------------------------------------


class HelloIn(BaseModel):
    api: list[int] = Field(min_length=1, max_length=8)


class ProjectIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)


class ConversationIn(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)


class OpenIn(ConversationIn):
    before: str | None = Field(default=None, max_length=64)
    limit: int = Field(default=30, ge=1, le=100)


class NewIn(ProjectIn):
    title: str | None = Field(default=None, max_length=200)


class SendIn(ConversationIn):
    request_id: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=20_000)
    knowledge: bool = False
    collection: str | None = Field(default=None, min_length=1, max_length=260)


class SearchIn(BaseModel):
    q: str = Field(min_length=1, max_length=200)


class Empty(BaseModel):
    pass


async def _done(session: DbSession, who: devices.Caller, call: str, result: str = "ok") -> None:
    await asyncio.to_thread(devices.record_call, session, who, call, result)


def _chats_changed(request: Request) -> None:
    """A phone changed a conversation: the window's lists follow (GET /devices/changes)."""
    request.app.state.phone.chats_changed()


@router.post("/hello")
async def hello(body: HelloIn, who: Caller, request: Request, session: DbSession) -> dict[str, Any]:
    common = sorted(set(body.api) & set(API_VERSIONS))
    if not common:
        await _done(session, who, "hello", "update_app")
        raise AppError("update_app", 426)
    # Remote access (MOB-CONN-01, MOB-RLY-02): the relays travel to the phone over the sealed link
    # only. Empty while remote access is off or no relay is named: the phone then contacts none.
    _, relays = await asyncio.to_thread(
        devices.remote_now, session, request.app.state.settings.phone_relay_urls
    )
    relays = devices.relays_for_phone(relays, request.app.state.phone.home_relay)
    await _done(session, who, "hello")
    return {
        "api": common[-1],
        "host_name": platform.node(),
        "device_name": who.name,
        "locked": False,
        "projects": len(who.projects),
        "collections": len(who.collections),
        "relays": relays,
    }


@router.post("/projects")
async def projects(body: Empty, who: Caller, request: Request, session: DbSession) -> Any:
    found = await Inner(request).json("GET", "/projects")
    out = [
        {"id": p["id"], "name": p["name"], "classification": p["classification"]}
        for p in found
        if p["id"] in who.projects and not p.get("archived")
    ]
    await _done(session, who, "projects")
    return {"projects": out}


@router.post("/conversations")
async def conversations(body: ProjectIn, who: Caller, request: Request, session: DbSession) -> Any:
    devices.may_use_project(who, body.project_id)
    found = await Inner(request).json("GET", f"/projects/{body.project_id}/conversations")
    shown = [c for c in found if not c.get("archived")]
    hidden = await asyncio.to_thread(devices.held_back, session, who, [c["id"] for c in shown])
    await _done(session, who, "conversations")
    return {
        "conversations": [_conversation(c) for c in shown if c["id"] not in hidden],
        "held_back": len(hidden),
    }


async def _visible(session: DbSession, who: devices.Caller, conversation_id: str) -> None:
    await asyncio.to_thread(devices.may_open, session, who, conversation_id)


@router.post("/open")
async def open_conversation(body: OpenIn, who: Caller, request: Request, session: DbSession) -> Any:
    await _visible(session, who, body.conversation_id)
    inner = Inner(request)
    conv = await inner.json("GET", f"/conversations/{body.conversation_id}")
    messages = await inner.json("GET", f"/conversations/{body.conversation_id}/messages")
    if body.before is not None:
        ids = [m["id"] for m in messages]
        if body.before not in ids:
            raise AppError("not_found", 404)
        messages = messages[: ids.index(body.before)]
    page = messages[-body.limit :]
    labels = await _labels(inner)
    await _done(session, who, "open")
    return {
        "conversation": _conversation(conv),
        "messages": [_message(m, labels) for m in page],
        "more": len(messages) > len(page),
    }


@router.post("/new")
async def new_conversation(body: NewIn, who: Caller, request: Request, session: DbSession) -> Any:
    devices.may_use_project(who, body.project_id)
    inner = Inner(request)
    conv = await inner.json(
        "POST", f"/projects/{body.project_id}/conversations", {"title": body.title}
    )
    if conv.get("current_provider") != "local":  # DEV-05: a phone's conversation is local
        conv = await inner.json("POST", f"/conversations/{conv['id']}/provider", {"to": "local"})
    await _done(session, who, "new")
    _chats_changed(request)
    return {"conversation": _conversation(conv)}


def _sse(event: str, data: Any) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def _events(raw: bytes) -> list[tuple[str, Any]]:
    out = []
    for block in raw.decode("utf-8", "replace").split("\n\n"):
        event, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event is not None:
            out.append((event, data))
    return out


def _filtered(event: str, data: Any, labels: Labels | None = None) -> tuple[str, Any]:
    if event == "started":
        user = (data or {}).get("user")
        return event, {
            "assistant_id": (data or {}).get("assistant_id"),
            "user": _message(user) if isinstance(user, dict) else None,
        }
    if event == "delta":
        return event, {"text": (data or {}).get("text", "")}
    if event == "phase":
        return event, {"phase": (data or {}).get("phase")}
    if event == "done":
        assistant = (data or {}).get("assistant")
        return event, {
            "message": _message(assistant, labels) if isinstance(assistant, dict) else None
        }
    code = str((data or {}).get("error") or "internal")
    assistant = (data or {}).get("assistant")
    mapped = "unavailable" if code == "answer_interrupted" else _mapped(500, code).code
    return "error", {
        "error": mapped,
        "message": _message(assistant, labels) if isinstance(assistant, dict) else None,
    }


@router.post("/send")
async def send(body: SendIn, who: Caller, request: Request, session: DbSession) -> Any:
    await _visible(session, who, body.conversation_id)
    inner = Inner(request)
    conv = await inner.json("GET", f"/conversations/{body.conversation_id}")
    if conv.get("current_provider") != "local":
        await _done(session, who, "send", "read_only")
        raise AppError("read_only", 409)
    collection = None
    if body.knowledge:
        allowed = sorted(who.collections)
        if not allowed:
            raise AppError("not_found", 404)
        collection = body.collection or allowed[0]
        if collection not in who.collections:
            raise AppError("not_found", 404)
    seen = await asyncio.to_thread(
        devices.remember_request, session, who, body.request_id, body.conversation_id
    )
    if seen is not None:  # DEV-07: never twice
        await _done(session, who, "send", "duplicate")
        raise AppError("duplicate", 409)
    question: dict[str, Any] = {
        "text": body.text,
        # DEV-05: no Allow once, no chosen documents, no files, no web search from a phone.
        "allowed": False,
        "send_once": [],
        "knowledge_ids": [],
        "attachment_ids": [],
        "search_id": None,
        "knowledge_mode": "auto" if collection else "off",
        "collection": collection,
    }
    labels = await _labels(inner)
    frames = inner.stream(f"/conversations/{body.conversation_id}/messages/stream", question)
    first = await anext(frames)  # errors before the answer starts are a plain reply
    await _done(session, who, "send")
    _chats_changed(request)  # the question is saved: the window shows it

    async def out() -> AsyncIterator[bytes]:
        try:
            async for block in answer():
                yield block
        finally:
            _chats_changed(request)  # the answer is saved, stopped or failed

    async def answer() -> AsyncIterator[bytes]:
        pending = first
        buffer = b""
        while True:
            buffer += pending
            *complete, buffer = buffer.split(b"\n\n")
            for block in complete:
                for event, data in _events(block + b"\n\n"):
                    yield _sse(*_filtered(event, data, labels))
            try:
                pending = await anext(frames)
            except StopAsyncIteration:
                return
            except AppError as error:
                yield _sse("error", {"error": error.code, "message": None})
                return

    return StreamingResponse(
        out(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )


@router.post("/generation")
async def generation(
    body: ConversationIn, who: Caller, request: Request, session: DbSession
) -> Any:
    await _visible(session, who, body.conversation_id)
    found = await Inner(request).json("GET", f"/conversations/{body.conversation_id}/generation")
    await _done(session, who, "generation")
    return {
        "generating": found.get("generating", False),
        "message_id": found.get("message_id"),
        "phase": found.get("phase"),
        "text": found.get("text"),
    }


@router.post("/stop")
async def stop(body: ConversationIn, who: Caller, request: Request, session: DbSession) -> Any:
    await _visible(session, who, body.conversation_id)
    inner = Inner(request)
    try:
        found = await inner.json("POST", f"/conversations/{body.conversation_id}/stop")
    except AppError as error:
        if error.code == "unavailable":
            raise AppError("not_found", 404) from None  # nothing was answering
        if error.code == "stop_timeout":  # the engine is still ending it: the phone says so
            raise AppError("stopping", 504) from None
        raise
    await _done(session, who, "stop")
    _chats_changed(request)
    return {"message": _message(found, await _labels(inner))}


@router.post("/search")
async def search(body: SearchIn, who: Caller, request: Request, session: DbSession) -> Any:
    inner = Inner(request)
    hits: list[dict[str, Any]] = []
    titles: dict[str, str] = {}
    for project_id in sorted(who.projects):  # only its own projects are ever searched
        try:
            found = await inner.json(
                "GET", "/search", query={"q": body.q, "project_id": project_id, "limit": 50}
            )
        except AppError as error:
            if error.code == "not_found":
                continue
            raise
        mine = [h for h in found if h.get("project_id") in who.projects]
        if mine:  # MOB-CHAT-02: a hit shows its conversation's title
            convs = await inner.json("GET", f"/projects/{project_id}/conversations")
            titles.update({str(c["id"]): str(c.get("title") or "") for c in convs})
            # The phone's lists leave archived conversations out; so does its search.
            archived = {str(c["id"]) for c in convs if c.get("archived")}
            mine = [h for h in mine if h.get("conversation_id") not in archived]
        hits += mine
    hidden = await asyncio.to_thread(
        devices.held_back, session, who, sorted({h["conversation_id"] for h in hits})
    )
    await _done(session, who, "search")
    return {
        "hits": [
            {
                "conversation_id": h["conversation_id"],
                "title": titles.get(h["conversation_id"], ""),
                "project_id": h["project_id"],
                "message_id": h["message_id"],
                "snippet": h["snippet"],
                "created_at": h["created_at"],
            }
            for h in hits
            if h["conversation_id"] not in hidden
        ][:100]
    }


@router.post("/collections")
async def collections(body: Empty, who: Caller, request: Request, session: DbSession) -> Any:
    found = await Inner(request).json("GET", "/knowledge/collections")
    await _done(session, who, "collections")
    return {
        "collections": [
            {"name": c["name"], "documents": c["documents"], "level": c.get("level")}
            for c in found
            if c["name"] in who.collections
        ]
    }


@router.post("/disconnect")
async def disconnect(body: Empty, who: Caller, request: Request, session: DbSession) -> Any:
    await asyncio.to_thread(
        devices.remove, session, request.app.state.phone, who.device_id, "device"
    )
    return {}
