"""Background requests to the local model give way to the person's answer.

The engine has one slot (engine/launcher.py): a background request it is working on would make
the person's question wait for it. Titles, the conversation summary, document reading and checks
across files are stopped when an answer begins, keep nothing from the stopped request, and are
done again later."""

import threading
from collections.abc import Iterator

import pytest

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
