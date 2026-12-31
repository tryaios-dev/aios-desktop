"""G-05 / AC-07: summaries are refreshed in the background after an answer (MVP 11.2), are capped
in length, and a 100-message conversation keeps coherent context within the model's budget."""

import dataclasses
import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import linked_config
from aios_backend.apps.chat import repository as repo
from aios_backend.apps.chat import service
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
        if not messages[0]["content"].startswith(SUMMARY_INSTRUCTION):
            yield from super().answer(provider, model_id, messages)
            return
        thread = threading.current_thread().name
        self.calls.append(
            {"provider": provider, "model_id": model_id, "messages": messages, "thread": thread}
        )
        if self.hold is not None:
            assert self.hold.wait(10)
        for word in self.summary.split(" "):
            yield word + " "


def is_summary(call: dict[str, Any]) -> bool:
    """Masked for a linked model, the instruction may be followed by the note on placeholders."""
    return bool(call["messages"][0]["content"].startswith(SUMMARY_INSTRUCTION))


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


def send(api: TestClient, conv: str, text: str, wait: bool = True, allowed: bool = False) -> None:
    resp = api.post(f"/conversations/{conv}/messages", json={"text": text, "allowed": allowed})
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
        # Send until a summary is due; the answer that makes it due returns while it runs. Stop
        # there: the next question in this conversation waits for that summary (R3). After each
        # answer, wait for its background job to send the summary request or to end without one
        # (none was due); a busy runner may take a while to start it.
        background = api.app.state.generations.background  # type: ignore[attr-defined]
        check = threading.Event()
        check.set()  # join() then waits at most 0.1 s: True once the job has ended
        for _ in range(4):
            began = time.monotonic()
            send(api, conv, QUESTION, wait=False)
            assert time.monotonic() - began < 5  # the held summary would take 10 s
            deadline = time.monotonic() + 10
            while not any(is_summary(c) for c in model.calls):
                if background.join(conv, until=check):
                    break
                assert time.monotonic() < deadline, "the background job neither ended nor asked"
            if any(is_summary(c) for c in model.calls):
                break
        assert any(is_summary(c) for c in model.calls), "no summary request"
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
    for call in calls:  # with the safety margin (review: no request just over the limit)
        assert sum(safe_estimate(m["content"]) for m in call) <= room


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


def _background_summary_held(
    api: TestClient, model: SummarisingModel, conv: str, allowed: bool = False
) -> None:
    """Questions until the summary after an answer is due: it is then being made in the
    background (never before an answer: it is due only after the answer the job follows), and
    ``model.hold`` keeps it running."""
    model.hold = threading.Event()
    send(api, conv, f"{FACT} {QUESTION}", wait=False, allowed=allowed)
    for _ in range(20):
        if _summary_seen(model, 1.0):
            break
        send(api, conv, QUESTION, wait=False, allowed=allowed)
    else:
        pytest.fail("no summary was due")
    assert [c["thread"] for c in model.calls if is_summary(c)] == ["aios-summary"]


