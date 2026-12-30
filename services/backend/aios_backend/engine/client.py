"""Loopback client for one running engine (llama-server's OpenAI-compatible API).

Sync, because chat answers are produced in a worker thread (``aios_backend.local``). The engine's
port and key never leave the backend, and no content is logged.

Reasoning ("thinking") text is never part of an answer, so it is never shown, stored or sent back
to the model with the next message (AC-07): thinking is switched off in the chat template, the
server's ``reasoning_content`` is ignored, and any ``<think>`` block that still reaches
``content`` is dropped by ``ThinkFilter``.
"""

import contextlib
import errno
import json
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from aios_backend.engine.launcher import Engine

OPEN, CLOSE = "<think>", "</think>"
# After Stop has shut a connection down, how long its reader has to close it before Stop does.
CLOSE_AFTER_S = 0.5


class EngineAnswerError(Exception):
    """The engine refused the request or broke off. ``str(exc)`` is a short code."""


class ThinkFilter:
    """Drops ``<think>…</think>`` from streamed text, even when a tag is split across chunks."""

    def __init__(self) -> None:
        self._buffer = ""
        self._inside = False

    def feed(self, text: str) -> str:
        self._buffer += text
        out: list[str] = []
        while self._buffer:
            tag = CLOSE if self._inside else OPEN
            at = self._buffer.find(tag)
            if at >= 0:
                if not self._inside:
                    out.append(self._buffer[:at])
                self._buffer = self._buffer[at + len(tag) :]
                self._inside = not self._inside
                continue
            # keep a possible partial tag for the next chunk
            keep = next(
                (n for n in range(len(tag) - 1, 0, -1) if self._buffer.endswith(tag[:n])), 0
            )
            if not self._inside:
                out.append(self._buffer[: len(self._buffer) - keep])
            self._buffer = self._buffer[len(self._buffer) - keep :]
            break
        return "".join(out)

    def flush(self) -> str:
        rest, self._buffer = ("" if self._inside else self._buffer), ""
        return rest


class Streamed:
    """Answer text in chunks. Once the engine has finished, ``usage`` holds its own (prompt,
    completion) token counts, when it reported them (G-03). Closing it closes the request."""

    def __init__(self) -> None:
        self.usage: tuple[int, int] | None = None
        self._chunks: Iterator[str] = iter(())
        # What ``abort`` closes: the open response, or the stream this one passes on.
        self._response: Any = None
        # The request's own client: closed when no response has come yet (the engine sends its
        # headers only once it has read the question).
        self._client: Any = None
        # The connection this request opened (``trace``): what ``abort`` shuts down before any
        # response has come.
        self._network: Any = None
        self._inner: Streamed | None = None
        self.aborted = False
        # What ``abort`` did to each connection, as short codes (no content): for diagnosis.
        self.stop_report: list[str] = []

    def __iter__(self) -> "Streamed":
        return self

    def __next__(self) -> str:
        return next(self._chunks)

    def close(self) -> None:
        close = getattr(self._chunks, "close", None)
        if callable(close):
            close()

    def abort(self) -> None:
        """From another thread (Stop): end the request now, also while the engine is still
        reading the question and no word has come yet; the reader then ends at once. Never
        blocks: the gateway calls it from its event loop."""
        self.aborted = True
        if self._inner is not None:
            self._inner.abort()
        # Shut the socket down: that ends the read of the thread waiting on it at once, where
        # closing it from this thread does not wake that thread on every OS (it then waited for
        # the whole read timeout). Only while this request is still open: a finished one's
        # connection may already serve another request.
        shut: list[Any] = []
        if self._response is None or not getattr(self._response, "is_closed", True):
            response_stream = getattr(self._response, "extensions", {}).get("network_stream")
            for stream in (response_stream, self._network):
                code = _shut_down(stream)
                self.stop_report.append(code)
                if code == "shut":
                    shut.append(stream)
        else:
            self.stop_report.append("finished")
        if not shut:
            self._close()
            return
        # Then leave closing it to the reader, which does so as its read ends. The reader may be
        # just about to wait on this socket: closed under it, the socket's number goes to the
        # next file or socket the process opens, and the reader waits on that one instead (found
        # on macOS: the answer did not end after Stop). Close it here only if the reader has not
        # within a moment: it is not reading, or a shutdown does not wake it on this OS (Windows,
        # where the engine went quiet; by then the reader is waiting, and a close wakes it).
        timer = threading.Timer(CLOSE_AFTER_S, self._close_if_open, args=(shut,))
        timer.daemon = True
        timer.start()

    def _close_if_open(self, streams: list[Any]) -> None:
        if any(_is_open(stream) for stream in streams):
            self.stop_report.append("closed_late")
            self._close()

    def _close(self) -> None:
        for part in (self._response, self._client):
            if part is not None:
                # Already closed, or closing from this thread is refused: nothing more to do.
                with contextlib.suppress(Exception):
                    part.close()

    def trace(self, event: str, info: dict[str, Any]) -> None:
        """httpcore's ``trace`` request extension: keeps the connection this request opens, so
        ``abort`` can shut it down before any response has come."""
        if event.endswith("connect_tcp.complete"):
            self._network = info.get("return_value")


