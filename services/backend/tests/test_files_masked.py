"""Files of a conversation, and web results, in a question to a linked AI model (Document masking
specs v1.0, D1, B18, B19, C7, C12, C18, R3, R7, R15, R16, T10, T19)."""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import FakeAnswers
from tests.test_document_door import as_sent, lease, request, send, show
from tests.test_document_finds import names
from tests.test_prompt_masking import _conversation, _on_claude, keystore, resources
from tests.test_web_search import _link

from aios_backend.apps.attachments import service as attachments
from aios_backend.apps.chat import files
from aios_backend.library import door
from aios_backend.privacy import documents, rules
from db.models import ChatFile, Conversation, MaskingPart, Project
from db.session import Database

__all__ = ["keystore", "names", "resources"]  # fixtures

NOTE = "Sara Bianchi may end it with 90 days notice.\nMs Bianchi pays. password: Autumn2026!"
NAME = "Bianchi terms.txt"


@pytest.fixture
def api(resources: TestClient) -> TestClient:
    return resources


@pytest.fixture
def conv(api: TestClient) -> str:
    made = _conversation(api)
    _on_claude(api, made)
    return made


def file_of(
    api: TestClient, conv: str, db: Database, tmp_path: Path, text: str = NOTE, name: str = NAME
) -> str:
    (tmp_path / name).write_text(text, "utf-8")
    added = api.post(f"/conversations/{conv}/files", json={"paths": [str(tmp_path / name)]})
    assert added.status_code in (200, 201), added.text
    attachments.read_waiting(db)
    return str(added.json()["files"][0]["id"])


def restrict(db: Database, conv: str) -> None:
    with db.session() as s:
        project = s.get_one(Project, s.get_one(Conversation, conv).project_id)
        project.classification = "restricted"
        s.commit()


def test_ac_DM_B19_a_file_goes_masked_after_allow_once_named_it(
    api: TestClient, conv: str, db: Database, tmp_path: Path, answers: FakeAnswers
) -> None:
    file_id = file_of(api, conv, db, tmp_path)
    ask = "When may Sara Bianchi end it?"
    assert send(api, conv, ask, attachment_ids=[file_id]).status_code == 200
    assert "90 days" not in request(answers)  # T10: not before Allow once
    row = api.get(f"/conversations/{conv}/messages").json()[0]["files"][0]
    assert row["read"] == files.LOCAL_ONLY

    seen = show(api, conv, ask, attachment_ids=[file_id])
    assert [(d["name"], d["hidden"]) for d in seen["documents"]] == [(NAME, 2)]
    assert seen["password"] is True  # C7: said, and hidden; the file is not held back
    sent = send(api, conv, ask, attachment_ids=[file_id], prepared_id=seen["prepared_id"])
    assert sent.status_code == 200, sent.text
    content = answers.calls[-1]["messages"][-1]["content"]
    assert as_sent(seen["parts"][0]["segments"]) in content
    assert "File 1" in content and "[PERSON_1] may end it with 90 days notice." in content
    assert "Ms [PERSON_1] pays" in content and "When may [PERSON_1] end it?" in content
    for word in ("Bianchi", "Autumn2026", "terms.txt"):
        assert word not in request(answers)
    user = sent.json()["user"]
    assert user["files"][0]["read"] == files.READ_IN_FULL
    record = api.get(f"/conversations/{conv}/messages/{user['id']}/masking").json()
    assert [(p["label"], p["name"]) for p in record["parts"]] == [("File 1", NAME)]


@pytest.mark.parametrize("gate", ["restricted", "locked"])
def test_ac_DM_C12_no_file_leaves_a_restricted_project_or_a_locked_computer(
    api: TestClient,
    conv: str,
    db: Database,
    tmp_path: Path,
    answers: FakeAnswers,
    monkeypatch: pytest.MonkeyPatch,
    gate: str,
) -> None:
    file_id = file_of(api, conv, db, tmp_path)
    prepared = show(api, conv, "When?", attachment_ids=[file_id])["prepared_id"]
    if gate == "restricted":
        restrict(db, conv)
    else:
        monkeypatch.setattr(rules, "documents_locked", lambda: True)
    seen = show(api, conv, "When?", attachment_ids=[file_id])
    assert seen["blocked"] == [{"doc_id": file_id, "name": NAME, "reason": gate}]
    assert seen["prepared_id"] is None
    # Preparing again replaced nothing: the earlier one is refused by the gate itself.
    refused = send(api, conv, "When?", attachment_ids=[file_id], prepared_id=prepared)
    assert (refused.status_code, refused.json()["error"]) == (409, "prepare_again")
    assert answers.calls == []


def test_ac_DM_B8_a_file_keeps_its_number_when_another_is_removed(
    api: TestClient, conv: str, db: Database, tmp_path: Path, answers: FakeAnswers
) -> None:
    first = file_of(api, conv, db, tmp_path, "One.", "one.txt")
    second = file_of(api, conv, db, tmp_path, "Two.", "two.txt")

    def labels(*ids: str) -> list[str]:
        seen = show(api, conv, "When?", attachment_ids=list(ids))
        sent = send(api, conv, "When?", attachment_ids=list(ids), prepared_id=seen["prepared_id"])
        assert sent.status_code == 200, sent.text
        return [p["label"] for p in seen["parts"]]

    assert labels(first, second) == ["File 1", "File 2"]
    assert api.delete(f"/conversations/{conv}/files/{first}").status_code in (200, 204)
    assert labels(second) == ["File 2"]
    third = file_of(api, conv, db, tmp_path, "Three.", "three.txt")
    assert labels(second, third) == ["File 2", "File 3"]


