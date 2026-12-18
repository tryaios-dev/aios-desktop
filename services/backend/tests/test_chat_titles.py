"""Conversation titles: a short topic instead of the first message (plan of 3 December 2026).

A rule-based title at once; after the first answer, the local model writes a 3 to 6 word topic in
the background, only when it is already running; a title the person typed is never replaced."""

import logging
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend.apps.chat import titles
from aios_backend.config import Settings
from aios_backend.main import create_app
from db.models import Conversation
from db.session import Database


class TitleAnswers(FakeAnswers):
    """The fake model, with a local model that is loaded (or not) and a reply for title requests."""

    def __init__(
        self, loaded: str | None = "local-model", title: str = "Budget plan for 2026"
    ) -> None:
        super().__init__()
        self.loaded = loaded
        self.title = title

    def loaded_local(self) -> str | None:
        return self.loaded

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if is_title(messages):
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            yield self.title
            return
        yield from super().answer(provider, model_id, messages)

    def title_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if is_title(c["messages"])]

    def answer_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if not is_title(c["messages"])]


def is_title(messages: list[dict[str, str]]) -> bool:
    """A title request, either shape: the instruction first (a conversation the local engine has
    not just read), or the conversation followed by the instruction (one it has)."""
    return bool(messages) and (
        messages[0]["content"] == titles.TITLE_INSTRUCTION
        or messages[-1]["content"] == titles.FOLLOW_UP_INSTRUCTION
    )


@pytest.fixture
def model() -> TitleAnswers:
    return TitleAnswers()


@pytest.fixture
def app_client(settings: Settings, db: Database, model: TitleAnswers) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c


def conversation(client: TestClient) -> dict:
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    return client.post(f"/projects/{project['id']}/conversations", json={}).json()


def send(client: TestClient, conv: dict, text: str) -> None:
    resp = client.post(f"/conversations/{conv['id']}/messages", json={"text": text})
    assert resp.status_code == 200, resp.text
    client.app.state.generations.background.wait(10)  # type: ignore[attr-defined]


def title_of(client: TestClient, conv: dict) -> str:
    convs = client.get(f"/projects/{conv['project_id']}/conversations").json()
    return next(c["title"] for c in convs if c["id"] == conv["id"])


# ------------------------------------------------------------------ the title at once (rules)
@pytest.mark.parametrize(
    ("first", "expected"),
    [
        ("hi how are you", "hi how are you"),  # nothing left after the greeting: kept as typed
        ("Hi my name is John. And I am working on the budget plan", "Working on the budget plan"),
        ("Hello! Can you summarise this report for me?", "Summarise this report"),
        ("Draft a welcome note for a new starter", "Draft a welcome note for a new starter"),
        ("Assalam o alaikum, mujhe budget plan samjhao", "Mujhe budget plan samjhao"),
    ],
)
def test_the_title_at_once_drops_greetings_and_names(first: str, expected: str) -> None:
    title = titles.rule_title(first)
    assert title == expected
    assert "John" not in title


def test_the_title_at_once_keeps_the_whole_question() -> None:
    """Found in testing: the hover showed "What is the monthly fee in the Northwind servic", the
    question cut at 48 characters. The list fades a long title out; the hover shows all of it."""
    question = "What is the monthly fee in the Northwind service contract?"
    assert titles.rule_title(question) == question.rstrip("?")


def test_the_title_at_once_is_at_most_120_characters() -> None:
    title = titles.rule_title("Please explain " + "very " * 40 + "long things")
    assert len(title) <= 120 and not title.endswith(" ")


# ------------------------------------------------------------------ the model's title
def test_the_local_model_titles_the_conversation_after_the_first_answer(
    app_client: TestClient, model: TitleAnswers
) -> None:
    conv = conversation(app_client)
    send(app_client, conv, "Hi! Can you help me plan the budget for next year?")
    assert title_of(app_client, conv) == "Budget plan for 2026"
    [call] = model.title_calls()
    assert call["provider"] == "local" and call["model_id"] == "local-model"
    # the first message and the first answer, nothing else
    asked = call["messages"][1]["content"]
    assert "plan the budget" in asked and "A local answer." in asked


