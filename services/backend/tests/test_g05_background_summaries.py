"""G-05 / AC-07: summaries are refreshed in the background after an answer (MVP 11.2), are capped
in length, and a 100-message conversation keeps coherent context within the model's budget."""

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend.apps.chat.service import (
    SUMMARY_INSTRUCTION,
    SUMMARY_MAX_TOKENS,
    context_budget,
    safe_estimate,
)
from aios_backend.config import Settings
from aios_backend.main import create_app
from db.session import Database

CONTEXT = 2400  # budget 680 tokens
FACT = "The project code word is BLUE-HERON."


class SummarisingModel(FakeAnswers):
    """Answers "Noted."; a summary request gets ``summary`` (carrying the first message's fact).
    ``hold`` keeps a summary request waiting until it is set."""

    def __init__(self, summary: str = f"{FACT} The person sent supplier questions.") -> None:
        super().__init__("Noted.", context_length=CONTEXT)
        self.summary = summary
        self.hold: threading.Event | None = None

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if messages[0]["content"] != SUMMARY_INSTRUCTION:
            yield from super().answer(provider, model_id, messages)
            return
        self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
        if self.hold is not None:
            assert self.hold.wait(10)
        for word in self.summary.split(" "):
            yield word + " "


def is_summary(call: dict[str, Any]) -> bool:
    return bool(call["messages"][0]["content"] == SUMMARY_INSTRUCTION)


@pytest.fixture
def model() -> SummarisingModel:
    return SummarisingModel()


@pytest.fixture
def api(settings: Settings, db: Database, model: SummarisingModel) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c
        c.app.state.generations.background.wait(10)  # type: ignore[attr-defined]


def conversation(api: TestClient) -> str:
    project = api.post("/projects", json={"name": "P", "classification": "internal"}).json()
    return str(api.post(f"/projects/{project['id']}/conversations", json={}).json()["id"])


def send(api: TestClient, conv: str, text: str, wait: bool = True) -> None:
    resp = api.post(f"/conversations/{conv}/messages", json={"text": text})
    assert resp.status_code == 200, resp.text
    if wait:
        api.app.state.generations.background.wait(10)  # type: ignore[attr-defined]


QUESTION = "Which supplier sent the March delivery note, and is the invoice matched yet? " * 3


def test_ac_07_a_100_message_conversation_keeps_coherent_context(
    api: TestClient, model: SummarisingModel
) -> None:
    conv = conversation(api)
    send(api, conv, f"{FACT} {QUESTION}")
    for _ in range(49):  # 50 questions and 50 answers: 100 messages
        send(api, conv, QUESTION)
    assert len(api.get(f"/conversations/{conv}/messages").json()) == 100

    answers = [c["messages"] for c in model.calls if not is_summary(c)]
    summaries = [c for c in model.calls if is_summary(c)]
    assert len(answers) == 50
    assert 0 < len(summaries) < 25  # refreshed now and then, not after every answer
    budget = context_budget(CONTEXT)
    for request in answers:
        assert sum(safe_estimate(m["content"]) for m in request) <= budget  # within the budget
        assert request[-1]["content"].strip() == QUESTION.strip() or FACT in request[-1]["content"]
        assert "<think>" not in str(request)  # reasoning text is never re-sent
        # Coherent: the first message's fact is always there, itself or through the summary.
        assert any(FACT in m["content"] for m in request)
    assert api.get(f"/conversations/{conv}/summary").json()["content"].startswith(FACT)


def test_g05_the_answer_does_not_wait_for_the_summary(
    api: TestClient, model: SummarisingModel
) -> None:
    conv = conversation(api)
    for _ in range(4):
        send(api, conv, QUESTION)
    model.hold = threading.Event()  # the next summary request hangs until released
    try:
        for _ in range(4):
            send(api, conv, QUESTION, wait=False)  # answered while the summary is still running
        # The summary runs in the background: poll for its request, a busy runner may not
        # have sent it yet when the last answer returns.
        deadline = time.monotonic() + 5
        while not any(is_summary(c) for c in model.calls):
            assert time.monotonic() < deadline, "no summary request"
            time.sleep(0.01)
    finally:
        model.hold.set()
    api.app.state.generations.background.wait(10)  # type: ignore[attr-defined]


class BlockingSummary:
    """A summary request the engine is still reading: it ends only when closed (Stop/abort)."""

    def __init__(self, model: "SummarisingModel") -> None:
        self.model = model

    def __iter__(self) -> Iterator[str]:
        self.model.summary_started.set()
        if not self.model.summary_aborted.wait(10):
            yield "too late"
            return
        raise ConnectionError("closed")

    def abort(self) -> None:
        self.model.summary_aborted.set()


class StoppableSummaries(SummarisingModel):
    """The first summary request blocks until it is stopped; later ones are written at once."""

    def __init__(self) -> None:
        super().__init__()
        self.summary_started = threading.Event()
        self.summary_aborted = threading.Event()

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if messages[0]["content"] == SUMMARY_INSTRUCTION and not self.summary_aborted.is_set():
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            return BlockingSummary(self)  # type: ignore[return-value]
        return super().answer(provider, model_id, messages)


def test_g05_a_question_in_another_conversation_stops_the_summary_and_it_is_made_later(
    settings: Settings, db: Database
) -> None:
    """The engine has one slot: a summary being read (about 7,500 tokens, two minutes on four
    cores) would make a question in another conversation wait for a summary it does not need. It
    is stopped, nothing of it is kept, and it is made later (at the latest, first thing when its
    own conversation is asked again)."""
    model = StoppableSummaries()
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as api:
        conv = conversation(api)
        other = conversation(api)
        while not model.summary_started.is_set():
            send(api, conv, QUESTION, wait=False)
            model.summary_started.wait(0.5)
        began = time.monotonic()
        send(api, other, QUESTION, wait=False)
        assert model.summary_aborted.is_set()
        assert time.monotonic() - began < 5
        api.app.state.generations.background.wait(10)  # type: ignore[attr-defined]
        send(api, conv, QUESTION)  # its own conversation again: the summary is made first
        summary = api.get(f"/conversations/{conv}/summary").json()
        assert summary and FACT in summary["content"]
    assert len([c for c in model.calls if is_summary(c)]) == 2


