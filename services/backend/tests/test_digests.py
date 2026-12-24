"""Long documents read in full in the background by the local model (aios_backend.digests):
a note on every section, then an overview; a question gets them with the matching pages."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import digests
from aios_backend.config import Settings
from aios_backend.digests import Digests
from aios_backend.main import create_app
from aios_backend.runtime import Generations
from db.models import KnowledgeCollectionSummary, KnowledgeDoc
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
    # its gist, its collection's summary, a note per section, then the overview (B11)
    assert rounds == 2 + before["parts"] + 1
    after = client.get("/knowledge").json()[0]
    assert after["read_in_full"] is True and after["parts_read"] == after["parts"]
    assert after["stage"] == "read_in_full"
    with db.session() as session:
        doc = session.get(KnowledgeDoc, doc_id)
        assert doc is not None and doc.overview and doc.gist
        assert len(json.loads(doc.notes or "[]")) == before["parts"]


def test_b11_every_document_gets_its_gist_first_then_its_collection_a_summary(
    setup: tuple[TestClient, FakeAnswers, str], db: Database, tmp_path: Path
) -> None:
    client, model, _ = setup
    folder = tmp_path / "Contracts"
    folder.mkdir()
    for name in ("a.txt", "b.txt"):
        (folder / name).write_text(f"The contract {name} ends in March.", "utf-8")
    client.post("/knowledge/folder", json={"path": str(folder)})
    reader = Digests(db, lambda: model, Generations())
    for _ in range(3):  # three gists before any section is read in full
        assert reader.step()
    prompts = [c["messages"][-1]["content"] for c in model.calls]
    assert all("In at most two short sentences" in p for p in prompts)
    assert reader.step()  # then the first collection summary, from the gists
    assert "documents in the collection" in model.calls[-1]["messages"][-1]["content"]
    _read_all(db, model)
    with db.session() as session:
        rows = {r.collection: r for r in session.scalars(select(KnowledgeCollectionSummary))}
    assert rows["Contracts"].docs == 2 and rows["Contracts"].summary
    assert client.get("/knowledge").json()[0]["stage"] in ("summarised", "read_in_full")


def test_a5_with_nothing_to_do_the_look_does_not_load_every_gist(
    setup: tuple[TestClient, FakeAnswers, str], db: Database, tmp_path: Path
) -> None:
    """Ready for testing A5: counting the gists made SQLite read every document's file behind
    them (a gist is stored after the text and the file), about 60 ms every 15 s at rest with 400
    documents. Asking which collections still lack one reads only the row headers."""
    client, model, _ = setup
    folder = tmp_path / "Contracts"
    folder.mkdir()
    (folder / "a.txt").write_text("The contract ends in March.", "utf-8")
    client.post("/knowledge/folder", json={"path": str(folder)})
    _read_all(db, model)
    seen: list[str] = []

    def capture(conn: object, cursor: object, statement: str, *rest: object) -> None:
        seen.append(statement.lower())

    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        assert Digests(db, lambda: model, Generations()).step() is False
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)
    assert seen and not any("count(knowledge_docs.gist)" in s for s in seen)


def test_b11_a_collection_is_summarised_again_once_its_new_document_has_a_gist(
    setup: tuple[TestClient, FakeAnswers, str], db: Database, tmp_path: Path
) -> None:
    client, model, _ = setup
    folder = tmp_path / "Contracts"
    folder.mkdir()
    (folder / "a.txt").write_text("The contract a ends in March.", "utf-8")
    client.post("/knowledge/folder", json={"path": str(folder)})
    _read_all(db, model)
    (folder / "b.txt").write_text("The contract b ends in May.", "utf-8")
    client.post("/knowledge", json={"paths": [str(folder / "b.txt")], "collection": "Contracts"})
    _read_all(db, model)
    with db.session() as session:
        row = session.get(KnowledgeCollectionSummary, "Contracts")
    assert row is not None and row.docs == 2


def test_c9_a_document_over_50_pages_gets_a_gist_but_is_not_read_in_full(
    setup: tuple[TestClient, FakeAnswers, str], db: Database, tmp_path: Path
) -> None:
    client, model, _ = setup
    long = tmp_path / "book.txt"
    long.write_text("chapter " * (60 * 500), "utf-8")
    [doc] = client.post("/knowledge", json={"paths": [str(long)]}).json()
    _read_all(db, model)
    with db.session() as session:
        row = session.get(KnowledgeDoc, doc["id"])
        assert row is not None and row.gist and row.overview is None and row.notes is None
    listed = {d["id"]: d for d in client.get("/knowledge").json()}
    assert listed[doc["id"]]["stage"] == "summarised"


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


class StoppedOnce(FakeAnswers):
    """The first request is still being read when the person asks (an answer begins on the
    given ``Generations``); later requests are answered at once."""

    def __init__(self, generations: Generations) -> None:
        super().__init__("This part covers planning.")
        self.generations = generations
        self.stopped = 0

    def answer(self, provider: str, model_id: str, messages: list[dict[str, str]]) -> Iterator[str]:
        if self.stopped == 0:
            self.calls.append({"provider": provider, "model_id": model_id, "messages": messages})
            return self._first()
        return super().answer(provider, model_id, messages)

    def _first(self) -> Iterator[str]:
        self.stopped += 1
        self.generations.end(self.generations.begin("c", "m", "local"))  # the person asks
        yield "half a note"


def test_reading_gives_way_to_a_question_and_keeps_nothing_from_the_stopped_request(
    setup: tuple[TestClient, FakeAnswers, str], db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine has one slot: a section being read (about 2,000 tokens) would make the
    person's question wait. It is stopped when an answer begins and read again later."""
    monkeypatch.setattr(digests, "QUIET_S", 0)  # no pause after the answer, for the test
    generations = Generations()
    model = StoppedOnce(generations)
    reader = Digests(db, lambda: model, generations)
    assert reader.step() is False  # stopped: nothing done
    with db.session() as session:
        doc = session.scalars(select(KnowledgeDoc)).one()
        assert doc.gist is None  # nothing of the stopped request was kept
    assert reader.step() is True  # read again, at once this time
    with db.session() as session:
        assert session.scalars(select(KnowledgeDoc)).one().gist