def _summary_seen(model: SummarisingModel, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not any(is_summary(c) for c in model.calls):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _preparing(api: TestClient, conv: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while True:
        shown: dict[str, Any] = api.get(f"/conversations/{conv}/generation").json()
        if shown["generating"]:
            return shown
        assert time.monotonic() < deadline, "the answer never started"
        time.sleep(0.01)


def test_g05_a_background_summary_already_running_is_waited_for_not_stopped(
    api: TestClient, model: SummarisingModel
) -> None:
    """The summary being made in the background is the one the question needs: the question
    waits for it instead of stopping it and making it again."""
    conv = conversation(api)
    _background_summary_held(api, model, conv)
    background = api.app.state.generations.background  # type: ignore[attr-defined]
    worker = threading.Thread(target=lambda: send(api, conv, QUESTION, wait=False))
    worker.start()
    assert _preparing(api, conv)["phase"] == "preparing"  # the question is waiting for it
    at_once = threading.Event()
    at_once.set()
    assert background.join(conv, until=at_once) is False  # still being made while it waits
    model.hold.set()  # the background summary finishes
    worker.join(10)
    assert len([c for c in model.calls if is_summary(c)]) == 1  # made once, not stopped and redone
    assert any(FACT in m["content"] and m["role"] == "system" for m in model.calls[-1]["messages"])


# ------------------------------------------------------------------ Stop while the summary is made
def _due(api: TestClient, db: Database, conv: str) -> bool:
    """The summary would be made before the next answer."""
    answers = api.app.state.answers  # type: ignore[attr-defined]
    with db.session() as session:
        row = repo.get_conversation(session, conv)
        assert row is not None
        info = answers.model(row.current_provider, row.model_id)
        return service._summary_due(session, answers, info, row) is not None


def _until_due(api: TestClient, db: Database, conv: str) -> None:
    send(api, conv, f"{FACT} {QUESTION}")
    for _ in range(20):
        if _due(api, db, conv):
            return
        send(api, conv, QUESTION)
    pytest.fail("no summary was due")


ASK = {
    "send": ("messages", {"text": QUESTION}),
    "stream_send": ("messages/stream", {"text": QUESTION}),
    "regenerate": ("regenerate", {}),
    "stream_regenerate": ("regenerate/stream", {}),
}


def _answer_of(response: Any, path: str) -> dict[str, Any]:
    """The answer a request returned, from its JSON or from the stream's last frame."""
    if not path.endswith("stream"):
        return dict(response.json()["assistant"])
    events = [block for block in response.text.strip().split("\n\n") if block]
    last = dict(line.split(": ", 1) for line in events[-1].splitlines())
    assert last["event"] == "done", response.text
    return dict(json.loads(last["data"])["assistant"])


@pytest.mark.parametrize("caller", list(ASK))
def test_g05_stop_while_the_summary_is_made_first_ends_it_and_asks_nothing(
    settings: Settings, db: Database, monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    """In a long conversation the summary is made before the answer ("preparing"). Stop then
    closes the summary request at once, keeps nothing of it and sends no answer request. A new
    question is kept with an empty answer marked stopped; asked again, the earlier answer stays.
    The next question is answered as usual. Found in review: Stop waited 10 s, answered
    "stop_timeout", and the answer was written anyway."""
    _without_background_summaries(monkeypatch)
    model = StoppableSummaries()
    model.summary_aborted.set()  # nothing held while the conversation grows
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as api:
        conv = conversation(api)
        _until_due(api, db, conv)
        before = api.get(f"/conversations/{conv}/messages").json()
        model.summary_aborted.clear()  # the next summary request is held until it is closed
        asked = [c for c in model.calls if not is_summary(c)]

        path, body = ASK[caller]
        out: dict[str, Any] = {}
        worker = threading.Thread(
            target=lambda: out.update(r=api.post(f"/conversations/{conv}/{path}", json=body))
        )
        worker.start()
        assert model.summary_started.wait(5)
        shown = _preparing(api, conv)
        assert shown["phase"] == "preparing"

        began = time.monotonic()
        stopped = api.post(f"/conversations/{conv}/stop")
        assert stopped.status_code == 200, stopped.text
        assert time.monotonic() - began < 3
        assert model.summary_aborted.is_set()  # the summary request was closed
        worker.join(5)
        assert out["r"].status_code == 200, out["r"].text
        answer = _answer_of(out["r"], path)
        assert answer["id"] == stopped.json()["id"] == shown["message_id"]

        after = api.get(f"/conversations/{conv}/messages").json()
        if caller.endswith("send"):
            assert stopped.json()["status"] == "stopped" and stopped.json()["content"] == ""
            assert [m["content"] for m in after[-2:]] == [QUESTION.strip(), ""]
            assert after[-1]["status"] == "stopped"
        else:  # asked again: the earlier answer stays as it was
            assert stopped.json()["content"] == before[-1]["content"] == "Noted."
            assert after == before
        assert [c for c in model.calls if not is_summary(c)] == asked  # no answer request
        assert api.get(f"/conversations/{conv}/summary").json() is None  # nothing kept
        assert api.get(f"/conversations/{conv}/generation").json()["generating"] is False

        send(api, conv, QUESTION)  # the next question works as usual, with its summary
        assert api.get(f"/conversations/{conv}/messages").json()[-1]["status"] == "complete"
        assert FACT in api.get(f"/conversations/{conv}/summary").json()["content"]


def test_g05_stop_while_waiting_for_the_background_summary(
    api: TestClient, model: SummarisingModel
) -> None:
    """A question waits for its conversation's summary being made in the background. Stop then
    works too: the summary is stopped and the question gets no answer request."""
    conv = conversation(api)
    _background_summary_held(api, model, conv)
    asked = len([c for c in model.calls if not is_summary(c)])
    out: dict[str, Any] = {}
    worker = threading.Thread(
        target=lambda: out.update(
            r=api.post(f"/conversations/{conv}/messages", json={"text": QUESTION})
        )
    )
    worker.start()
    assert _preparing(api, conv)["phase"] == "preparing"
    began = time.monotonic()
    stopped = api.post(f"/conversations/{conv}/stop")
    assert stopped.status_code == 200, stopped.text
    assert time.monotonic() - began < 3
    assert stopped.json()["status"] == "stopped" and stopped.json()["content"] == ""
    worker.join(5)
    assert out["r"].status_code == 200
    model.hold.set()  # the engine request ends; what it wrote is not kept
    api.app.state.generations.background.wait(10)  # type: ignore[attr-defined]
    assert len([c for c in model.calls if not is_summary(c)]) == asked
    assert api.get(f"/conversations/{conv}/summary").json() is None


def test_g05_a_linked_model_question_does_not_hold_up_its_background_summary(
    settings: Settings, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A question to a linked cloud model records its Allow once first. Found in review: that
    write was still pending while the question waited for the background summary, so the
    summary could not store itself: the question stalled for about 30 s and the summary was
    made twice. It is saved before the wait."""
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    model = SummarisingModel()
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as api:
        api.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
        api.app.state.resource_models = None  # type: ignore[attr-defined]
        api.post("/resources/claude/link", json={"api_key": "sk-ant-" + "a" * 32})
        conv = conversation(api)
        moved = api.post(
            f"/conversations/{conv}/provider",
            json={"to": "resource", "resource_id": "claude", "confirmed": True},
        )
        assert moved.status_code == 200, moved.text
        _background_summary_held(api, model, conv, allowed=True)
        began = time.monotonic()
        worker = threading.Thread(target=lambda: send(api, conv, QUESTION, allowed=True))
        worker.start()
        _preparing(api, conv)
        time.sleep(0.3)
        model.hold.set()  # the background summary finishes and stores itself
        worker.join(30)
        assert time.monotonic() - began < 5
        assert len([c for c in model.calls if is_summary(c)]) == 1  # made once
        api.app.state.generations.background.wait(10)  # type: ignore[attr-defined]


# ------------------------------------------------------------------ several rounds
class Rounds(SummarisingModel):
    """Each summary request is answered "Round N."; ``held`` keeps round N waiting until
    released or stopped."""

    def __init__(self) -> None:
        super().__init__()
        self.rounds = 0
        self.held: int | None = None
        self.reached = threading.Event()
        self.release = threading.Event()

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if not messages[0]["content"].startswith(SUMMARY_INSTRUCTION):
            yield from super().answer(provider, model_id, messages)
            return
        self.rounds += 1
        self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
        if self.held is None:
            return  # no summary yet: the part to summarise keeps growing
        if self.rounds == self.held:
            self.reached.set()
            assert self.release.wait(10)
        yield f"Round {self.rounds}."


def test_g05_a_question_elsewhere_is_answered_while_a_later_round_is_made(
    settings: Settings, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in review: each round was stored without being saved, so the database stayed
    locked while the next round was written. A question in another conversation then failed
    after about 30 s instead of stopping the summary. Each round is saved at once."""
    model = Rounds()
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as api:
        conv = conversation(api)
        with monkeypatch.context() as m:
            _without_background_summaries(m)
            send(api, conv, f"{FACT} {QUESTION}")
            for _ in range(20):  # summaries are due but none is made: rounds pile up
                send(api, conv, QUESTION)
        other = conversation(api)
        model.calls.clear()
        model.rounds, model.held = 0, 2
        generations = api.app.state.generations  # type: ignore[attr-defined]
        info = model.model("local", None)
        assert info is not None
        service._refresh_later(db.session, model, generations, conv, info)
        assert model.reached.wait(5)  # round one is stored, round two is being written

        began = time.monotonic()
        answered = api.post(f"/conversations/{other}/messages", json={"text": QUESTION})
        assert answered.status_code == 200, answered.text
        assert time.monotonic() - began < 5
        model.release.set()
        generations.background.wait(10)
        assert model.rounds == 2  # round two gave way and nothing after it was asked
        assert api.get(f"/conversations/{conv}/summary").json()["content"] == "Round 1."


def test_g05_a_summary_request_is_never_sent_twice_in_one_refresh(
    settings: Settings, db: Database, model: SummarisingModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in review: a conversation with an earlier local answer written from documents,
    then moved to the company model. The summary the company model made was put aside because
    its part held that answer, though it never read it, so the same summary was asked for
    again, eight times. It is kept, and a round that would repeat a request is never sent."""
    _without_background_summaries(monkeypatch)
    company = dataclasses.replace(
        settings,
        company_ai=True,
        company_base_url="https://ai.example.internal/v1",
        company_model_name="company-70b",
    )
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(company, db, model), client=LOOPBACK, headers=headers) as api:
        _ask_on_company(api, db, model)


def _ask_on_company(api: TestClient, db: Database, model: SummarisingModel) -> None:
    conv = conversation(api)
    send(api, conv, f"{FACT} {QUESTION}")
    with db.session() as session:
        first = [m for m in repo.messages(session, conv) if m.role == "assistant"][0]
        first.knowledge = json.dumps({"used": True})  # written from documents, on this computer
        row = repo.get_conversation(session, conv)
        assert row is not None
        row.current_provider = "company"
        session.commit()
    for _ in range(12):
        send(api, conv, QUESTION)
    requests = [json.dumps(c["messages"]) for c in model.calls if is_summary(c)]
    assert requests, "no summary was due"
    assert len(requests) == len(set(requests))  # never the same request twice
    with db.session() as session:
        row = repo.get_conversation(session, conv)
        assert row is not None
        info = model.model("company", None)
        assert info is not None
        summary, _ = service._after_summary(session, row, list(repo.messages(session, conv)), False)
        assert summary is not None and summary.provider == "company"  # kept, not put aside
