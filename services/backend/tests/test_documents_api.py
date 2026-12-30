"""Documents as output v1.0: Save as under an answer and Save a copy of a document, through the
local API (F1, F6 to F9, F11, F14, R6, R7, R11 to R13; cases C1, C9, C13, C19, C20; T11, T19,
T20). The writing of a document by the AI is tested in test_documents_writing.py."""

import base64
import io
import json
import logging
import socket
import uuid
from collections.abc import Iterator
from pathlib import Path

import openpyxl
import pytest
from docx import Document as Docx
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from sqlalchemy import func, select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend.config import Settings
from aios_backend.library import reader
from aios_backend.main import create_app
from db.models import Document, DocumentVersion, EvidenceOutbox, Message
from db.session import Database

TABLE_ANSWER = (
    "Kestrel Packaging is still our largest supplier.\n\n"
    "| Supplier | Q4 spend | On time |\n|---|---|---|\n"
    "| Kestrel Packaging | €184,200 | 96% |\n| Alder Print & Pack | 1200 | 98% |"
)
PLAIN_ANSWER = "Alder is the most punctual, but it is the smallest of the three."


@pytest.fixture
def model() -> FakeAnswers:
    return FakeAnswers(TABLE_ANSWER)


@pytest.fixture
def client(settings: Settings, db: Database, model: FakeAnswers) -> Iterator[TestClient]:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db, model), client=LOOPBACK, headers=headers) as c:
        yield c


def project(client: TestClient, classification: str = "internal") -> str:
    made = client.post("/projects", json={"name": "Suppliers", "classification": classification})
    return str(made.json()["id"])


def conversation(
    client: TestClient, project_id: str, title: str = "Supplier review Q4 2026"
) -> str:
    made = client.post(f"/projects/{project_id}/conversations", json={"title": title})
    return str(made.json()["id"])


def answer(client: TestClient, conv: str, text: str = "Compare our suppliers.") -> str:
    resp = client.post(f"/conversations/{conv}/messages", json={"text": text})
    assert resp.status_code == 200, resp.text
    messages = client.get(f"/conversations/{conv}/messages").json()
    return str([m for m in messages if m["role"] == "assistant"][-1]["id"])


def a_pdf(creator: str = "Mozilla/5.0 HeadlessChrome") -> str:
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_metadata({"/Creator": creator, "/Producer": "Skia/PDF m120"})
    out = io.BytesIO()
    writer.write(out)
    return base64.b64encode(out.getvalue()).decode()


def events(db: Database, kind: str | None = None) -> list[EvidenceOutbox]:
    with db.session() as s:
        query = select(EvidenceOutbox)
        if kind:
            query = query.where(EvidenceOutbox.type == kind)
        return list(s.scalars(query))


def make_document(
    db: Database,
    conv: str,
    sections: list[tuple[str, str]],
    *,
    kind: str = "document",
    versions: int = 1,
) -> str:
    """A document as the writing step leaves it."""
    document_id = str(uuid.uuid4())
    with db.session() as s:
        s.add(
            Document(
                id=document_id,
                conversation_id=conv,
                kind=kind,
                file_type="pptx" if kind == "presentation" else "docx",
                title="Supplier review Q4 2026",
                status="done",
                plan=json.dumps([{"title": t, "note": ""} for t, _ in sections]),
                request="Write up the supplier review as a Word report for the board.",
                version=versions,
            )
        )
        s.flush()
        for n in range(1, versions + 1):
            s.add(
                DocumentVersion(
                    id=str(uuid.uuid4()),
                    document_id=document_id,
                    number=n,
                    sections=json.dumps([{"title": t, "text": f"{x} (v{n})"} for t, x in sections]),
                    sources=json.dumps(
                        [{"title": "Kestrel supply contract.pdf", "place": "page 12"}]
                    ),
                    notes=json.dumps({"library_documents": 1, "library_read_in_full": True}),
                )
            )
        s.commit()
    return document_id


SECTIONS = [
    ("Summary", "Kestrel is the largest supplier; Alder the most punctual."),
    ("Costs", "| Supplier | Q4 spend |\n|---|---|\n| Kestrel | 1200 |\n| Alder | 1,100 |"),
    ("Delivery and terms", "The notice period is 90 days."),
]


# ------------------------------------------------------------------ F1, D3: Save as under an answer
def test_f1_save_as_offers_word_pdf_and_excel_only_with_a_table(client: TestClient) -> None:
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    target = client.get(f"/messages/{message_id}/save-target").json()
    assert target == {
        "file_name": "Supplier review Q4 2026",
        "file_types": ["docx", "pdf", "xlsx"],
        "restricted": False,
        # Security levels F12: an answer from no library document has no level, and does not ask.
        "level": None,
        "asks_first": False,
    }


