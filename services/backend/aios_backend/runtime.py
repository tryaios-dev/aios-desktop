"""In-process state shared by several apps: the answer being generated right now.

Not stored anywhere. Chat registers a generation while it produces an answer; Stop asks it to
end; the models app (benchmark) and the system status read whether one is running. Only one
generation runs at a time, like the UI expects (a second send answers ``409 busy``).
``Generations.background`` runs the work chat does after an answer: refreshing a conversation's
summary (MVP 11.2), so the next request does not wait for it, and its title.

The local engine has one slot, so a background request it is working on would make the person's
question wait for it. Every background request to the local model (titles, the conversation
summary, document reading, checks across files) goes through ``giving_way``: it is not sent while
an answer is being written, and it is stopped when one begins. The answer begins before anything
is asked for it (documents, masking), and the search words asked before it hold the background
the same way (``Generations.first``). The job keeps nothing from it and does it again later.
"""

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends, Request

from aios_common.logging import get_logger, log_event

log = get_logger("runtime")

STOP_WAIT_SECONDS = 10.0


@dataclass
class Generation:
    conversation_id: str
    message_id: str
    provider: str
    phase: str = "preparing"  # loading_engine | preparing | streaming
    # The answer so far, for the desktop app's live view (GET .../generation). Memory only:
    # never stored or logged here; the finished answer is stored by chat as usual.
    text: str = ""
    # A document being changed (documents F10): the parts being written again and the one being
    # written now, for its card. Memory only, as the text is.
    changing: dict[str, Any] | None = None
    section: int | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    result: Any = None  # the final message, set by chat when the answer is stored


class Busy(Exception):
    """Another answer is being generated."""


