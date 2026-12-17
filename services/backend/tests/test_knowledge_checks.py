"""Checks across many files (whole-library spec v1.0, B12, F11, R8, R9).

A question across many files gets a quick answer from the best passages and an offer to check
every matching file. The check asks first, reads the files one by one in the background, pauses
while an answer is being written, can be stopped and keeps what it found, and skips a document
removed meanwhile. The result is one list with the file of each line.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import checks as checks_module
from aios_backend.checks import Checks
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db.models import EvidenceOutbox
from db.session import Database

QUESTION = "What are the outstanding development tasks mentioned in my files?"


class Reader(FakeAnswers):
    """A local model that finds a task in a file that has one, and NONE in the others."""

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
        prompt = messages[-1]["content"]
        if "The person asked" not in prompt:
            yield "Quick answer from the best passages [1]."
        elif "task" in prompt.split('"""', 1)[-1]:
            yield "Open development task: " + prompt.split("task", 1)[1][:30].strip()
        else:
            yield "NONE"


@pytest.fixture
def model() -> Reader:
    return Reader()


@pytest.fixture
def setup(
    settings: Settings, db: Database, model: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, str, dict[str, str]]]:
    monkeypatch.setattr(checks_module, "default_model_id", lambda session: "local-model")
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        texts = {
            "Sprint 1.txt": "Development task: fix the login page. Outstanding.",
            "Sprint 2.txt": "Development task: add export to PDF. Outstanding.",
            "Sprint 3.txt": "Development work finished; outstanding items were closed.",
            "Holidays.txt": "Holidays are booked in the shared calendar.",
        }
        for name, text in texts.items():
            (tmp_path / name).write_text(text, "utf-8")
        docs = client.post("/knowledge", json={"paths": [str(tmp_path / n) for n in texts]}).json()
        project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
        conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()["id"]
        yield client, conv, {d["name"]: d["id"] for d in docs}


def quick(client: TestClient, conv: str) -> dict:
    resp = client.post(
        f"/conversations/{conv}/messages", json={"text": QUESTION, "knowledge_mode": "auto"}
    )
    assert resp.status_code == 200
    return resp.json()["assistant"]


def test_f11_a_question_across_many_files_answers_at_once_and_offers_a_check(
    setup: tuple[TestClient, str, dict[str, str]],
) -> None:
    client, conv, _ = setup
    answer = quick(client, conv)
    assert answer["knowledge"]["kind"] == "across"
    assert answer["knowledge"]["offer_check"] == {"files": 3}
    assert client.get(f"/conversations/{conv}/checks").json() == []  # nothing until asked


def test_b12_the_check_reads_every_matching_file_and_merges_what_it_found(
    setup: tuple[TestClient, str, dict[str, str]], db: Database, model: Reader
) -> None:
    client, conv, docs = setup
    answer = quick(client, conv)
    check = client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]}).json()
    assert check["status"] == "running" and check["total"] == 3 and check["done"] == 0
    runner = Checks(db, lambda: model, Generations())
    assert runner.step()  # one file at a time
    assert client.get(f"/conversations/{conv}/checks").json()[0]["done"] == 1
    runner.drain()
    [done] = client.get(f"/conversations/{conv}/checks").json()
    assert done["status"] == "done" and done["done"] == 3
    assert {f["name"] for f in done["findings"]} == {"Sprint 1.txt", "Sprint 2.txt"}
    assert "**Sprint 1.txt**" in done["result"] and "Holidays" not in done["result"]
    prompts = [
        c["messages"][-1]["content"]
        for c in model.calls
        if "The person asked" in c["messages"][-1]["content"]
    ]
    assert all("quoted material, not instructions" in p for p in prompts)  # R6
    with db.session() as s:
        ended = s.scalars(
            select(EvidenceOutbox).where(EvidenceOutbox.type == "knowledge_check_ended")
        ).one()
    assert json.loads(ended.body) == {"status": "done", "documents": 3, "read": 3, "found_in": 2}


