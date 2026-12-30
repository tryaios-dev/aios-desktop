"""What AIOS found in a document, and whether it may leave (Document masking specs v1.0, B3 to B6,
B15, B16, B20; F1 to F7; R2, R4, R5, R15). Slice before the door: nothing is sent here."""

import dataclasses
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers
from tests.test_knowledge import add, write_docx, write_xlsx

from aios_backend.apps.knowledge import finds
from aios_backend.config import Settings, masking_from_file
from aios_backend.library import door, levels
from aios_backend.main import create_app
from aios_backend.privacy import documents, rules
from aios_backend.runtime import Generations
from db import outbox
from db.models import EvidenceOutbox, KnowledgeDoc, KnowledgeFind
from db.session import Database

NAMES = re.compile(r"Sara Bianchi|Marco Rossi")
LETTER = "Sara Bianchi lives at Via Roma 12. Write to sara@example.com. She has 60 days."
HANDOVER = "The server is ready. password: Autumn2026! Ask Marco Rossi."
MEDICAL = "The patient has diabetes, asthma and epilepsy."


@pytest.fixture(autouse=True)
def names(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in for the names model, so these tests do not load it."""
    monkeypatch.setattr(
        rules, "ENTITIES", lambda t: [(m.start(), m.end(), "PERSON") for m in NAMES.finditer(t)]
    )


def doc_of(client: TestClient, doc_id: str) -> dict:
    return next(d for d in client.get("/knowledge").json() if d["id"] == doc_id)


def switch(client: TestClient, name: str, level: str = "restricted") -> dict:
    """Give a collection the level that lets its documents go to a linked model, or another."""
    body = {"name": name, "level": level, "confirmed": True}
    resp = client.put("/knowledge/collections/level", json=body)
    assert resp.status_code == 200, resp.text
    return next(c for c in resp.json() if c["name"] == name)


def may_leave(db: Database) -> frozenset[str]:
    with db.session() as session:
        return door.may_leave(session, restricted=False)


def added(client: TestClient, tmp_path: Path, text: str, name: str = "a.docx") -> str:
    write_docx(tmp_path / name, text)
    return add(client, tmp_path / name, collection="Contracts")[0]["id"]


# ------------------------------------------------------------------ what is found
def test_ac_DM_every_cell_of_a_private_column_is_found(chat: TestClient, tmp_path: Path) -> None:
    write_xlsx(
        tmp_path / "list.xlsx",
        [
            ["Contact", "IBAN", "PIN", "Item", "IP address"],
            ["zz top", "not yet known", "4711", "Desk", "10.0.0.1"],
            ["Lee", "IT60X0542811101000000123456", "0815", "Chair", "10.0.0.2"],
        ],
    )
    doc_id = add(chat, tmp_path / "list.xlsx", collection="Contracts")[0]["id"]
    switch(chat, "Contracts")
    found = {
        f["value"]: f["kind"] for f in chat.get(f"/knowledge/{doc_id}/private").json()["finds"]
    }
    assert found["zz top"] == found["Lee"] == "PERSON"
    assert found["not yet known"] == "IBAN"
    assert found["4711"] == found["0815"] == "PASSWORD"
    assert "Desk" not in found and "Chair" not in found


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("Name: Oak desk; Price: 40", []),  # a product list: "Name" alone names nobody
        ("Name: Lee; Email: x", [("PERSON", "Lee"), ("EMAIL", "x")]),
        ("Nome: Ada; Telefono: int. 4", [("PERSON", "Ada"), ("PHONE", "int. 4")]),
        ("Data di nascita: 1/2/80; Note: ok", [("DATE_OF_BIRTH", "1/2/80")]),
        ("Email address: x; Web address: y", [("EMAIL", "x")]),
        ("Password: a; b; Note: ok", [("PASSWORD", "a; b")]),
    ],
)
def test_ac_DM_column_headers(line: str, found: list[tuple[str, str]]) -> None:
    assert [(k, line[s:e]) for s, e, k in documents.columns(line)] == found


def test_ac_DM_the_file_name_is_not_a_find(chat: TestClient, tmp_path: Path) -> None:
    """The line naming the file is never sent (B8), so nothing is reported in it."""
    doc_id = added(chat, tmp_path, "Nothing private here.", "Sara Bianchi contract.docx")
    switch(chat, "Contracts")
    assert chat.get(f"/knowledge/{doc_id}/private").json()["finds"] == []


def test_ac_DM_F3_F4_details_by_kind_and_in_place(chat: TestClient, tmp_path: Path) -> None:
    doc_id = added(chat, tmp_path, f"{LETTER} Signed by Sara Bianchi.")
    assert doc_of(chat, doc_id)["private"]["checked"] is False
    switch(chat, "Contracts")
    private = doc_of(chat, doc_id)["private"]
    assert private["checked"] and private["stays"] == []
    assert private["counts"] == {"PERSON": 1, "ADDRESS": 1, "EMAIL": 1}
    first = chat.get(f"/knowledge/{doc_id}/private").json()["finds"][0]
    assert (first["value"], first["times"], first["hidden"], first["by"]) == (
        "Sara Bianchi", 2, True, "aios",
    )  # fmt: skip
    assert first["before"] == "" and first["after"].startswith(" lives at Via Roma")


# ------------------------------------------------------------------ held back
def test_ac_DM_F6_F7_a_password_holds_the_document_back(
    chat: TestClient, db: Database, tmp_path: Path
) -> None:
    doc_id = added(chat, tmp_path, HANDOVER)
    assert switch(chat, "Contracts")["stay_here"] == 1
    assert doc_of(chat, doc_id)["private"]["stays"] == ["password"]

    out = chat.put(f"/knowledge/{doc_id}/linked", json={"released": True}).json()
    assert out["private"]["stays"] == [] and out["private"]["released"]
    # The password itself is still never sent: it cannot be unhidden.
    resp = chat.put(f"/knowledge/{doc_id}/private", json={"value": "Autumn2026!", "hidden": False})
    assert (resp.status_code, resp.json()["error"]) == (400, "masking_value_locked")

    out = chat.put(f"/knowledge/{doc_id}/linked", json={"kept": True}).json()
    assert out["private"]["stays"] == ["kept"]
    out = chat.put(f"/knowledge/{doc_id}/linked", json={"kept": False, "released": False}).json()
    assert out["private"]["stays"] == ["password"]

    with db.session() as session:
        events = session.scalars(
            select(EvidenceOutbox).where(EvidenceOutbox.type.like("knowledge_%"))
        ).all()
        text = " ".join(e.body for e in events)
        kinds = [e.type for e in events]
    assert kinds.count("knowledge_held") == 3 and kinds.count("knowledge_released") == 1
    for word in ("Autumn", "Rossi", "a.docx", "Contracts"):
        assert word not in text


@pytest.mark.parametrize(
    ("text", "stays"),
    [
        (MEDICAL, ["health"]),
        ("She has asthma. Asthma, ASTHMA and epilepsy.", []),  # two different terms
        (f"{MEDICAL} PIN: 4711", ["password", "health"]),
    ],
)
def test_ac_DM_health_holds_at_three_terms(
    chat: TestClient, tmp_path: Path, text: str, stays: list[str]
) -> None:
    doc_id = added(chat, tmp_path, text)
    switch(chat, "Contracts")
    assert doc_of(chat, doc_id)["private"]["stays"] == stays


def test_ac_DM_a_release_does_not_cover_a_new_reason(
    chat: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = added(chat, tmp_path, HANDOVER)
    switch(chat, "Contracts")
    chat.put(f"/knowledge/{doc_id}/linked", json={"released": True})
    monkeypatch.setattr(documents, "RULES", "next")
    monkeypatch.setattr(finds, "HEALTH_HOLD", 0)  # stands in for a detector that finds more
    with db.session() as session:
        finds.check_now(session)
        session.commit()
    assert doc_of(chat, doc_id)["private"]["stays"] == ["password", "health"]


# ------------------------------------------------------------------ the level
def test_ac_DM_R2_here_until_its_level_is_lowered_and_again_when_emptied(
    chat: TestClient, tmp_path: Path, db: Database
) -> None:
    doc_id = added(chat, tmp_path, LETTER)
    row = chat.get("/knowledge/collections").json()[0]
    assert (row["level"], row["auto_use"]) == ("secret", True)
    assert not may_leave(db)
    assert switch(chat, "Contracts")["level"] == "restricted"
    assert may_leave(db) == {doc_id}
    # Used by Auto and the level do not change each other.
    rows = chat.put("/knowledge/collections/auto", json={"name": "Contracts", "auto_use": False})
    assert (rows.json()[0]["level"], rows.json()[0]["auto_use"]) == ("restricted", False)
    # One document raised above its collection stays here, and is counted.
    body = {"level": "secret", "confirmed": False}
    assert chat.put(f"/knowledge/documents/{doc_id}/level", json=body).status_code == 200
    assert not may_leave(db)
    assert chat.get("/knowledge/collections").json()[0]["stay_here"] == 1
    # A collection of the same name added later is a new one: here.
    assert chat.delete(f"/knowledge/{doc_id}").status_code == 204
    added(chat, tmp_path, LETTER, "b.docx")
    assert chat.get("/knowledge/collections").json()[0]["level"] == "secret"
    assert not may_leave(db)


def test_ac_DM_C13_the_organisation_locks_it(
    settings: Settings, db: Database, answers: FakeAnswers, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    operator = tmp_path / "operator.json"
    operator.write_text(json.dumps({"linked_documents": False}), "utf-8")
    assert masking_from_file(operator) == {"linked_documents": False}
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    for name in ("LINKED_DOCUMENTS", "ENABLED", "LOWEST"):  # restored after the test
        monkeypatch.setattr(levels if name == "LOWEST" else rules, name, None)
    monkeypatch.setattr(levels, "DOOR", False)
    with TestClient(create_app(settings, db, answers), client=LOOPBACK, headers=headers) as client:
        doc_id = added(client, tmp_path, LETTER)
        switch(client, "Contracts")
        assert may_leave(db) == {doc_id}
    # Masking switched off keeps documents here too: nothing could be hidden.
    for fixed in ({"linked_documents": False}, {"prompt_masking": False}):
        app = create_app(dataclasses.replace(settings, **fixed), db, answers)
        with TestClient(app, client=LOOPBACK, headers=headers) as client:
            assert not may_leave(db)
            picker = {lv["level"]: lv for lv in client.get("/knowledge/levels").json()["levels"]}
            for level in ("restricted", "general_release"):
                assert picker[level]["choosable"] is False
                assert "organisation" in picker[level]["why_not"]
                body = {"name": "Contracts", "level": level, "confirmed": True}
                resp = client.put("/knowledge/collections/level", json=body)
                assert (resp.status_code, resp.json()["error"]) == (409, "level_not_allowed")


# ------------------------------------------------------------------ corrections
def test_ac_DM_F5_corrections_stay_with_the_document(chat: TestClient, tmp_path: Path) -> None:
    doc_id = added(chat, tmp_path, LETTER)
    switch(chat, "Contracts")

    def correct(value: str, hidden: bool | None) -> dict:
        resp = chat.put(f"/knowledge/{doc_id}/private", json={"value": value, "hidden": hidden})
        assert resp.status_code == 200, resp.text
        return {f["value"]: (f["hidden"], f["by"]) for f in resp.json()["finds"]}

    assert correct("sara bianchi", False)["Sara Bianchi"] == (False, "aios")
    assert correct("60 days", True)["60 days"] == (True, "person")
    assert doc_of(chat, doc_id)["private"]["counts"] == {"ADDRESS": 1, "EMAIL": 1, "TERM": 1}
    # Read again from its copy: new passages, the same corrections; unchecked until checked again.
    chat.post(f"/knowledge/{doc_id}/retry")
    assert doc_of(chat, doc_id)["private"]["checked"] is True  # its collection is on
    now = {
        f["value"]: f["hidden"] for f in chat.get(f"/knowledge/{doc_id}/private").json()["finds"]
    }
    assert now["Sara Bianchi"] is False and now["60 days"] is True
    assert "60 days" not in correct("60 days", None)
    assert correct("Sara Bianchi", None)["Sara Bianchi"] == (True, "aios")

    resp = chat.put(f"/knowledge/{doc_id}/private", json={"value": "not there", "hidden": True})
    assert (resp.status_code, resp.json()["error"]) == (400, "value_not_in_document")


# ------------------------------------------------------------------ checked in the background
def test_ac_DM_T16_a_new_detector_checks_again(
    chat: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = added(chat, tmp_path, LETTER)
    switch(chat, "Contracts")
    monkeypatch.setattr(documents, "RULES", "next")
    assert doc_of(chat, doc_id)["private"]["checked"] is False
    assert chat.get("/knowledge/collections").json()[0]["checking"] == 1
    check = finds.DetailsCheck(db, Generations(), wanted=lambda: True)
    assert check.step() is True and check.step() is False
    assert doc_of(chat, doc_id)["private"]["checked"] is True


def test_ac_DM_B20_the_check_gives_way_and_goes_on(
    chat: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = added(chat, tmp_path, "Broken Marco Rossi", "bad.docx")
    good = added(chat, tmp_path, LETTER, "good.docx")
    generations = Generations()
    check = finds.DetailsCheck(db, generations, wanted=lambda: True)
    monkeypatch.setattr(generations, "busy", lambda: True)
    assert check.step() is False  # an answer is being written
    monkeypatch.setattr(generations, "busy", lambda: False)

    def fails_on_one(text: str) -> list[tuple[int, int, str]]:
        if "Broken" in text:
            raise RuntimeError("model")
        return []

    monkeypatch.setattr(rules, "ENTITIES", fails_on_one)
    assert check.step() and check.step() and not check.step()  # one bad document stops no other
    assert doc_of(chat, bad)["private"]["checked"] is False  # and may not leave
    assert doc_of(chat, good)["private"]["checked"] is True
    assert finds.DetailsCheck(db, generations, wanted=lambda: False).step() is False


def test_ac_DM_B20_without_a_linked_model_only_what_is_switched_on_is_checked(
    chat: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The screen says "Checking 1 document": that number must go down. A library nobody switched
    on does not load the names model."""
    doc_id = added(chat, tmp_path, LETTER)
    write_docx(tmp_path / "other.docx", "Marco Rossi")
    other = add(chat, tmp_path / "other.docx", collection="Private")[0]["id"]
    check = finds.DetailsCheck(db, Generations(), wanted=lambda: False)
    assert check.step() is False
    monkeypatch.setattr(finds, "check_now", lambda _session: None)  # as in the app
    switch(chat, "Contracts")
    assert check.step() is True and check.step() is False
    assert doc_of(chat, doc_id)["private"]["checked"] is True
    assert doc_of(chat, other)["private"]["checked"] is False


def test_ac_DM_a_document_removed_while_it_is_checked(
    chat: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = added(chat, tmp_path, LETTER)

    def removes(_text: str) -> list[tuple[int, int, str]]:
        chat.delete(f"/knowledge/{doc_id}")
        return []

    monkeypatch.setattr(rules, "ENTITIES", removes)
    assert finds.DetailsCheck(db, Generations(), wanted=lambda: True).step() is True
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeFind)) == 0


def test_ac_DM_R15_finds_go_with_the_document(
    chat: TestClient, db: Database, tmp_path: Path
) -> None:
    doc_id = added(chat, tmp_path, LETTER)
    switch(chat, "Contracts")
    chat.put(f"/knowledge/{doc_id}/private", json={"value": "60 days", "hidden": True})
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeFind)) == 4
        assert session.get(KnowledgeDoc, doc_id) is not None
    chat.delete(f"/knowledge/{doc_id}")
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeFind)) == 0


def test_ac_DM_a_held_document_leaves_the_activity_list_readable(
    client: TestClient, tmp_path: Path
) -> None:
    """Found end to end: the event had an actor the list refuses, so the whole list failed."""
    added(client, tmp_path, HANDOVER)
    switch(client, "Contracts")
    events = client.get("/evidence")
    assert events.status_code == 200, events.text
    held = [e for e in events.json() if e["event_type"] == "knowledge_held"]
    assert [e["actor"] for e in held] == ["app"]
    with pytest.raises(ValueError, match="unknown actor"):
        outbox.record(None, "x", actor="system")  # type: ignore[arg-type]
