"""My secure knowledge, whole library (spec v1.0): the background queue, the catalogue and stages.

B1 adding returns at once and a queue reads files one by one, resuming after a restart; B2 the
catalogue (hash, file date, the document's own date, the version in its name, a group for
copies); F10 the stage of every file; C9 long documents; folders of any size (no 500-file limit).
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK
from tests.test_knowledge import write_docx

from aios_backend.apps.knowledge import service
from aios_backend.apps.knowledge.queue import ReadingQueue
from aios_backend.config import Settings
from aios_backend.library import catalogue
from aios_backend.main import create_app
from db.models import KnowledgeDoc, KnowledgePassage
from db.session import Database


@contextmanager
def queued_client(settings: Settings, db: Database) -> Iterator[tuple[TestClient, ReadingQueue]]:
    """The app as backend.exe runs it: with a reading queue, here stepped by the test (it is set
    after start-up, so start-up does not run its thread)."""
    app = create_app(settings, db)
    queue = ReadingQueue(db)
    with TestClient(
        app, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    ) as client:
        app.state.knowledge_queue = queue
        yield client, queue
    queue.stop()


def note(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, "utf-8")
    return path


def passages_of(db: Database, doc_id: str) -> int:
    with db.session() as s:
        return int(
            s.scalar(
                select(func.count())
                .select_from(KnowledgePassage)
                .where(KnowledgePassage.doc_id == doc_id)
            )
            or 0
        )


def test_b1_adding_returns_at_once_and_the_queue_reads_one_by_one(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, queue):
        paths = [note(tmp_path, f"Note {i}.txt", f"Delivery number {i} is due.") for i in range(3)]
        resp = client.post("/knowledge", json={"paths": [str(p) for p in paths]})
        assert resp.status_code == 200
        docs = resp.json()
        assert [d["status"] for d in docs] == ["waiting"] * 3
        assert [d["stage"] for d in docs] == ["waiting"] * 3
        assert all(passages_of(db, d["id"]) == 0 for d in docs)
        assert queue.step() is True  # one file at a time
        stages = {d["id"]: d["stage"] for d in client.get("/knowledge").json()}
        assert sorted(stages.values()) == ["ready", "waiting", "waiting"]
        assert queue.drain() == 2
        assert queue.step() is False
        listed = client.get("/knowledge").json()
        assert {d["status"] for d in listed} == {"ready"}
        assert all(passages_of(db, d["id"]) > 0 for d in listed)


def test_b1_a_file_left_reading_when_the_app_stopped_is_read_after_a_restart(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, _):
        [doc] = client.post(
            "/knowledge", json={"paths": [str(note(tmp_path, "a.txt", "Alpha beta."))]}
        ).json()
    with db.session() as s:  # the app stopped in the middle of reading it
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None
        row.status = "reading"
        s.commit()
    again = ReadingQueue(db)
    assert again.drain() == 1
    with db.session() as s:
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None and row.status == "ready"
    assert passages_of(db, doc["id"]) > 0


def test_b1_a_file_removed_while_it_waits_is_not_read(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, queue):
        [doc] = client.post(
            "/knowledge", json={"paths": [str(note(tmp_path, "a.txt", "Alpha beta."))]}
        ).json()
        assert client.delete(f"/knowledge/{doc['id']}").status_code == 204
        assert queue.drain() == 0
        assert client.get("/knowledge").json() == []


def test_b1_reading_again_goes_through_the_queue(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, queue):
        [doc] = client.post(
            "/knowledge", json={"paths": [str(note(tmp_path, "a.txt", "Alpha beta."))]}
        ).json()
        queue.drain()
        again = client.post(f"/knowledge/{doc['id']}/retry").json()
        assert again["status"] == "waiting"
        queue.drain()
        assert client.get("/knowledge").json()[0]["status"] == "ready"


def test_the_queue_thread_reads_files_added_while_it_runs(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, queue):
        queue.start()
        try:
            path = note(tmp_path, "a.txt", "Alpha beta.")
            [doc] = client.post("/knowledge", json={"paths": [str(path)]}).json()
            deadline = datetime.now(UTC).timestamp() + 10
            while datetime.now(UTC).timestamp() < deadline:
                if client.get("/knowledge").json()[0]["status"] == "ready":
                    break
                queue.wake()
            assert client.get("/knowledge").json()[0]["status"] == "ready"
            assert passages_of(db, doc["id"]) > 0
        finally:
            queue.stop()


def test_folders_of_any_size_are_added(client: TestClient, db: Database, tmp_path: Path) -> None:
    """No 500-file limit: 520 files are added, a hundred at a time."""
    folder = tmp_path / "Archive"
    folder.mkdir()
    for i in range(520):
        (folder / f"n{i:03}.txt").write_text(f"Item {i}.", "utf-8")
    resp = client.post("/knowledge/folder", json={"path": str(folder)})
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == 520
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(KnowledgeDoc)) == 520
    preview = client.post("/knowledge/folder/preview", json={"path": str(folder)}).json()
    assert len(preview["files"]) == 520 and all(f["already"] for f in preview["files"])


def test_b2_the_catalogue_keeps_hash_dates_version_and_group(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    v2 = note(tmp_path, "Network plan v2.txt", "The first plan.")
    v3 = note(tmp_path, "Network plan v3.txt", "The second plan.")
    old = datetime(2024, 5, 1, tzinfo=UTC).timestamp()
    os.utime(v2, (old, old))
    sub = tmp_path / "copy"
    sub.mkdir()
    twin = sub / "Another name.txt"
    twin.write_bytes(v3.read_bytes())
    docs = {
        d["name"]: d
        for d in client.post("/knowledge", json={"paths": [str(v2), str(v3), str(twin)]}).json()
    }
    assert docs["Network plan v2.txt"]["version"] == "2"
    assert docs["Network plan v3.txt"]["version"] == "3"
    assert docs["Network plan v2.txt"]["file_date"].startswith("2024-05-01")
    with db.session() as s:
        rows = {r.name: r for r in s.scalars(select(KnowledgeDoc))}
    assert rows["Network plan v2.txt"].group_key == rows["Network plan v3.txt"].group_key
    # An exact copy under another name joins the group of the file it copies (C2).
    assert rows["Another name.txt"].content_hash == rows["Network plan v3.txt"].content_hash
    assert rows["Another name.txt"].group_key == rows["Network plan v3.txt"].group_key


def test_b2_the_document_s_own_date_comes_from_its_properties_or_its_name(
    client: TestClient, tmp_path: Path
) -> None:
    import docx

    path = tmp_path / "Minutes.docx"
    write_docx(path, "Decisions were taken.")
    document = docx.Document(str(path))
    document.core_properties.modified = datetime(2025, 11, 12, 9, 30)
    document.save(str(path))
    named = note(tmp_path, "2025-03-01 Board.txt", "The board met.")
    docs = {
        d["name"]: d
        for d in client.post("/knowledge", json={"paths": [str(path), str(named)]}).json()
    }
    assert docs["Minutes.docx"]["doc_date"].startswith("2025-11-12")
    assert docs["2025-03-01 Board.txt"]["doc_date"].startswith("2025-03-01")


def test_f10_the_stage_follows_the_gist_and_the_full_reading(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    [doc] = client.post(
        "/knowledge", json={"paths": [str(note(tmp_path, "a.txt", "Alpha beta."))]}
    ).json()
    assert doc["stage"] == "ready"
    with db.session() as s:
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None
        row.gist = "A short note."
        s.commit()
    assert client.get("/knowledge").json()[0]["stage"] == "summarised"
    with db.session() as s:
        row = s.get(KnowledgeDoc, doc["id"])
        assert row is not None
        row.overview = "The whole note."
        s.commit()
    assert client.get("/knowledge").json()[0]["stage"] == "read_in_full"


def test_an_unreadable_file_is_failed_at_once_and_never_queued(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with queued_client(settings, db) as (client, queue):
        picture = tmp_path / "photo.png"
        picture.write_bytes(b"\x89PNG")
        [doc] = client.post("/knowledge", json={"paths": [str(picture)]}).json()
        assert doc["status"] == "failed" and doc["stage"] == "failed" and doc["problem"]
        assert queue.drain() == 0
    with db.session() as s:
        assert service.waiting_count(s) == 0


def test_catalogue_names_versions_and_groups() -> None:
    assert catalogue.version_of("Network plan v3.docx") == "3"
    assert catalogue.version_of("Offer version 1.2.pdf") == "1.2"
    assert catalogue.version_of("Rev_4 budget.xlsx") == "4"
    assert catalogue.version_of("Invoice 2025.pdf") is None
    assert catalogue.version_of("Overview.pdf") is None  # the "v" of a word is not a version
    same = {
        catalogue.group_key(n)
        for n in (
            "Network plan v3.docx",
            "Network plan v2 (1).docx",
            "network-plan final.docx",
            "Network plan - Copy.docx",
            "2025-01-04 Network plan.docx",
        )
    }
    assert same == {"network plan"}
    assert catalogue.group_key("Budget.xlsx") != catalogue.group_key("Network plan.docx")
    assert catalogue.date_in_name("20250301 Minutes.docx") == datetime(2025, 3, 1, tzinfo=UTC)
    assert catalogue.date_in_name("Minutes.docx") is None


def test_c3_latest_uses_the_document_date_then_the_file_date_then_the_version() -> None:
    old, new = datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
    # the document's own date wins over a newer file date
    assert catalogue.latest_key(new, old, "1") > catalogue.latest_key(old, new, "9")
    # without one, the file date decides
    assert catalogue.latest_key(None, new, "1") > catalogue.latest_key(None, old, "9")
    # the same date: the version decides, "1.10" after "1.9"
    assert catalogue.latest_key(None, new, "1.10") > catalogue.latest_key(None, new, "1.9")
    assert catalogue.date_used(None, new) == (catalogue.FILE_DATE, new)


def test_t11_a_thousand_files_are_added_at_once_and_a_restart_makes_no_duplicates(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    import time

    folder = tmp_path / "Big folder"
    folder.mkdir()
    for i in range(1000):
        (folder / f"File {i:04}.txt").write_text(f"Line {i} of the big folder.", "utf-8")
    with queued_client(settings, db) as (client, queue):
        started = time.perf_counter()
        resp = client.post("/knowledge/folder", json={"path": str(folder)})
        took = time.perf_counter() - started
        assert resp.status_code == 200 and len(resp.json()) == 1000
        assert {d["status"] for d in resp.json()} == {"waiting"}  # copied, not read yet
        assert took < 30, took  # the window waits only for the copies (B1)
        queue.step()  # reading begins, then the app stops
    with queued_client(settings, db) as (client, queue):
        again = client.post("/knowledge/folder", json={"path": str(folder)}).json()
        assert len({d["id"] for d in again}) == 1000  # the same 1000, no copy twice
        assert queue.drain() == 999  # the rest are read after the restart
        listed = client.get("/knowledge").json()
        assert len(listed) == 1000 and {d["status"] for d in listed} == {"ready"}


def test_t12_offline_adding_searching_and_answering_open_no_connection(
    db: Database, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    from tests.conftest import FakeAnswers

    from aios_backend import net

    tried: list[object] = []

    def refuse(*args: object, **kwargs: object) -> object:
        tried.append(args)
        raise OSError("offline")

    monkeypatch.setattr(net, "outbound_client", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    model = FakeAnswers("From the contract [1].")
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as client:
        path = note(tmp_path, "Supply contract.txt", "The notice period is ninety days.")
        assert client.post("/knowledge", json={"paths": [str(path)]}).status_code == 200
        project = client.post("/projects", json={"name": "P", "classification": "internal"}).json()
        conv = client.post(f"/projects/{project['id']}/conversations", json={}).json()
        answer = client.post(
            f"/conversations/{conv['id']}/messages",
            json={
                "text": "What does the contract say about the notice period?",
                "knowledge_mode": "auto",
            },
        ).json()["assistant"]
    assert answer["sources"] and "ninety days" in model.calls[-1]["messages"][-1]["content"]
    assert tried == []  # no connection was even tried (R1)
