"""Background requests to the local model give way to the person's answer.

The engine has one slot (engine/launcher.py): a background request it is working on would make
the person's question wait for it. Titles, the conversation summary, document reading and checks
across files are stopped when an answer begins, keep nothing from the stopped request, and are
done again later."""

import threading
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aios_backend.apps.chat import service
from aios_backend.runtime import Generations, Stopped, giving_way


class Blocking:
    """An engine request that writes nothing until it is closed (``Streamed.abort``)."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.aborted = threading.Event()
        self.closed = False

    def __iter__(self) -> Iterator[str]:
        self.started.set()
        if not self.aborted.wait(10):
            yield "too late"
            return
        raise ConnectionError("closed")

    def abort(self) -> None:
        self.aborted.set()

    def close(self) -> None:
        self.closed = True


def test_an_answer_beginning_stops_the_request_and_the_job_keeps_nothing() -> None:
    generations = Generations()
    request = Blocking()
    outcome: list[object] = []

    def job() -> None:
        try:
            with giving_way(generations, request) as chunks:
                outcome.append("".join(chunks))
        except Stopped:
            outcome.append(Stopped)

    worker = threading.Thread(target=job)
    worker.start()
    assert request.started.wait(5)
    generations.end(generations.begin("c", "m", "local"))  # the person asks
    worker.join(5)
    assert request.aborted.is_set() and request.closed
    assert outcome == [Stopped]


def test_nothing_is_sent_while_an_answer_is_being_written() -> None:
    generations = Generations()
    held = generations.begin("c", "m", "local")
    request = Blocking()
    with pytest.raises(Stopped), giving_way(generations, request) as chunks:
        "".join(chunks)
    assert not request.started.is_set()  # the request was never started
    generations.end(held)


def test_the_answer_a_job_follows_does_not_stop_it() -> None:
    """A title or summary starts while the answer it follows is still ending."""
    generations = Generations()
    held = generations.begin("c", "m", "local")
    with giving_way(generations, iter(["A title"]), after=held) as chunks:
        assert "".join(chunks) == "A title"
    generations.end(held)


def test_a_request_for_the_question_before_its_answer_also_stops_the_background() -> None:
    """The search words are asked for before the answer begins: the background gives way to them
    too. A request it is working on is stopped, and none is sent until they are done."""
    generations = Generations()
    request = Blocking()
    outcome: list[object] = []

    def job() -> None:
        try:
            with giving_way(generations, request) as chunks:
                outcome.append("".join(chunks))
        except Stopped:
            outcome.append(Stopped)

    worker = threading.Thread(target=job)
    worker.start()
    assert request.started.wait(5)
    with generations.first():
        worker.join(5)
        assert request.aborted.is_set() and outcome == [Stopped]
        later = Blocking()
        with pytest.raises(Stopped), giving_way(generations, later) as chunks:
            "".join(chunks)
        assert not later.started.is_set()
        assert not generations.quiet_for(0) and not generations.busy()
    assert not generations.held()


# ------------------------------------------------------------------ chat: the answer begins first
@pytest.mark.parametrize("path", ["messages/stream", "messages", "regenerate/stream", "regenerate"])
def test_documents_and_masking_are_read_after_the_background_was_stopped(
    chat: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Found in review: the answer began only after the document step and masking, and both
    may ask the local model (reading documents; the health check before a cloud model). A title
    or summary the engine was still working on made the question wait. The answer begins, and
    the background is stopped, before either."""
    generations = chat.app.state.generations  # type: ignore[attr-defined]
    seen: list[tuple[str, bool]] = []

    def recording(name: str) -> Any:
        real = getattr(service, name)

        def call(*args: Any, **kwargs: Any) -> Any:
            seen.append((name, generations.busy()))
            return real(*args, **kwargs)

        return call

    project = chat.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = chat.post(f"/projects/{project['id']}/conversations", json={}).json()["id"]
    if path.startswith("regenerate"):
        first = chat.post(f"/conversations/{conv}/messages", json={"text": "Hello there"})
        assert first.status_code == 200, first.text
        generations.background.wait(10)
    for name in ("_document_step", "_outgoing"):
        monkeypatch.setattr(service, name, recording(name))
    began = threading.Event()
    stop_all = generations.background.stop_all

    def stopping(spare: str | None = None) -> None:
        began.set()
        stop_all(spare)

    monkeypatch.setattr(generations.background, "stop_all", stopping)
    body = {} if path.startswith("regenerate") else {"text": "Which supplier sent it?"}
    resp = chat.post(f"/conversations/{conv}/{path}", json=body)
    assert resp.status_code == 200, resp.text
    generations.background.wait(10)
    assert began.is_set()
    assert {name for name, _ in seen} == {"_document_step", "_outgoing"}
    assert all(busy for _, busy in seen), seen