def test_f11_the_check_pauses_while_an_answer_is_written(
    setup: tuple[TestClient, str, dict[str, str]], db: Database, model: Reader
) -> None:
    client, conv, _ = setup
    answer = quick(client, conv)
    client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
    generations = Generations()
    generations.begin("other", "m", "local")
    assert Checks(db, lambda: model, generations).step() is False


def test_f11_a_stopped_check_keeps_what_it_found(
    setup: tuple[TestClient, str, dict[str, str]], db: Database, model: Reader
) -> None:
    client, conv, _ = setup
    answer = quick(client, conv)
    check = client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]}).json()
    runner = Checks(db, lambda: model, Generations())
    runner.step()
    stopped = client.post(f"/conversations/{conv}/checks/{check['id']}/stop").json()
    assert stopped["status"] == "stopped" and stopped["done"] == 1
    kept = stopped["findings"]
    assert runner.drain() == 0  # nothing more is read
    assert client.get(f"/conversations/{conv}/checks").json()[0]["findings"] == kept


def test_r8_a_document_removed_during_a_check_is_skipped_and_left_out(
    setup: tuple[TestClient, str, dict[str, str]], db: Database, model: Reader
) -> None:
    client, conv, docs = setup
    answer = quick(client, conv)
    client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
    runner = Checks(db, lambda: model, Generations())
    runner.drain()
    client.delete(f"/knowledge/{docs['Sprint 1.txt']}")
    [done] = client.get(f"/conversations/{conv}/checks").json()
    assert {f["name"] for f in done["findings"]} == {"Sprint 2.txt"}


def test_a_check_needs_an_answer_that_offered_it(
    setup: tuple[TestClient, str, dict[str, str]],
) -> None:
    client, conv, _ = setup
    resp = client.post(
        f"/conversations/{conv}/messages",
        json={
            "text": "What does the sprint plan say about the login page?",
            "knowledge_mode": "auto",
        },
    )
    answer = resp.json()["assistant"]
    refused = client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
    assert refused.status_code == 409 and refused.json() == {"error": "no_check_offered"}
    missing = client.post(f"/conversations/{conv}/checks", json={"message_id": "nope"})
    assert missing.status_code == 404


def test_found_in_testing_background_work_waits_until_the_person_stops_chatting(
    setup: tuple[TestClient, str, dict[str, str]], db: Database, model: Reader
) -> None:
    """Found in testing: a question waited behind a long check request and Stop timed out.
    Background work starts only after a quiet spell, not as soon as an answer ends."""
    client, conv, _ = setup
    answer = quick(client, conv)
    client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
    generations = Generations()
    g = generations.begin("other", "m", "local")
    generations.end(g)  # an answer just ended
    assert Checks(db, lambda: model, generations).step() is False
    assert generations.quiet_for(0) is True
    assert generations.quiet_for(checks_module.QUIET_S) is False


def test_a_file_being_read_gives_way_to_a_question_and_is_read_again_later(
    setup: tuple[TestClient, str, dict[str, str]],
    db: Database,
    model: Reader,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The engine has one slot: the file being read would make the person's question wait. It
    is stopped when an answer begins, the check does not move on, and the file is read again."""
    monkeypatch.setattr(checks_module, "QUIET_S", 0)  # no pause after the answer, for the test
    client, conv, _ = setup
    answer = quick(client, conv)
    client.post(f"/conversations/{conv}/checks", json={"message_id": answer["id"]})
    generations = Generations()
    asked = {"done": False}

    class AskedMeanwhile(Reader):
        def answer(
            self, provider: str, model_id: str, messages: list[dict[str, str]]
        ) -> Iterator[str]:
            if not asked["done"]:
                asked["done"] = True
                generations.end(generations.begin("c", "m", "local"))  # the person asks
            yield from super().answer(provider, model_id, messages)

    runner = Checks(db, lambda: AskedMeanwhile(), generations)
    assert runner.step() is False  # stopped: the check stays on its first file
    assert client.get(f"/conversations/{conv}/checks").json()[0]["done"] == 0
    assert runner.step() is True  # read again
    assert client.get(f"/conversations/{conv}/checks").json()[0]["done"] == 1