def test_f1_no_excel_for_an_answer_without_a_table(
    client: TestClient, model: FakeAnswers, tmp_path: Path
) -> None:
    model.text = PLAIN_ANSWER
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    assert client.get(f"/messages/{message_id}/save-target").json()["file_types"] == ["docx", "pdf"]
    resp = client.post(
        f"/messages/{message_id}/save", json={"path": str(tmp_path / "a.xlsx"), "file_type": "xlsx"}
    )
    assert resp.status_code == 409


def test_f1_r2_save_as_word_uses_no_ai_and_opens_no_connection(
    client: TestClient, model: FakeAnswers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    calls = len(model.calls)

    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("a connection was opened")

    monkeypatch.setattr(socket, "create_connection", refuse)
    resp = client.post(
        f"/messages/{message_id}/save",
        json={"path": str(tmp_path / "Supplier review Q4 2026.docx"), "file_type": "docx"},
    )
    assert resp.status_code == 200, resp.text
    saved = resp.json()
    assert len(model.calls) == calls  # no AI is used
    assert saved["file_name"] == "Supplier review Q4 2026.docx"
    assert saved["folder"] == tmp_path.name  # F9: where the copy is
    data = (tmp_path / "Supplier review Q4 2026.docx").read_bytes()
    assert saved["size_bytes"] == len(data)
    text = reader.read("a.docx", data).text
    assert "Kestrel Packaging is still our largest supplier." in text
    assert "Kestrel Packaging | €184,200 | 96%" in text


def test_f1_save_as_excel_keeps_figures_as_written(client: TestClient, tmp_path: Path) -> None:
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    resp = client.post(
        f"/messages/{message_id}/save", json={"path": str(tmp_path / "a.xlsx"), "file_type": "xlsx"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["left_out"]["figures_as_text"] == 1  # €184,200 reads two ways (C2)
    sheet = openpyxl.load_workbook(tmp_path / "a.xlsx").worksheets[0]
    assert sheet["B2"].value == "€184,200" and sheet["B3"].value == 1200


def test_b5_save_as_pdf_takes_the_printed_view_and_cleans_it(
    client: TestClient, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    assert (
        client.post(
            f"/messages/{message_id}/save",
            json={"path": str(tmp_path / "a.pdf"), "file_type": "pdf"},
        ).status_code
        == 400
    )  # the printed view is needed
    resp = client.post(
        f"/messages/{message_id}/save",
        json={"path": str(tmp_path / "a.pdf"), "file_type": "pdf", "pdf": a_pdf()},
    )
    assert resp.status_code == 200, resp.text
    meta = PdfReader(tmp_path / "a.pdf").metadata or {}
    assert meta.get("/Creator") == "AIOS" and meta.get("/Title") == "Supplier review Q4 2026"
    assert b"Chrome" not in (tmp_path / "a.pdf").read_bytes()


def test_c1_an_answer_with_no_heading_takes_the_conversation_title(
    client: TestClient, model: FakeAnswers
) -> None:
    model.text = "# Kestrel notice\n\nNinety days."
    conv = conversation(client, project(client), title="Notice letter: Kestrel?")
    message_id = answer(client, conv)
    assert client.get(f"/messages/{message_id}/save-target").json()["file_name"] == "Kestrel notice"
    model.text = PLAIN_ANSWER
    second = answer(client, conv, "And Alder?")
    assert (
        client.get(f"/messages/{second}/save-target").json()["file_name"] == "Notice letter Kestrel"
    )


def test_c9_the_file_holds_the_answer_as_it_is_shown(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    """A masked answer is kept with the details put back (prompt masking): the file holds the
    answer as the person sees it, never the placeholders."""
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    with db.session() as s:
        row = s.get(Message, message_id)
        assert row is not None
        row.content = "Write to Maria Rossi at Kestrel about the 90 days."
        s.commit()
    client.post(
        f"/messages/{message_id}/save", json={"path": str(tmp_path / "a.docx"), "file_type": "docx"}
    )
    text = reader.read("a.docx", (tmp_path / "a.docx").read_bytes()).text
    assert "Maria Rossi" in text and "[PERSON" not in text


def test_c13_save_as_works_with_no_local_ai(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    with TestClient(create_app(settings, db), client=LOOPBACK, headers=headers) as no_ai:
        conv = conversation(no_ai, project(no_ai))
    with db.session() as s:
        s.add(
            Message(
                id=str(uuid.uuid4()),
                conversation_id=conv,
                position=1,
                role="assistant",
                content=TABLE_ANSWER,
                classification_effective="internal",
                classification_source="project",
                status="complete",
                provider="local",
            )
        )
        s.commit()
        message_id = s.scalars(select(Message.id)).one()
    with TestClient(create_app(settings, db), client=LOOPBACK, headers=headers) as no_ai:
        resp = no_ai.post(
            f"/messages/{message_id}/save",
            json={"path": str(tmp_path / "a.docx"), "file_type": "docx"},
        )
    assert resp.status_code == 200, resp.text


def test_c19_a_restricted_project_asks_to_confirm_first(client: TestClient, tmp_path: Path) -> None:
    conv = conversation(client, project(client, "restricted"))
    message_id = answer(client, conv)
    assert client.get(f"/messages/{message_id}/save-target").json()["restricted"] is True
    body = {"path": str(tmp_path / "a.docx"), "file_type": "docx"}
    resp = client.post(f"/messages/{message_id}/save", json=body)
    assert resp.status_code == 400 and resp.json()["error"] == "confirmation_required"
    assert not (tmp_path / "a.docx").exists()
    assert (
        client.post(f"/messages/{message_id}/save", json={**body, "confirmed": True}).status_code
        == 200
    )


def test_c20_a_copy_that_cannot_be_written_says_why_and_changes_nothing(
    client: TestClient, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(db, conv, SECTIONS)

    def in_use(_self: Path, _data: bytes) -> int:
        raise PermissionError("in use")

    # A file of that name already there, open in another program.
    (tmp_path / "a.docx").write_bytes(b"old")
    monkeypatch.setattr(Path, "write_bytes", in_use)
    resp = client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "a.docx"), "file_type": "docx"},
    )
    assert resp.status_code == 409 and resp.json()["error"] == "copy_not_written_in_use"
    # No file there: the folder itself cannot be written to.
    resp = client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "b.docx"), "file_type": "docx"},
    )
    assert resp.status_code == 409 and resp.json()["error"] == "copy_not_written_folder"
    assert client.get(f"/documents/{document_id}").json()["version"] == 1
    assert not events(db, "document_exported")


def test_r7_a_path_that_is_not_a_place_the_person_picked_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    message_id = answer(client, conv)
    for bad in ("relative.docx", str(tmp_path / "missing" / "a.docx"), str(tmp_path)):
        resp = client.post(f"/messages/{message_id}/save", json={"path": bad, "file_type": "docx"})
        assert resp.status_code == 400, bad


# ------------------------------------------------------------------ F6 to F11, F14: documents
def test_f6_the_card_shows_name_type_length_and_version(client: TestClient, db: Database) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(db, conv, SECTIONS)
    cards = client.get(f"/conversations/{conv}/documents").json()
    assert len(cards) == 1
    card = cards[0]
    assert card["id"] == document_id and card["title"] == "Supplier review Q4 2026"
    assert (card["kind"], card["file_type"], card["version"], card["sections"]) == (
        "document",
        "docx",
        1,
        3,
    )
    assert card["pages"] == 1
    assert card["left_out"]["library_documents"] == 1 and card["left_out"]["library_read_in_full"]


def test_f8_a_document_saves_as_word_pdf_and_its_tables_as_excel(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(db, conv, SECTIONS)
    target = client.get(f"/documents/{document_id}/save-target").json()
    assert target["file_types"] == ["docx", "pdf", "xlsx"]
    resp = client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "r.docx"), "file_type": "docx"},
    )
    assert resp.status_code == 200, resp.text
    document = Docx(str(tmp_path / "r.docx"))
    styles = [
        (p.style.name if p.style is not None else "", p.text) for p in document.paragraphs if p.text
    ]
    assert styles[0] == ("Title", "Supplier review Q4 2026")
    # D9: real heading styles numbered as in the plan (Word's navigation works), and under the
    # title the line with the date.
    assert ("Heading 2", "2\u2002Costs") in styles
    assert styles[-1][1] == "Kestrel supply contract.pdf, page 12"  # F12: sources at the end
    xlsx = client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "r.xlsx"), "file_type": "xlsx"},
    )
    assert xlsx.status_code == 200 and openpyxl.load_workbook(tmp_path / "r.xlsx").sheetnames == [
        "Costs",
        "Sources",
    ]
    pptx = client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "r.pptx"), "file_type": "pptx"},
    )
    assert pptx.status_code == 409  # a document is not a presentation


