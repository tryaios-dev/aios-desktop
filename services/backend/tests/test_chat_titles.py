"""Conversation titles: a short topic instead of the first message (plan of 3 December 2026).

A rule-based title at once; after the first answer, the local model writes a 3 to 6 word topic in
the background, only when it is already running; a title the person typed is never replaced."""

import logging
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
        if messages and messages[0]["content"] == titles.TITLE_INSTRUCTION:
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            yield self.title
            return
        yield from super().answer(provider, model_id, messages)

    def title_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["messages"][0]["content"] == titles.TITLE_INSTRUCTION]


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
