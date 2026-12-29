"""Stop ends an engine answer at once, also while the engine sends nothing (G-02).

Stop ends the engine request from another thread (``Streamed.abort``) while the answer's own
thread waits for the next bytes. Closing a socket does not wake a thread waiting on it on every
OS: where it does not, and no more bytes come, the answer waited for the whole read timeout
(10 minutes) instead of stopping. These tests use an engine that goes quiet, so they fail that
way on any OS when the socket is not shut down first. Closing it from Stop's thread is not safe
either (the reader may be just about to wait on it), so the reader closes it, or Stop does a
moment later if the reader has not.
"""

import contextlib
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import pytest

from aios_backend.engine import client as engine_client
from aios_backend.engine.launcher import Engine
from aios_backend.providers import ProviderRouter

HEADERS = (
    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
)
FIRST_WORD = b'data: {"choices":[{"delta":{"content":"One"}}]}\n\n'


@contextmanager
def quiet_engine(send: bytes) -> Iterator[Engine]:
    """A loopback engine that reads the request, sends ``send`` and then nothing more."""
    server = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def serve() -> None:
        try:
            conn, _ = server.accept()
        except OSError:  # closed before any request came (Stop before sending)
            return
        with conn:
            conn.recv(65536)
            if send:
                conn.sendall(send)
            stop.wait(30)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    process = cast("subprocess.Popen[bytes]", None)
    try:
        yield Engine(process=process, port=server.getsockname()[1], key="k", model=Path("m"))
    finally:
        stop.set()
        server.close()


def _chunk(data: bytes) -> bytes:
    return f"{len(data):x}\r\n".encode() + data + b"\r\n"


def _stopped_within(stream: engine_client.Streamed, read: threading.Event) -> float:
    """Read ``stream`` in its own thread, press Stop once it waits, return how long it took to end."""
    ended = threading.Event()

    def reader() -> None:
        # Closed by Stop: it may end with an error; only that it ends matters here.
        with contextlib.suppress(Exception):
            for _ in stream:
                read.set()
        ended.set()

    threading.Thread(target=reader, daemon=True).start()
    assert read.wait(5), "the reader never got going"
    time.sleep(0.3)  # now waiting for bytes that do not come
    started = time.monotonic()
    stream.abort()
    assert ended.wait(5), "Stop did not end the answer: the reader still waits for the engine"
    return time.monotonic() - started


def _answer(engine: Engine, path: str) -> engine_client.Streamed:
    """An answer straight from the engine, or through the provider router's own request (the
    gateway path; here the quiet server stands in for the gateway)."""
    messages = [{"role": "user", "content": "Count"}]
    if path == "direct":
        return engine_client.stream_chat(engine, messages)
    return ProviderRouter(FakeModels(), engine.base_url).answer("local", "m", messages)


class FakeModels:
    """The router's local source; never asked here (the request goes to the quiet server)."""


@pytest.mark.parametrize("path", ["direct", "gateway"])
def test_g02_stop_ends_an_answer_while_the_engine_is_quiet(path: str) -> None:
    """The engine sent one word and then nothing: Stop ends the answer at once."""
    with quiet_engine(HEADERS + _chunk(FIRST_WORD)) as engine:
        word = threading.Event()
        assert _stopped_within(_answer(engine, path), word) < 2


@pytest.mark.parametrize("path", ["direct", "gateway"])
def test_g02_stop_ends_an_answer_before_the_engine_answers(path: str) -> None:
    """The engine is still reading the question (no headers yet): Stop ends the request too."""
    with quiet_engine(b"") as engine:
        sent = threading.Event()
        threading.Timer(0.3, sent.set).start()  # the request is out by then
        assert _stopped_within(_answer(engine, path), sent) < 2


def _socket(stream: engine_client.Streamed) -> socket.socket:
    sock = stream._response.extensions["network_stream"].get_extra_info("socket")
    assert isinstance(sock, socket.socket)
    return sock


@pytest.mark.parametrize("path", ["direct", "gateway"])
def test_g02_stop_does_not_close_the_socket_under_the_reader(path: str) -> None:
    """Stop shuts the connection down but does not close it at once. The answer's own thread may
    be just about to wait on the socket; closed under it, the socket's number goes to the next
    file or socket the process opens, and the thread waits on that one instead (found on macOS:
    the answer did not end after Stop). The answer still ends and its socket is closed: by the
    reader as its read ends, or by Stop a moment later where a shutdown does not wake a read
    (Windows, seen in CI)."""
    with quiet_engine(HEADERS + _chunk(FIRST_WORD)) as engine:
        stream = _answer(engine, path)
        assert next(stream) == "One"
        sock = _socket(stream)
        stream.abort()
        assert stream.stop_report[0] == "shut"
        assert sock.fileno() != -1, "Stop closed the socket under the reader"
        started = time.monotonic()
        with pytest.raises(Exception):  # noqa: B017 - ended by Stop
            next(stream)
        assert time.monotonic() - started < engine_client.CLOSE_AFTER_S + 1
        assert sock.fileno() == -1, "the socket was left open"


def test_g02_stop_closes_the_socket_itself_when_the_reader_does_not() -> None:
    """Where the reader does not end soon after the shutdown (it is not reading, or a shutdown
    does not wake it on this OS), Stop closes the connection itself a moment later."""
    with quiet_engine(HEADERS + _chunk(FIRST_WORD)) as engine:
        stream = engine_client.stream_chat(engine, [{"role": "user", "content": "Count"}])
        assert next(stream) == "One"
        sock = _socket(stream)
        stream.abort()
        deadline = time.monotonic() + engine_client.CLOSE_AFTER_S + 2
        while sock.fileno() != -1:
            assert time.monotonic() < deadline, "nothing closed the socket after Stop"
            time.sleep(0.02)
        assert "closed_late" in stream.stop_report


@pytest.mark.parametrize("send", [b"", HEADERS + _chunk(FIRST_WORD)])
def test_g02_stop_twice_or_after_the_end_is_harmless(send: bytes) -> None:
    with quiet_engine(send) as engine:
        stream = engine_client.stream_chat(engine, [{"role": "user", "content": "Count"}])
        stream.abort()
        stream.abort()
        with pytest.raises(Exception):  # noqa: B017 - stopped before it was sent: never sent
            next(stream)