def _shut_down(stream: Any) -> str:
    """Shut down the socket under an httpcore network stream, if it has one and it is open.
    Returns what happened as a short code: "shut", "no_socket" or the OSError's errno name."""
    get = getattr(stream, "get_extra_info", None)
    sock = get("socket") if callable(get) else None
    if not isinstance(sock, socket.socket):
        return "no_socket"
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError as exc:
        return errno.errorcode.get(exc.errno or 0, "oserror")
    return "shut"


def _is_open(stream: Any) -> bool:
    sock = stream.get_extra_info("socket")
    return isinstance(sock, socket.socket) and sock.fileno() != -1


def _usage(event: dict[str, object]) -> tuple[int, int] | None:
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if isinstance(prompt, int) and isinstance(completion, int):
        return prompt, completion
    return None


def _body(
    messages: list[dict[str, str]],
    max_tokens: int | None,
    json_schema: dict[str, object] | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},  # a final chunk with the token counts
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if json_schema is not None:
        # llama-server holds the reply to the schema (Documents as output B9: the plan).
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reply", "schema": json_schema},
        }
    return body


def _events(resp: httpx.Response) -> Iterator[dict[str, object]]:
    for line in resp.iter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except ValueError:
            continue
        if isinstance(event, dict):
            if "error" in event:
                raise EngineAnswerError("engine_error")
            yield event


def _delta(event: dict[str, object]) -> str:
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    delta = choices[0].get("delta")
    content = delta.get("content") if isinstance(delta, dict) else None
    return content if isinstance(content, str) else ""


def _owned(client: httpx.Client, out: Streamed) -> httpx.Client:
    """The client of this one request, which Stop may close (``Streamed.abort``). Stop pressed
    before the request is sent: it is not sent at all."""
    out._client = client
    if out.aborted:
        raise EngineAnswerError("stopped")
    return client


def stream_chat(
    engine: Engine,
    messages: list[dict[str, str]],
    max_tokens: int | None = None,
    json_schema: dict[str, object] | None = None,
) -> Streamed:
    """Answer text in chunks. Closing the iterator closes the request, so the engine stops.
    ``json_schema``: the reply is held to it (a plan, Documents as output B9)."""
    out = Streamed()
    out._chunks = _chunks(engine, messages, max_tokens, out, json_schema)
    return out


def _chunks(
    engine: Engine,
    messages: list[dict[str, str]],
    max_tokens: int | None,
    out: Streamed,
    json_schema: dict[str, object] | None = None,
) -> Iterator[str]:
    think = ThinkFilter()
    with (
        httpx.Client(timeout=httpx.Timeout(600.0, connect=5.0), trust_env=False) as client,
        _owned(client, out).stream(
            "POST",
            f"{engine.base_url}/v1/chat/completions",
            json=_body(messages, max_tokens, json_schema),
            headers={"Authorization": f"Bearer {engine.key}"},
            extensions={"trace": out.trace},  # Stop can shut its connection down
        ) as resp,
    ):
        out._response = resp  # Stop can close it (``Streamed.abort``)
        if resp.status_code != 200:
            raise EngineAnswerError(f"engine_status_{resp.status_code}")
        for event in _events(resp):
            out.usage = _usage(event) or out.usage
            text = think.feed(_delta(event))
            if text:
                yield text
        rest = think.flush()
        if rest:
            yield rest


def count_tokens(engine: Engine, text: str) -> int:
    """How many tokens the loaded model makes of ``text`` (llama-server ``/tokenize``, G-04).
    The text goes only to the engine on loopback; nothing is logged."""
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0), trust_env=False) as client:
        resp = client.post(
            f"{engine.base_url}/tokenize",
            json={"content": text, "add_special": False},
            headers={"Authorization": f"Bearer {engine.key}"},
        )
    if resp.status_code != 200:
        raise EngineAnswerError(f"engine_status_{resp.status_code}")
    tokens = resp.json().get("tokens")
    if not isinstance(tokens, list):
        raise EngineAnswerError("engine_bad_tokenize")
    return len(tokens)