def test_f8_a_presentation_saves_as_powerpoint_only(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(
        db, conv, [("Costs", "- Kestrel: 1200\n- Alder: 1,100")], kind="presentation"
    )
    assert client.get(f"/documents/{document_id}/save-target").json()["file_types"] == ["pptx"]
    resp = client.post(
        f"/documents/{document_id}/save", json={"path": str(tmp_path / "s"), "file_type": "pptx"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["file_name"] == "s.pptx"
    assert (tmp_path / "s.pptx").exists()


def test_f11_every_version_can_be_opened_and_saved(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(db, conv, SECTIONS, versions=2)
    card = client.get(f"/documents/{document_id}").json()
    assert [v["number"] for v in card["versions"]] == [1, 2] and card["version"] == 2
    first = client.get(f"/documents/{document_id}/content", params={"version": 1}).json()
    assert first["sections"][0]["text"].endswith("(v1)")
    newest = client.get(f"/documents/{document_id}/content").json()
    assert newest["number"] == 2
    client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "v1.docx"), "file_type": "docx", "version": 1},
    )
    assert "(v1)" in reader.read("a.docx", (tmp_path / "v1.docx").read_bytes()).text


def test_f14_the_project_lists_its_documents_newest_first_with_their_conversation(
    client: TestClient, db: Database
) -> None:
    project_id = project(client)
    first = conversation(client, project_id, "Supplier review")
    second = conversation(client, project_id, "Notice letter to Kestrel")
    older = make_document(db, first, SECTIONS)
    newer = make_document(db, second, SECTIONS)
    listed = client.get(f"/projects/{project_id}/documents").json()
    assert [d["id"] for d in listed] == [newer, older]
    assert (
        listed[0]["conversation_id"] == second
        and listed[0]["conversation_title"] == "Notice letter to Kestrel"
    )


# ------------------------------------------------------------------ R12, R13, T19, T20
def test_t19_r13_a_deleted_document_leaves_no_row_of_its_text(
    client: TestClient, db: Database, tmp_path: Path
) -> None:
    conv = conversation(client, project(client))
    document_id = make_document(db, conv, SECTIONS, versions=3)
    client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "kept.docx"), "file_type": "docx"},
    )
    assert client.delete(f"/documents/{document_id}").status_code == 204
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 0
        assert s.scalar(select(func.count()).select_from(DocumentVersion)) == 0
    assert (tmp_path / "kept.docx").exists()  # saved copies belong to the person
    assert client.get(f"/documents/{document_id}").status_code == 404


