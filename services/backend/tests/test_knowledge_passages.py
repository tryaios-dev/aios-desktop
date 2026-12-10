"""My secure knowledge, whole library (spec v1.0): passages and the keyword index.

B3 passages that keep their place and start with a line naming the file, B4 one FTS5 keyword index
over them, R8 removed in the same step as the document, C12 no question can break the search.
"""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from tests.conftest import LAUNCH_TOKEN, LOOPBACK
from tests.test_knowledge import add

from aios_backend.apps.knowledge import passages, service
from aios_backend.config import Settings
from aios_backend.main import create_app
from db.models import KnowledgePassage
from db.session import Database

FILLER = (
    "The parties agree to work together in good faith and to keep each other informed about the "
    "progress of the deliveries, the invoices and any change to the schedule agreed at the start. "
)


def contract(folder: Path) -> Path:
    """About 600 words; the notice period sits near the end."""
    path = folder / "Supply contract.txt"
    path.write_text(
        FILLER * 18 + "Either party may end this contract with a notice period of ninety days. "
    )
    return path


def handbook(folder: Path) -> Path:
    path = folder / "Team handbook.txt"
    path.write_text(
        "Expenses are paid back within thirty days. Holidays are booked in the shared calendar. "
    )
    return path


def stored(db: Database, doc_id: str) -> list[KnowledgePassage]:
    with db.session() as s:
        return list(
            s.scalars(
                select(KnowledgePassage)
                .where(KnowledgePassage.doc_id == doc_id)
                .order_by(KnowledgePassage.seq)
            )
        )


def index_rows(db: Database) -> int:
    with db.session() as s:
        return int(s.execute(text("SELECT count(*) FROM knowledge_search")).scalar() or 0)


def search(db: Database, question: str) -> list[passages.Hit]:
    with db.session() as s:
        return service.search_passages(s, question)


def test_b3_reading_a_document_stores_short_passages_that_name_the_file(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc] = add(client, contract(tmp_path))
    rows = stored(db, doc["id"])
    assert len(rows) >= 3
    assert [r.seq for r in rows] == list(range(len(rows)))
    for r in rows:
        assert r.text.startswith("Supply contract.txt")
        assert len(r.text.split()) <= passages.PASSAGE_WORDS + 40
        assert r.page >= 1
    assert "ninety days" in rows[-1].text


def test_b4_the_keyword_index_finds_the_passage_across_every_document(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc, _] = add(client, contract(tmp_path), handbook(tmp_path))
    hits = search(db, "What is the notice period?")
    assert hits, "nothing found"
    assert hits[0].doc_id == doc["id"]
    assert "notice period" in hits[0].text
    assert search(db, "holidays calendar")[0].text.startswith("Team handbook.txt")


def test_r8_removing_a_document_removes_its_passages_and_index_rows(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc, other] = add(client, contract(tmp_path), handbook(tmp_path))
    assert index_rows(db) == len(stored(db, doc["id"])) + len(stored(db, other["id"]))
    assert client.delete(f"/knowledge/{doc['id']}").status_code == 204
    assert stored(db, doc["id"]) == []
    assert index_rows(db) == len(stored(db, other["id"]))
    assert search(db, "notice period ninety") == []


def test_reading_again_replaces_the_passages(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc] = add(client, contract(tmp_path))
    first = len(stored(db, doc["id"]))
    assert client.post(f"/knowledge/{doc['id']}/retry").status_code == 200
    assert len(stored(db, doc["id"])) == first
    assert index_rows(db) == first


def test_c12_quotes_brackets_and_operators_cannot_break_the_search(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc] = add(client, contract(tmp_path))
    for question in [
        '"notice" AND (period OR NEAR*) -- ;',
        "notice:period",
        "*",
        '"',
        "NOT OR AND",
        "",
    ]:
        hits = search(db, question)  # must not raise
        assert all(h.doc_id == doc["id"] for h in hits)
    assert search(db, 'the "notice" (period)?')[0].doc_id == doc["id"]


def test_documents_added_before_get_their_passages(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc] = add(client, contract(tmp_path))
    with db.session() as s:  # as a library from before this version: text, no passages
        s.execute(text("DELETE FROM knowledge_passages"))
        s.commit()
    assert stored(db, doc["id"]) == [] and index_rows(db) == 0
    with db.session() as s:
        assert service.index_missing(s) == 1
        s.commit()
    assert stored(db, doc["id"]) and index_rows(db) == len(stored(db, doc["id"]))


def test_documents_from_before_are_indexed_when_the_app_starts(
    client: TestClient, db: Database, settings: Settings, tmp_path: Path
) -> None:
    [doc] = add(client, contract(tmp_path))
    with db.session() as s:
        s.execute(text("DELETE FROM knowledge_passages"))
        s.commit()
    with TestClient(
        create_app(settings, db),
        client=LOOPBACK,
        headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"},
    ):
        pass  # start-up and shut-down: the background indexing finishes before shut-down
    assert stored(db, doc["id"]) and index_rows(db) == len(stored(db, doc["id"]))


def test_a_file_that_could_not_be_read_has_no_passages(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    bad = tmp_path / "Scan.pdf"
    bad.write_bytes(b"%PDF-1.4 not really a pdf")
    [doc] = add(client, bad)
    assert doc["status"] == "failed"
    assert stored(db, doc["id"]) == []
    with db.session() as s:
        assert int(s.scalar(select(func.count()).select_from(KnowledgePassage)) or 0) == 0