def test_ac_DM_a_file_added_after_allow_once_is_not_sent_unseen(
    api: TestClient, conv: str, db: Database, tmp_path: Path, answers: FakeAnswers
) -> None:
    first = file_of(api, conv, db, tmp_path)
    prepared = show(api, conv, "When?", attachment_ids=[first])["prepared_id"]
    second = file_of(api, conv, db, tmp_path, "Other text.", "other.txt")
    refused = send(api, conv, "When?", attachment_ids=[first, second], prepared_id=prepared)
    assert refused.status_code == 409 and answers.calls == []


def test_ac_DM_B19_the_details_are_found_when_the_file_is_read_and_again_when_the_detector_changes(
    api: TestClient, conv: str, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = file_of(api, conv, db, tmp_path)
    with db.session() as s:
        file = s.get_one(ChatFile, file_id)
        assert file.detector == documents.version()
        assert json.loads(file.finds) == {
            "Sara Bianchi": "PERSON",
            "Autumn2026!": "PASSWORD",
        }
    calls: list[str] = []
    find = documents.find
    monkeypatch.setattr(
        documents, "find", lambda t, sheet=False: calls.append("x") or find(t, sheet)
    )
    show(api, conv, "When?", attachment_ids=[file_id])
    assert calls == []
    monkeypatch.setattr(documents, "version", lambda: "2/other")
    for _ in range(2):
        show(api, conv, "When?", attachment_ids=[file_id])
    assert calls == ["x"]  # once, then kept


def test_ac_DM_T13_a_file_that_cannot_be_checked_is_not_sent(
    api: TestClient, conv: str, db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = file_of(api, conv, db, tmp_path)

    def broken(_file: ChatFile) -> dict[str, str]:
        raise RuntimeError("model")

    monkeypatch.setattr(door, "file_finds", broken)
    body = {"scope": "send", "text": "When?", "attachment_ids": [file_id]}
    shown = api.post(f"/conversations/{conv}/masking/preview", json=body)
    assert (shown.status_code, shown.json()["error"]) == (422, "masking_failed")


def test_ac_DM_C18_R15_ask_again_uses_the_file_and_removing_it_leaves_no_text(
    api: TestClient, conv: str, db: Database, tmp_path: Path, answers: FakeAnswers
) -> None:
    file_id = file_of(api, conv, db, tmp_path)
    seen = show(api, conv, "When?", attachment_ids=[file_id])
    sent = send(api, conv, "When?", attachment_ids=[file_id], prepared_id=seen["prepared_id"])
    seen = show(api, conv, "", scope="regenerate")
    assert [d["doc_id"] for d in seen["documents"]] == [file_id]
    body = {"allowed": True, "prepared_id": seen["prepared_id"]}
    assert api.post(f"/conversations/{conv}/regenerate", json=body).status_code == 200
    assert "90 days notice" in request(answers)
    assert api.delete(f"/conversations/{conv}/files/{file_id}").status_code == 204
    with db.session() as s:
        assert s.scalars(select(MaskingPart)).all() == []
    path = f"/conversations/{conv}/messages/{sent.json()['user']['id']}/masking"
    assert "90 days" not in api.get(path).text


def test_ac_DM_files_and_documents_go_together(
    api: TestClient, conv: str, db: Database, tmp_path: Path, answers: FakeAnswers
) -> None:
    doc_id = lease(api, tmp_path)
    file_id = file_of(api, conv, db, tmp_path)
    ask = "What of Sara Bianchi?"
    both = {"knowledge_ids": [doc_id], "attachment_ids": [file_id]}
    seen = show(api, conv, ask, **both)
    assert [p["label"] for p in seen["parts"]] == ["File 1", "Document 1, page 1"]
    sent = send(api, conv, ask, prepared_id=seen["prepared_id"], **both)
    assert sent.status_code == 200, sent.text
    content = answers.calls[-1]["messages"][-1]["content"]
    assert content.index("90 days notice") < content.index("She has 60 days.")
    assert content.count("[PERSON_1]") >= 3 and "Bianchi" not in request(answers)


# ------------------------------------------------------------------ web results (T19)
def test_ac_DM_T19_web_pages_keep_public_names_and_hide_what_the_conversation_hides(
    api: TestClient, conv: str, tmp_path: Path, answers: FakeAnswers
) -> None:
    page = {
        "title": "Leases",
        "url": "https://www.example.org/leases",
        "snippet": "Marco Rossi wrote the law. Sara Bianchi is quoted.",
        "extra_snippets": [],
    }
    reply = {"web": {"results": [page]}}
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=reply))
    api.app.state.search_client = {"transport": transport}  # type: ignore[attr-defined]
    assert _link(api, "staan", monthly_limit=10).status_code == 200
    assert api.patch(f"/conversations/{conv}", json={"web_search": True}).status_code == 200
    doc_id = lease(api, tmp_path)
    ask = "When must Sara Bianchi give notice?"
    seen = show(api, conv, ask, knowledge_ids=[doc_id])
    answers.text = '["notice period"]'
    search = api.post(
        f"/conversations/{conv}/search/suggest", json={"text": ask, "allowed": True}
    ).json()["search_id"]
    ran = api.post(
        f"/conversations/{conv}/search/run", json={"search_id": search, "words": ["notice period"]}
    )
    assert ran.status_code == 200, ran.text
    answers.text = "60 days."
    more = {"knowledge_ids": [doc_id], "prepared_id": seen["prepared_id"], "search_id": search}
    done = send(api, conv, ask, **more)
    assert done.status_code == 200, done.text
    content = answers.calls[-1]["messages"][-1]["content"]
    assert "Marco Rossi wrote the law. [PERSON_1] is quoted." in content
    assert "She has 60 days." in content and "Sara" not in request(answers)