def test_r13_deleting_a_conversation_removes_its_documents(
    client: TestClient, db: Database
) -> None:
    conv = conversation(client, project(client))
    make_document(db, conv, SECTIONS, versions=2)
    assert client.delete(f"/conversations/{conv}").status_code in (200, 204)
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 0
        assert s.scalar(select(func.count()).select_from(DocumentVersion)) == 0


def test_t20_r12_activity_shows_type_size_and_ids_never_a_title_or_a_word(
    client: TestClient, db: Database, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    project_id = project(client)
    conv = conversation(client, project_id)
    message_id = answer(client, conv)
    document_id = make_document(db, conv, SECTIONS)
    client.post(
        f"/messages/{message_id}/save", json={"path": str(tmp_path / "a.docx"), "file_type": "docx"}
    )
    client.post(
        f"/documents/{document_id}/save",
        json={"path": str(tmp_path / "b.docx"), "file_type": "docx"},
    )
    client.delete(f"/documents/{document_id}")
    exported = events(db, "document_exported")
    deleted = events(db, "document_deleted")
    assert len(exported) == 2 and len(deleted) == 1
    assert all(e.project_id == project_id for e in [*exported, *deleted])
    bodies = [json.loads(e.body) for e in exported]
    assert bodies[0] == {
        "message_id": message_id,
        "file_type": "docx",
        "size_bytes": (tmp_path / "a.docx").stat().st_size,
        "source": "answer",
    }
    assert bodies[1]["document_id"] == document_id and bodies[1]["version"] == 1
    assert bodies[1]["source"] == "document"
    # Activity opens the conversation from each line (design: Activity).
    assert all(e.conversation_id == conv for e in [*exported, *deleted])
    assert json.loads(deleted[0].body) == {
        "document_id": document_id,
        "file_type": "docx",
        "versions": 1,
    }
    every = " ".join(e.body for e in events(db)) + caplog.text
    for content in ("Supplier review", "Kestrel", "notice period", str(tmp_path)):
        assert content not in every, content