def test_the_title_continues_the_conversation_the_engine_has_just_read(
    settings: Settings, db: Database
) -> None:
    """When the answer came from the loaded local model, the title request is that request as
    sent, the answer, and the instruction: the engine continues from the conversation it has in
    memory instead of reading a new prompt (measured on the Light model: 0.96 s instead of 7.1 s,
    37 tokens read instead of 388)."""
    model = TitleAnswers(loaded=None)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        conv = conversation(client)
        model.loaded = conv_model(client, conv)  # the model this conversation answers with
        send(client, conv, "Hi! Can you help me plan the budget for next year?")
        assert title_of(client, conv) == "Budget plan for 2026"
    [asked] = model.answer_calls()
    [call] = model.title_calls()
    assert call["model_id"] == asked["model_id"]
    assert call["messages"] == [
        *asked["messages"],
        {"role": "assistant", "content": "A local answer."},
        {"role": "user", "content": titles.FOLLOW_UP_INSTRUCTION},
    ]


def conv_model(client: TestClient, conv: dict) -> str:
    """The model id the conversation's answers use (the app's default local model)."""
    model_id = client.get("/settings").json().get("default_model_id")
    with client.app.state.db.session() as session:  # type: ignore[attr-defined]
        row = session.get(Conversation, conv["id"])
        assert row is not None
        return str(row.model_id or model_id or "qwen3-8b-q4km")


def test_the_title_is_made_once(app_client: TestClient, model: TitleAnswers) -> None:
    conv = conversation(app_client)
    send(app_client, conv, "Help me plan the budget")
    send(app_client, conv, "And the travel costs?")
    assert len(model.title_calls()) == 1
    assert title_of(app_client, conv) == "Budget plan for 2026"


@pytest.mark.parametrize("model", [TitleAnswers(loaded=None)], indirect=False)
def test_no_model_is_loaded_only_for_a_title(app_client: TestClient, model: TitleAnswers) -> None:
    conv = conversation(app_client)
    send(app_client, conv, "Hello, can you explain the travel policy?")
    assert model.title_calls() == []
    assert title_of(app_client, conv) == "Explain the travel policy"


def test_a_title_is_asked_only_of_the_local_model(
    settings: Settings, db: Database, model: TitleAnswers
) -> None:
    """A conversation on a company or cloud model: the title request never goes there."""
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        conv = conversation(client)
        with db.session() as session:
            row = session.get(Conversation, conv["id"])
            assert row is not None
            row.current_provider = "company"
            session.commit()
        client.post(f"/conversations/{conv['id']}/messages", json={"text": "Plan the budget"})
        client.app.state.generations.background.wait(10)  # type: ignore[attr-defined]
    assert {c["provider"] for c in model.title_calls()} <= {"local"}


@pytest.mark.parametrize(
    "reply",
    [
        '"Title: Budget plan for 2026."',
        "**Budget plan for 2026** 🎯",
        "Budget plan for 2026\nMore",
        "Thinking: Budget plan for 2026",  # found in the app
    ],
)
def test_the_answer_is_cleaned(reply: str) -> None:
    assert titles.clean(reply) == "Budget plan for 2026"


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "   ",
        '""',
        "...",
        "x" * 200,
        # found in the app (10 December 2026): the small model repeated the instruction's words
        "Conversation Title",
        "conversation",
        "Title",
        "New conversation",
        "Chat",
        "Untitled",
    ],
)
def test_an_odd_answer_is_not_used(reply: str) -> None:
    assert titles.clean(reply) is None


def test_an_odd_answer_keeps_the_title_at_once(settings: Settings, db: Database) -> None:
    model = TitleAnswers(title="...")
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        conv = conversation(client)
        send(client, conv, "Hi, explain the travel policy")
        assert title_of(client, conv) == "Explain the travel policy"


