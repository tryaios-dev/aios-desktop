"""Files of a conversation, and web results, in a question to a linked AI model (Document masking
specs v1.0, D1, B18, B19, C7, C12, C18, R3, R7, R15, R16, T10, T19)."""

import json
import re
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

from aios_backend import linked_config
from aios_backend.apps.attachments import service as attachments
from aios_backend.apps.chat import files, searching
from aios_backend.apps.chat import service as chat_service
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.library import door
from aios_backend.privacy import documents, rules
from aios_backend.websearch.client import Page
from db.models import ChatFile, Conversation, MaskingPart, Project, WebSearch
from db.session import Database

__all__ = ["keystore", "names", "resources"]  # fixtures

NOTE = "Sara Bianchi may end it with 90 days notice.\nMs Bianchi pays. password: Autumn2026!"
NAME = "Bianchi terms.txt"
SOLO = re.compile(r"\bGiulia\b")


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


def test_ac_DM_B10_a_one_word_name_in_a_file_is_hidden_where_it_stands(
    api: TestClient,
    conv: str,
    db: Database,
    tmp_path: Path,
    answers: FakeAnswers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rules, "ENTITIES", lambda t: [(m.start(), m.end(), "PERSON") for m in SOLO.finditer(t)]
    )
    file_id = file_of(api, conv, db, tmp_path, "Call Giulia about the 90 days notice.")
    seen = show(api, conv, "When?", attachment_ids=[file_id])
    sent = send(api, conv, "When?", attachment_ids=[file_id], prepared_id=seen["prepared_id"])
    assert sent.status_code == 200, sent.text
    assert "90 days" in request(answers) and "Giulia" not in request(answers)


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


def test_web_results_get_the_room_the_allowed_documents_and_files_leave(
    api: TestClient,
    conv: str,
    db: Database,
    tmp_path: Path,
    answers: FakeAnswers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Files and web results at their most, on the smallest model that can be linked: the request
    stays within its room with the conversation before it, and what the person allowed goes as
    they saw it, the first time and when asked again."""
    context = min(m.context_length for spec in linked_config.SPECS.values() for m in spec.models)
    info = ModelInfo("m", context, "m")
    monkeypatch.setattr(answers, "model", lambda *_: info)
    monkeypatch.setattr(chat_service, "_ready_model", lambda *_: info)
    assert send(api, conv, "Earlier words. " * 1500).status_code == 200
    clause = "The notice for lot {0} is given by post within {0} days. "
    doc_id = lease(api, tmp_path, "\n\n".join(clause.format(i) * 12 for i in range(60)))
    long = "\n\n".join(clause.format(i) * 12 for i in range(300))
    both = {"knowledge_ids": [doc_id], "attachment_ids": [file_of(api, conv, db, tmp_path, long)]}
    search = searching.ROUNDS.start(conv, "notice")
    search.rounds = 5
    with db.session() as s:
        for n in range(5):
            row = {"service": "brave", "conversation_id": conv, "words": "x", "pages": "[]"}
            s.add(WebSearch(id=f"w{n}", **row))
            pages = [Page("T", f"https://e{n}-{i}.example", "Web page. " * 150) for i in range(20)]
            search.found.append(searching.Found("x", pages, f"w{n}"))
        s.commit()

    ask = "What is the notice?"
    seen = show(api, conv, ask, **both)
    more = {"prepared_id": seen["prepared_id"], "search_id": search.id}
    first = send(api, conv, ask, **both, **more)
    assert first.status_code == 200, first.text
    again = show(api, conv, "", scope="regenerate", knowledge_ids=[doc_id])
    body = {"allowed": True, "knowledge_ids": [doc_id], "prepared_id": again["prepared_id"]}
    asked_again = api.post(f"/conversations/{conv}/regenerate", json=body)
    assert asked_again.status_code == 200, asked_again.text
    for call, shown in ((answers.calls[-2], seen), (answers.calls[-1], again)):
        content = call["messages"][-1]["content"]
        whole = sum(chat_service.estimate_tokens(m["content"]) for m in call["messages"])
        assert whole <= chat_service.context_budget(context)
        assert "Earlier words." in call["messages"][0]["content"]
        assert all(as_sent(part["segments"]) in content for part in shown["parts"])
        assert "Web page. " in content  # and the web results still have some room
