"""Long documents read in full in the background by the local model (aios_backend.digests):
a note on every section, then an overview; a question gets them with the matching pages."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import digests
from aios_backend.config import Settings
from aios_backend.digests import Digests
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db.models import KnowledgeDoc
from db.session import Database

FILLER = "planning budget review market team project quarter results growth customer " * 50


@pytest.fixture
def setup(
    settings: Settings, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, FakeAnswers, str]]:
    monkeypatch.setattr(digests, "default_model_id", lambda session: "local-model")
    model = FakeAnswers("This part covers planning.")
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        pages = [FILLER] * 30
        pages[27] += " The dinner is at the Pearl Continental."
        big = tmp_path / "report.txt"
        big.write_text("\n".join(pages), "utf-8")
        doc = client.post("/knowledge", json={"paths": [str(big)]}).json()[0]
        yield client, model, doc["id"]


def _read_all(db: Database, model: FakeAnswers) -> int:
    reader = Digests(db, lambda: model, Generations())
    rounds = 0
    while reader.step():
        rounds += 1
        assert rounds < 200
    return rounds


def test_a_long_document_is_read_section_by_section(
    setup: tuple[TestClient, FakeAnswers, str], db: Database
) -> None:
    client, model, doc_id = setup
    before = client.get("/knowledge").json()[0]
    assert before["read_in_full"] is False and before["parts"] > 1 and before["parts_read"] == 0
    rounds = _read_all(db, model)
    assert rounds == before["parts"] + 1  # a note per section, then the overview
    after = client.get("/knowledge").json()[0]
    assert after["read_in_full"] is True and after["parts_read"] == after["parts"]
    with db.session() as session:
        doc = session.get(KnowledgeDoc, doc_id)
        assert doc is not None and doc.overview and len(json.loads(doc.notes or "[]")) == rounds - 1


def test_a_question_gets_the_overview_and_the_matching_pages(
    setup: tuple[TestClient, FakeAnswers, str], db: Database
) -> None:
    client, model, doc_id = setup
    _read_all(db, model)
    project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
    conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()
    client.post(
        f"/conversations/{conv['id']}/messages",
        json={"text": "Where is the dinner?", "knowledge_ids": [doc_id]},
    )
    asked = model.calls[-1]["messages"][-1]["content"]
    assert "Overview of the whole document" in asked and "What each part" in asked
    assert "Pearl Continental" in asked  # the page itself, word for word


def test_an_answer_being_written_comes_first(
    setup: tuple[TestClient, FakeAnswers, str], db: Database
) -> None:
    _, model, _ = setup
    generations = Generations()
    generations.begin("c", "m", "local")
    assert Digests(db, lambda: model, generations).step() is False


def test_reading_again_starts_the_full_reading_again(
    setup: tuple[TestClient, FakeAnswers, str], db: Database
) -> None:
    client, model, doc_id = setup
    _read_all(db, model)
    again = client.post(f"/knowledge/{doc_id}/retry").json()
    assert again["read_in_full"] is False and again["parts_read"] == 0
