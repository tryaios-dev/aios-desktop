# ruff: noqa: F811  (fixtures imported from another test file are used as parameters)
"""Answers from documents keep their mark: in a copy of the project, when a later answer may repeat
one, in a summary, when a document is removed, and when a question is asked again."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import FakeAnswers
from tests.test_security_levels import (  # noqa: F401  (fixtures)
    add,
    app_client,
    conversation,
    history_for,
    model,
    move,
    no_floor,
    set_collection,
    set_doc,
)

from aios_backend.apps.chat import service as chat_service
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.providers import ProviderRefused
from db import migrate
from db.models import Conversation, Message, MessageSource, Project
from db.session import Database

ELSEWHERE = ["resource", "company"]


def say(
    client: TestClient, conv: str, words: str, model: FakeAnswers, answer: str, **extra
) -> dict:  # type: ignore[type-arg, no-untyped-def]
    model.text = answer
    resp = client.post(f"/conversations/{conv}/messages", json={"text": words, **extra})
    assert resp.status_code == 200, resp.text
    return resp.json()["assistant"]  # type: ignore[no-any-return]


@pytest.fixture
def doc(app_client: TestClient, tmp_path: Path) -> str:
    add(app_client, tmp_path, "other.txt", "Something else.", "Board")
    made = add(app_client, tmp_path, "contract.txt", "The contract ends on 31 March.", "Board")
    set_collection(app_client, "Board", "confidential")
    return made


@pytest.fixture
def conv(app_client: TestClient, doc: str, model: FakeAnswers, db: Database) -> str:
    """A conversation of a Sensitive project with an answer from the document."""
    made = conversation(app_client, "restricted")
    answer = say(app_client, made, "When does it end?", model, "zzdirect", knowledge_ids=[doc])
    with db.session() as s:  # a passage it was written from, as Auto stores them
        s.add(MessageSource(message_id=answer["id"], doc_id=doc, n=1, page=1, place="", text="x"))
        s.commit()
    return made


def the_copy(client: TestClient, db: Database, conv: str) -> str:
    with db.session() as s:
        project = s.get_one(Conversation, conv).project_id
    out = client.post(f"/projects/{project}/reclassify", json={"to": "internal"}).json()
    assert out["reviewed_copy"] is True
    listed = client.get(f"/projects/{out['project']['id']}/conversations").json()
    return str(listed[0]["id"])


@pytest.mark.parametrize("to", ELSEWHERE)
def test_a_copy_of_the_project_keeps_the_marks_and_the_sources(
    app_client: TestClient,
    conv: str,
    doc: str,
    model: FakeAnswers,
    db: Database,
    to: str,
) -> None:
    copy = the_copy(app_client, db, conv)
    answer = app_client.get(f"/conversations/{copy}/messages").json()[1]
    original = app_client.get(f"/conversations/{conv}/messages").json()[1]
    assert answer["knowledge"]["level"] == "confidential"
    assert original["sources"]
    assert [s["doc_id"] for s in answer["sources"]] == [s["doc_id"] for s in original["sources"]]
    move(db, copy, to)
    assert "zzdirect" not in history_for(db, model, copy)
    # Raised later, the copy's answer is raised too.
    set_doc(app_client, doc, "top_secret")
    answer = app_client.get(f"/conversations/{copy}/messages").json()[1]
    assert answer["knowledge"]["level"] == "top_secret"


@pytest.mark.parametrize("to", ELSEWHERE)
def test_an_answer_that_may_repeat_a_marked_one_stays_with_it(
    app_client: TestClient,
    conv: str,
    doc: str,
    model: FakeAnswers,
    db: Database,
    to: str,
) -> None:
    again = say(app_client, conv, "Say that again, shorter", model, "zzrepeat")
    assert again["knowledge"]["level"] == "confidential" and not again["knowledge"]["used"]
    third = say(app_client, conv, "And once more", model, "zzthird")
    move(db, conv, to)
    history = history_for(db, model, conv)
    assert "zzrepeat" not in history and "zzthird" not in history
    # The person may add it where its level allows, until its document is raised.
    adding = f"/conversations/{conv}/messages/{third['id']}/added"
    added = app_client.put(adding, json={"added": True})
    assert added.status_code == (200 if to == "company" else 409)
    if to == "company":
        assert "zzthird" in history_for(db, model, conv)
        set_doc(app_client, doc, "top_secret")
        assert "zzthird" not in history_for(db, model, conv)


def test_an_answer_with_nothing_marked_before_it_has_no_mark(
    app_client: TestClient,
    model: FakeAnswers,
    doc: str,
) -> None:
    conv = conversation(app_client)
    say(app_client, conv, "Hello", model, "Hi.")
    assert say(app_client, conv, "And again", model, "Hi.")["knowledge"] is None


def test_an_answer_cut_off_has_its_mark_already(
    app_client: TestClient,
    conv: str,
    db: Database,
    model: FakeAnswers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    during: list[str | None] = []
    write = FakeAnswers.answer

    def answer(
        self: FakeAnswers, provider: str, model_id: str, messages: list[dict[str, str]]
    ) -> Iterator[str]:
        with db.session() as s:
            rows = select(Message).where(Message.conversation_id == conv).order_by(Message.position)
            during.append(s.scalars(rows).all()[-1].knowledge)
        yield from write(self, provider, model_id, messages)

    monkeypatch.setattr(FakeAnswers, "answer", answer)
    say(app_client, conv, "Say that again", model, "zzrepeat")
    assert during and json.loads(during[0] or "{}")["level"] == "confidential"


def test_asked_again_and_refused_the_old_answer_comes_back_with_its_mark(
    app_client: TestClient,
    conv: str,
    db: Database,
    model: FakeAnswers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    move(db, conv, "company")

    def refuse(*_: object) -> Iterator[str]:
        raise ProviderRefused("resource_no_credit")
        yield ""

    with monkeypatch.context() as m:
        m.setattr(FakeAnswers, "answer", refuse)
        app_client.post(f"/conversations/{conv}/regenerate", json={})
    listed = app_client.get(f"/conversations/{conv}/messages").json()
    assert listed[-1]["content"] == "zzdirect"
    assert "zzdirect" not in history_for(db, model, conv)


def test_removing_a_raised_document_leaves_its_answers_at_the_raised_level(
    app_client: TestClient,
    conv: str,
    doc: str,
) -> None:
    set_doc(app_client, doc, "top_secret")
    assert app_client.delete(f"/knowledge/{doc}").status_code == 204
    answer = app_client.get(f"/conversations/{conv}/messages").json()[1]
    assert answer["knowledge"]["level"] == "top_secret"


@pytest.mark.parametrize("known", [True, False])
def test_a_summary_made_elsewhere_stays_once_an_answer_it_read_must(
    app_client: TestClient,
    conv: str,
    doc: str,
    model: FakeAnswers,
    db: Database,
    known: bool,
) -> None:
    move(db, conv, "company")
    answer = app_client.get(f"/conversations/{conv}/messages").json()[1]
    adding = f"/conversations/{conv}/messages/{answer['id']}/added"
    assert app_client.put(adding, json={"added": True}).status_code == 200
    model.text = "zzsummary"
    with db.session() as s:
        row = s.get_one(Conversation, conv)
        earlier, older = chat_service._after_summary(
            s, row, list(chat_service.repo.messages(s, conv)), "company"
        )
        info = ModelInfo("m", 8000, "test")
        made = chat_service._summarise(s, model, info, row, earlier, older)
        assert made is not None
        if not known:  # one from before this version
            made.read_answers = None
        s.commit()
    assert "zzsummary" in history_for(db, model, conv)
    set_doc(app_client, doc, "top_secret")
    history = history_for(db, model, conv)
    assert "zzsummary" not in history and "zzdirect" not in history


@pytest.mark.parametrize("original_deleted", [False, True])
def test_marks_lost_before_this_version_are_put_back(
    app_client: TestClient,
    conv: str,
    db: Database,
    model: FakeAnswers,
    original_deleted: bool,
) -> None:
    copy = the_copy(app_client, db, conv)
    with db.session() as s:  # as the version before left them
        messages = select(Message.id).where(Message.conversation_id == copy)
        for source in s.scalars(
            select(MessageSource).where(MessageSource.message_id.in_(messages))
        ):
            s.delete(source)
        for m in s.scalars(select(Message).where(Message.conversation_id == copy)):
            m.knowledge = None
        if original_deleted:
            s.delete(s.get_one(Project, s.get_one(Conversation, conv).project_id))
        s.commit()
    migrate.downgrade(db, "0035")
    migrate.upgrade(db)
    for made in [copy] if original_deleted else [conv, copy]:
        move(db, made, "company")
        assert "zz" not in history_for(db, model, made)
        listed = app_client.get(f"/conversations/{made}/messages").json()
        answers = [m for m in listed if m["role"] == "assistant"]
        expected = "secret" if original_deleted else "confidential"
        assert [m["knowledge"]["level"] for m in answers] == [expected]
    if not original_deleted:
        assert answers[0]["sources"]


def test_answers_that_may_repeat_a_marked_one_get_the_mark_on_update(
    app_client: TestClient, conv: str, doc: str, db: Database, model: FakeAnswers
) -> None:
    again = say(app_client, conv, "Say that again", model, "zzrepeat")
    with db.session() as s:  # as the version before left it
        s.get_one(Message, again["id"]).knowledge = None
        s.commit()
    migrate.downgrade(db, "0035")
    migrate.upgrade(db)
    answer = app_client.get(f"/conversations/{conv}/messages").json()[-1]
    assert answer["knowledge"]["level"] == "confidential"
    assert answer["knowledge"]["seen_docs"] == [doc]
    move(db, conv, "company")
    assert "zz" not in history_for(db, model, conv)