class Background:
    """Work after an answer, in its own thread: at most one job per conversation at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: dict[str, threading.Thread] = {}
        self._stoppable: dict[int, tuple[str | None, Callable[[], None]]] = {}
        self._job = threading.local()  # the key of the job running in this thread

    @contextmanager
    def stoppable(self, stop: Callable[[], None]) -> Iterator[threading.Event]:
        """While inside, ``stop_all`` calls ``stop`` (e.g. closing an engine request). The event
        tells the job it was stopped."""
        stopped = threading.Event()

        def call() -> None:
            stopped.set()
            stop()

        with self._lock:
            self._stoppable[id(call)] = (getattr(self._job, "key", None), call)
        try:
            yield stopped
        finally:
            with self._lock:
                self._stoppable.pop(id(call), None)

    def stop_all(self, spare: str | None = None) -> None:
        """Stop every job that said it can be stopped (an answer is beginning), except the job
        started under ``spare``: the answer waits for that one (``join``)."""
        with self._lock:
            calls = [call for key, call in self._stoppable.values() if key is None or key != spare]
        for call in calls:
            try:
                call()
            except Exception as exc:  # the job ends on its own; the answer goes on
                log_event(log, "background_stop_failed", error_code=type(exc).__name__)

    def start(self, conversation_id: str, work: Callable[[], None]) -> bool:
        """Run ``work`` unless a job for this conversation is still running. True if started."""
        with self._lock:
            running = self._running.get(conversation_id)
            if running is not None and running.is_alive():
                return False
            thread = threading.Thread(
                target=self._run, args=(conversation_id, work), name="aios-summary", daemon=True
            )
            self._running[conversation_id] = thread
        thread.start()
        return True

    def join(self, conversation_id: str, until: threading.Event | None = None) -> bool:
        """Until the job started under ``conversation_id`` has ended, if one is running. False
        when ``until`` was set first (Stop pressed while waiting): the job may still be running."""
        with self._lock:
            thread = self._running.get(conversation_id)
        if thread is None or thread is threading.current_thread():
            return True
        while True:
            thread.join(None if until is None else 0.1)
            if not thread.is_alive():
                return True
            if until is not None and until.is_set():
                return False

    def _run(self, conversation_id: str, work: Callable[[], None]) -> None:
        self._job.key = conversation_id
        try:
            work()
        except Exception as exc:  # the next answer tries again
            log_event(log, "background_job_failed", error_code=type(exc).__name__)
        finally:
            with self._lock:
                if self._running.get(conversation_id) is threading.current_thread():
                    del self._running[conversation_id]

    def wait(self, timeout: float | None = None) -> None:
        """Until the jobs running now have ended (tests; shutdown)."""
        with self._lock:
            threads = list(self._running.values())
        for thread in threads:
            thread.join(timeout)


class Stopped(Exception):
    """An answer began: this background request was stopped and nothing from it is kept."""


@contextmanager
def giving_way(
    generations: "Generations", chunks: Iterable[str], after: Generation | None = None
) -> Iterator[Iterator[str]]:
    """A background request's ``chunks`` that give way to the person's answer: not started when an
    answer other than ``after`` (the one a title or summary follows) is being written, and stopped
    when one begins (the engine request is closed). Raises ``Stopped`` at the end of the block
    when either happened, so the job keeps nothing from it."""
    abort = getattr(chunks, "abort", None)
    with generations.background.stoppable(abort if callable(abort) else lambda: None) as stopped:
        current = generations.current()
        if (current is not None and current is not after) or generations.held():
            stopped.set()  # began before this request was registered: it is never sent
        try:
            yield _until(chunks, stopped)
        except Exception:
            if not stopped.is_set():
                raise
        finally:
            close = getattr(chunks, "close", None)
            if callable(close):
                close()  # the engine request itself, not only the reading of it
    if stopped.is_set():
        raise Stopped


def _until(chunks: Iterable[str], stopped: threading.Event) -> Iterator[str]:
    """``chunks`` until ``stopped`` is set. Already set: ``chunks`` is never started."""
    if stopped.is_set():
        return
    for chunk in chunks:
        if stopped.is_set():
            return
        yield chunk


class Generations:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current: Generation | None = None
        self._last_end: float | None = None  # time.monotonic() when the last answer ended
        self._held = 0  # requests for a question before its answer begins (``first``)
        self.background = Background()

    def begin(
        self, conversation_id: str, message_id: str, provider: str, spare: str | None = None
    ) -> Generation:
        """The answer being written now. Background requests are stopped, except the job started
        under ``spare`` (``Background.stop_all``)."""
        with self._lock:
            if self._current is not None:
                raise Busy
            self._current = Generation(conversation_id, message_id, provider)
            current = self._current
        self.background.stop_all(spare)  # a title being written would hold the engine's one slot
        return current

    def end(self, generation: Generation, result: Any = None) -> None:
        """Once: a second call (the caller's own clean-up after it was ended) changes nothing."""
        with self._lock:
            if generation.finished.is_set():
                return
            generation.result = result
            if self._current is generation:
                self._current = None
            self._last_end = time.monotonic()
        generation.finished.set()

    @contextmanager
    def first(self) -> Iterator[None]:
        """Requests for the person's question before its answer begins (the search words): the
        background gives way to them as to an answer. Its requests are stopped, and none is sent
        until the block ends."""
        with self._lock:
            self._held += 1
        self.background.stop_all()
        try:
            yield
        finally:
            with self._lock:
                self._held -= 1
                self._last_end = time.monotonic()

    def held(self) -> bool:
        with self._lock:
            return self._held > 0

    def current(self) -> Generation | None:
        with self._lock:
            return self._current

    def for_conversation(self, conversation_id: str) -> Generation | None:
        current = self.current()
        return current if current and current.conversation_id == conversation_id else None

    def busy(self) -> bool:
        return self.current() is not None

    def quiet_for(self, seconds: float) -> bool:
        """No answer is being written, and none ended in the last ``seconds``: the person is not
        chatting, so work in the background may ask the local model (it does one thing at a
        time, and a question would otherwise wait behind it)."""
        with self._lock:
            if self._current is not None or self._held:
                return False
            return self._last_end is None or time.monotonic() - self._last_end >= seconds


def get_generations(request: Request) -> Generations:
    generations: Generations = request.app.state.generations
    return generations


GenerationsDep = Annotated[Generations, Depends(get_generations)]