@dataclass(frozen=True)
class Measured:
    tokens_per_second: float
    time_to_first_token_ms: int
    prompt_tokens_per_second: float | None = None  # None: the reading pass gave no figure


BENCHMARK_PROMPT = [
    {"role": "user", "content": "Write three short sentences about the sea, one per line."}
]


# A few words nobody sees, before the speed test measures. The first answer after loading reads
# the model file from disk as it goes, and right after setup the computer is still busy, so a
# cold first test read Slow where a retest read Steady (2013 laptop, and the test VM).
WARM_UP_PROMPT = [{"role": "user", "content": "Say hello."}]
WARM_UP_TOKENS = 8


def warm_up(engine: Engine) -> None:
    """One short answer to warm the model up. Its own prompt, not cached, so the measured
    answer still reads its prompt in full. A failure here never fails the speed test: the
    measured answer reports the engine's state."""
    body = {**_body(WARM_UP_PROMPT, WARM_UP_TOKENS), "stream": False, "cache_prompt": False}
    body.pop("stream_options", None)
    try:
        with httpx.Client(timeout=httpx.Timeout(120.0, connect=5.0), trust_env=False) as client:
            client.post(
                f"{engine.base_url}/v1/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {engine.key}"},
            )
    except httpx.HTTPError:
        pass


def benchmark(engine: Engine, max_tokens: int = 64) -> Measured:
    """One short answer after a warm-up: time to the first words, and generation speed from
    the engine."""
    warm_up(engine)
    began = time.monotonic()
    first: float | None = None
    per_second: float | None = None
    with (
        httpx.Client(timeout=httpx.Timeout(600.0, connect=5.0), trust_env=False) as client,
        client.stream(
            "POST",
            f"{engine.base_url}/v1/chat/completions",
            json=_body(BENCHMARK_PROMPT, max_tokens),
            headers={"Authorization": f"Bearer {engine.key}"},
        ) as resp,
    ):
        if resp.status_code != 200:
            raise EngineAnswerError(f"engine_status_{resp.status_code}")
        pieces = 0
        for event in _events(resp):
            if _delta(event):
                pieces += 1
                if first is None:
                    first = time.monotonic()
            timings = event.get("timings")
            if isinstance(timings, dict) and isinstance(
                timings.get("predicted_per_second"), int | float
            ):
                per_second = float(timings["predicted_per_second"])
    if first is None:
        raise EngineAnswerError("engine_empty_answer")
    if per_second is None:
        elapsed = max(time.monotonic() - first, 1e-3)
        per_second = pieces / elapsed
    return Measured(per_second, round((first - began) * 1000), reading_speed(engine))


# About 100 tokens: long enough for a steady reading speed, short enough to add only a few
# seconds to the speed test on a slow processor. Plain text, nothing about the person.
READING_PROMPT = [
    {
        "role": "user",
        "content": (
            "Read this and reply with one word. A small bakery opens at seven every morning. "
            "The owner bakes bread, rolls and two kinds of cake. On Mondays the shop is closed "
            "so the ovens can be cleaned. Most customers come before nine, on their way to work, "
            "and buy a loaf and a coffee. At noon a few office workers come for sandwiches. In "
            "the afternoon the shop is quiet, and the owner writes the orders for the next day."
        ),
    }
]
MIN_READING_TOKENS = 64  # fewer (most of it cached, or a template that drops text): no figure


def reading_speed(engine: Engine) -> float | None:
    """How fast the engine reads a prompt, in tokens a second, from its own timings. Read in
    full (``cache_prompt`` off) with a one-token answer. None if the engine gives no figure; a
    failure here never fails the speed test."""
    body = {**_body(READING_PROMPT, 1), "stream": False, "cache_prompt": False}
    body.pop("stream_options", None)
    try:
        with httpx.Client(timeout=httpx.Timeout(120.0, connect=5.0), trust_env=False) as client:
            resp = client.post(
                f"{engine.base_url}/v1/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {engine.key}"},
            )
        timings = resp.json().get("timings") if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(timings, dict):
        return None
    tokens, speed = timings.get("prompt_n"), timings.get("prompt_per_second")
    if not isinstance(tokens, int) or tokens < MIN_READING_TOKENS:
        return None
    return float(speed) if isinstance(speed, int | float) and speed > 0 else None