class SlowTitle(TitleAnswers):
    """The first title is still being written when the person sends again: it ends only when
    it is stopped. Later titles come at once."""

    def __init__(self) -> None:
        super().__init__()
        self.title_started = threading.Event()
        self.aborted = threading.Event()

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if is_title(messages) and not self.aborted.is_set():
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            return Blocking(self)
        return super().answer(provider, model_id, messages)


class Blocking:
    """An engine request that writes nothing until it is closed (``Streamed.abort``)."""

    def __init__(self, model: SlowTitle) -> None:
        self.model = model

    def __iter__(self) -> Iterator[str]:
        self.model.title_started.set()
        if not self.model.aborted.wait(10):
            yield "Too late"
            return
        raise ConnectionError("closed")

    def abort(self) -> None:
        self.model.aborted.set()


def test_sending_a_message_stops_the_title_being_written(settings: Settings, db: Database) -> None:
    """The engine has one slot: a title being written would make the next message wait for it
    (measured: 2.0 s became 8.1 s). Sending stops the title; it is asked again after the answer."""
    model = SlowTitle()
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        conv = conversation(client)
        url = f"/conversations/{conv['id']}/messages"
        assert client.post(url, json={"text": "Help me plan the budget"}).status_code == 200
        assert model.title_started.wait(5)
        began = time.monotonic()
        assert client.post(url, json={"text": "And the travel costs?"}).status_code == 200
        assert model.aborted.is_set()
        assert time.monotonic() - began < 5  # did not wait for the title
        client.app.state.generations.background.wait(10)  # type: ignore[attr-defined]
        assert title_of(client, conv) == "Budget plan for 2026"  # made after the second answer
    assert len(model.title_calls()) == 2


def test_no_title_is_started_while_the_person_is_asking(settings: Settings, db: Database) -> None:
    """The person sent again before the title job began: it does not start (tried later)."""
    model = TitleAnswers(loaded=None)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        generations = client.app.state.generations  # type: ignore[attr-defined]
        conv = conversation(client)
        send(client, conv, "Help me plan the budget")  # no model loaded yet: no title
        model.loaded = "local-model"
        held = generations.begin("other", "m", "local")  # an answer being written
        try:
            from aios_backend.apps.chat import service

            service._title_later(client.app.state.db.session, model, generations, conv["id"])  # type: ignore[attr-defined]
            generations.background.wait(5)
        finally:
            generations.end(held)
        assert model.title_calls() == []
        service._title_later(client.app.state.db.session, model, generations, conv["id"])  # type: ignore[attr-defined]
        generations.background.wait(5)
    assert len(model.title_calls()) == 1  # once nothing else is being written


# ------------------------------------------------------------------ the person's title
def test_a_title_the_person_typed_is_never_replaced(
    app_client: TestClient, model: TitleAnswers
) -> None:
    conv = conversation(app_client)
    app_client.patch(f"/conversations/{conv['id']}", json={"title": "My own name"})
    send(app_client, conv, "Help me plan the budget")
    assert title_of(app_client, conv) == "My own name"
    assert model.title_calls() == []


def test_a_title_given_when_created_is_kept(app_client: TestClient, model: TitleAnswers) -> None:
    project = app_client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = app_client.post(
        f"/projects/{project['id']}/conversations", json={"title": "Quarterly review"}
    ).json()
    send(app_client, conv, "Help me plan the budget")
    assert title_of(app_client, conv) == "Quarterly review"
    assert model.title_calls() == []


def test_after_three_answers_no_more_tries(settings: Settings, db: Database) -> None:
    model = TitleAnswers(loaded=None)
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        conv = conversation(client)
        for text in ("one question", "two", "three", "four"):
            send(client, conv, text)
        model.loaded = "local-model"  # loaded only now: too late, the title stays
        send(client, conv, "five")
    assert model.title_calls() == []


# ------------------------------------------------------------------ privacy
def test_logs_hold_no_title(
    app_client: TestClient, model: TitleAnswers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    conv = conversation(app_client)
    send(app_client, conv, "Help me plan the budget")
    assert title_of(app_client, conv) == "Budget plan for 2026"
    assert "title_made" in caplog.text
    assert "Budget plan" not in caplog.text and "plan the budget" not in caplog.text