def test_g05_a_long_summary_is_cut_at_the_cap(api: TestClient, model: SummarisingModel) -> None:
    model.summary = "The supplier list was checked and the invoices were matched. " * 200
    conv = conversation(api)
    for _ in range(8):  # past three quarters of the budget
        send(api, conv, QUESTION)
    summary = api.get(f"/conversations/{conv}/summary").json()
    assert summary is not None
    assert len(summary["content"]) <= SUMMARY_MAX_TOKENS * 3.5
    assert summary["content"].endswith(".")  # ends at a full sentence


def _without_background_summaries(monkeypatch: pytest.MonkeyPatch) -> None:
    """The background summary never gets its chance (the person always sends first)."""
    from aios_backend.apps.chat import service

    monkeypatch.setattr(service, "_refresh_later", lambda *args, **kwargs: None)


def test_g05_when_no_summary_was_made_the_conversation_is_summarised_before_the_answer(
    api: TestClient, model: SummarisingModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MVP 11.2 drops the oldest messages when they do not fit and no summary covers them. On the
    local engine that also changes the start of the prompt on every message, so all of it is read
    again each time. When the summary is due and was not made in the background, it is made
    first, then the question is answered with it: no message is left out uncovered."""
    _without_background_summaries(monkeypatch)
    conv = conversation(api)
    send(api, conv, f"{FACT} {QUESTION}")
    for _ in range(20):
        send(api, conv, QUESTION)
    kinds = ["summary" if is_summary(c) else "answer" for c in model.calls]
    first = kinds.index("summary")
    assert kinds[first + 1] == "answer"  # made first, then the question answered
    for call in model.calls:
        if not is_summary(call):  # coherent: the first fact is always there, never dropped
            assert any(FACT in m["content"] for m in call["messages"])


def test_g05_a_summary_too_long_for_the_model_reads_the_oldest_part_first(
    api: TestClient, model: SummarisingModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the part to summarise is bigger than the model can read at once, the summary reads
    the oldest messages and the rest waits for the next one, which also reads the earlier
    summary. Cutting the start instead loses what was said first and every earlier summary
    (seen on Windows: Light forgot the cat's name the person gave in the first message)."""
    _without_background_summaries(monkeypatch)
    model.summary = ""  # no summary made for a while: the part to summarise keeps growing
    conv = conversation(api)
    send(api, conv, f"{FACT} {QUESTION}")
    for _ in range(20):
        send(api, conv, QUESTION)
    model.summary = "The person sent supplier questions."  # does not repeat the fact
    model.calls.clear()
    send(api, conv, QUESTION)
    calls = [c["messages"] for c in model.calls if is_summary(c)]
    assert len(calls) >= 2  # more than the model can read at once: several rounds
    assert FACT in calls[0][1]["content"]  # the oldest message is read, not cut
    room = context_budget(CONTEXT)
    for later in calls[1:]:
        assert later[1]["content"].startswith("Earlier summary: The person sent")
    for call in calls:
        assert sum(safe_estimate(m["content"]) for m in call) <= room * 1.2


def test_g05_the_answer_is_shown_as_preparing_while_the_summary_is_made_first(
    api: TestClient, model: SummarisingModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person sees the answer start ("preparing") at once, under the id the answer keeps."""
    _without_background_summaries(monkeypatch)
    conv = conversation(api)
    send(api, conv, f"{FACT} {QUESTION}")
    model.hold = threading.Event()
    for _ in range(20):
        done: dict[str, Any] = {}
        worker = threading.Thread(
            target=lambda out=done: out.update(
                api.post(f"/conversations/{conv}/messages", json={"text": QUESTION}).json()
            )
        )
        worker.start()
        while worker.is_alive() and not any(is_summary(c) for c in model.calls):
            time.sleep(0.01)
        if any(is_summary(c) for c in model.calls):
            break
        worker.join(5)
    else:
        pytest.fail("no summary was due")
    try:
        shown = api.get(f"/conversations/{conv}/generation").json()
        assert shown["generating"] is True and shown["phase"] == "preparing"
    finally:
        model.hold.set()
    worker.join(10)
    assert done["assistant"]["id"] == shown["message_id"]


def test_g05_a_background_summary_already_running_is_waited_for_not_stopped(
    api: TestClient, model: SummarisingModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The summary being made in the background is the one the question needs: the question
    waits for it instead of stopping it and making it again."""
    conv = conversation(api)
    with monkeypatch.context() as m:
        _without_background_summaries(m)
        send(api, conv, f"{FACT} {QUESTION}")
        for _ in range(6):
            send(api, conv, QUESTION)
    model.hold = threading.Event()
    send(api, conv, QUESTION, wait=False)  # its background summary starts and holds
    deadline = time.monotonic() + 5
    while not any(is_summary(c) for c in model.calls):
        assert time.monotonic() < deadline, "no background summary"
        time.sleep(0.01)
    worker = threading.Thread(target=lambda: send(api, conv, QUESTION, wait=False))
    worker.start()
    time.sleep(0.3)
    model.hold.set()  # the background summary finishes
    worker.join(10)
    assert len([c for c in model.calls if is_summary(c)]) == 1  # made once, not stopped and redone
    assert any(FACT in m["content"] and m["role"] == "system" for m in model.calls[-1]["messages"])
