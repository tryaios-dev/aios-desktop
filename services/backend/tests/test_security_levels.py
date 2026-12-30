"""Security levels of My secure knowledge (Security levels spec v1.0, section 08).

The test library is built before the code (section 08): twenty marked documents, four at each
level, each with a sentence found nowhere else, in collections of every level, with one document
raised above its collection. Levels 4 and 5 need the door of Document masking, which is not in
this build (C19): tests that put documents at those levels open the door for the test only
(``door``), and T15 checks that without it they cannot be set.

T3, T4, T7 and T11 were written as failing tests first (section 08, Acceptance).
"""

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import linked_config
from aios_backend.apps.chat import documents
from aios_backend.apps.chat import service as chat_service
from aios_backend.apps.chat.answers import ModelInfo
from aios_backend.config import Settings, levels_from_file
from aios_backend.library import levels, search
from aios_backend.main import create_app
from db.models import Conversation, EvidenceOutbox, KnowledgeDoc, KnowledgeScope, Message
from db.session import Database

LEVELS = ("top_secret", "secret", "confidential", "restricted", "general_release")
KEY = "sk-ant-" + "a" * 32
# One collection per level, named after nothing it holds (R15: names never reach a record).
COLLECTION = {lv: f"Shelf {i}" for i, lv in enumerate(LEVELS, start=1)}
# A word found in no other document, four documents a level (section 08).
MARK = {lv: [f"zq{lv[:3]}{n}mark" for n in range(4)] for lv in LEVELS}


def sentence(level: str, n: int) -> str:
    return (
        f"The quarterly plan for project {MARK[level][n]} names the supplier and the budget "
        "of the network upgrade."
    )


@pytest.fixture(autouse=True)
def no_floor() -> Iterator[None]:
    """Every test starts with no organisation's lowest level and no door."""
    levels.LOWEST, levels.DOOR = None, False
    yield
    levels.LOWEST, levels.DOOR = None, False


@pytest.fixture
def door() -> Iterator[None]:
    """The door of Document masking, opened for one test (it is not in this build)."""
    levels.DOOR = True
    yield
    levels.DOOR = False


@pytest.fixture
def model() -> FakeAnswers:
    return FakeAnswers("The plan names the supplier [1].")


@pytest.fixture
def app_client(
    settings: Settings, db: Database, model: FakeAnswers, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The app with the organisation's AI server set and a linked AI model that can be linked
    (its key kept in a dictionary for the test), so requests to both really go out."""
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    lab = dataclasses.replace(
        settings,
        company_ai=True,
        company_base_url="https://ai.example.internal",
        company_model_name="company-70b",
    )
    headers = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    app = create_app(lab, db, model)
    app.state.resource_check = lambda rid, key: None
    app.state.resource_models = None
    with TestClient(app, client=LOOPBACK, headers=headers) as c:
        yield c


def add(client: TestClient, folder: Path, name: str, text: str, collection: str) -> str:
    path = folder / name
    path.write_text(text, "utf-8")
    resp = client.post("/knowledge", json={"paths": [str(path)], "collection": collection})
    assert resp.status_code == 200, resp.text
    return str(resp.json()[0]["id"])


def set_collection(
    client: TestClient, name: str, level: str, confirmed: bool = True
) -> dict[str, object]:
    resp = client.put(
        "/knowledge/collections/level",
        json={"name": name, "level": level, "confirmed": confirmed},
    )
    assert resp.status_code == 200, resp.text
    return next(c for c in resp.json() if c["name"] == name)


def row_of(client: TestClient, doc_id: str) -> dict:  # type: ignore[type-arg]
    return next(d for d in client.get("/knowledge").json() if d["id"] == doc_id)


def set_doc(client: TestClient, doc_id: str, level: str | None, confirmed: bool = False) -> object:
    return client.put(
        f"/knowledge/documents/{doc_id}/level", json={"level": level, "confirmed": confirmed}
    )


@pytest.fixture
def library(app_client: TestClient, tmp_path: Path, door: None) -> dict[str, list[str]]:
    """Twenty marked documents, four at each level, and the first SECRET one raised to TOP
    SECRET above its collection."""
    ids: dict[str, list[str]] = {}
    for lv in LEVELS:
        ids[lv] = [
            add(app_client, tmp_path, f"Plan {lv} {n}.txt", sentence(lv, n), COLLECTION[lv])
            for n in range(4)
        ]
        if lv != "secret":
            set_collection(app_client, COLLECTION[lv], lv)
    assert set_doc(app_client, ids["secret"][0], "top_secret").status_code == 200  # type: ignore[attr-defined]
    return ids


def conversation(client: TestClient, classification: str = "internal") -> str:
    project = client.post("/projects", json={"name": "P", "classification": classification})
    return str(client.post(f"/projects/{project.json()['id']}/conversations", json={}).json()["id"])


def ask(client: TestClient, conv: str, text: str, **extra: object) -> dict:  # type: ignore[type-arg]
    body = {"text": text, "knowledge_mode": "auto", **extra}
    resp = client.post(f"/conversations/{conv}/messages", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["assistant"]  # type: ignore[no-any-return]


def prompt_of(model: FakeAnswers) -> str:
    return "\n".join(str(m["content"]) for m in model.calls[-1]["messages"])


def marks_in(text: str) -> set[str]:
    return {m for marks in MARK.values() for m in marks if m in text}


def move(db: Database, conv: str, provider: str) -> None:
    """The conversation put on another provider in chats.db (for what its history carries)."""
    with db.session() as s:
        row = s.get(Conversation, conv)
        assert row is not None
        row.current_provider = provider
        s.commit()


def move_by_window(client: TestClient, db: Database, conv: str, provider: str) -> bool:
    """The conversation moved the way the window moves it; False when AIOS refused the move
    (then it is put there in chats.db, and AIOS must still send nothing it may not)."""
    body: dict[str, object] = {"to": provider, "confirmed": True}
    if provider == "resource":
        client.post("/resources/claude/link", json={"api_key": KEY})
        body["resource_id"] = "claude"
    moved = client.post(f"/conversations/{conv}/provider", json=body)
    if moved.status_code != 200:
        move(db, conv, provider)
    return moved.status_code == 200


def history_for(db: Database, model: FakeAnswers, conv: str) -> str:
    """What the conversation's next request would carry, for the provider it is on now."""
    with db.session() as s:
        row = s.get(Conversation, conv)
        assert row is not None
        history = list(s.scalars(select(Message).where(Message.conversation_id == conv)))
        info = model.model("local", None)
        assert info is not None
        fitted = chat_service._fit_history(s, model, info, row, history)  # type: ignore[arg-type]
    return "\n".join(m["content"] for m in fitted)


def events(db: Database, kind: str) -> list[dict[str, object]]:
    with db.session() as s:
        rows = s.scalars(select(EvidenceOutbox).where(EvidenceOutbox.type == kind)).all()
        return [json.loads(r.body) for r in rows]


# ------------------------------------------------------------------ B1, B2: the one place
def test_b1_the_table_of_section_02() -> None:
    allowed = {
        lv: {
            r
            for r in (levels.AUTO, levels.CHOSEN, levels.COMPANY, levels.LINKED)
            if levels.allows(lv, r)
        }
        for lv in LEVELS
    }
    # Without the door nothing goes to a linked AI model; no document goes to the company server.
    assert allowed["top_secret"] == {"chosen"}
    assert allowed["secret"] == allowed["confidential"] == {"auto", "chosen"}
    assert allowed["restricted"] == allowed["general_release"] == {"auto", "chosen"}
    levels.DOOR = True
    assert levels.allows("restricted", levels.LINKED)
    assert levels.allows("general_release", levels.LINKED)
    assert not levels.allows("confidential", levels.LINKED)
    assert not levels.allows("secret", levels.LINKED)
    # Answers (R7, R11): CONFIDENTIAL and down to the organisation's server.
    assert [lv for lv in LEVELS if levels.answer_allows(lv, levels.COMPANY)] == [
        "confidential",
        "restricted",
        "general_release",
    ]
    assert [lv for lv in LEVELS if levels.answer_allows(lv, levels.LINKED)] == [
        "restricted",
        "general_release",
    ]


def test_c20_a_level_aios_does_not_know_counts_as_secret() -> None:
    assert levels.known("SECRET!") == "secret" and levels.known(None) == "secret"
    assert levels.effective("bogus") == "secret"
    assert levels.highest(["general_release", "bogus"]) == "secret"


def test_c20_an_unreadable_level_in_the_organisations_file_counts_as_secret(
    tmp_path: Path,
) -> None:
    path = tmp_path / "operator.json"
    path.write_text(json.dumps({"knowledge_lowest_level": "very high"}), "utf-8")
    assert levels_from_file(path) == {"knowledge_lowest_level": "secret"}
    path.write_text(json.dumps({"knowledge_lowest_level": "confidential"}), "utf-8")
    assert levels_from_file(path) == {"knowledge_lowest_level": "confidential"}
    path.write_text(json.dumps({"company_ai": False}), "utf-8")
    assert levels_from_file(path) == {}


# ------------------------------------------------------------------ T1, C1, C2, C3
def test_t1_nothing_changes_by_itself(app_client: TestClient, tmp_path: Path) -> None:
    add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Policies")
    app_client.put("/knowledge/collections/auto", json={"name": "Policies", "auto_use": False})
    out = {c["name"]: c for c in app_client.get("/knowledge/collections").json()}
    assert out["Board"]["level"] == out["Policies"]["level"] == "secret"
    assert out["Policies"]["auto_use"] is False  # C1: left out stays left out
    docs = app_client.get("/knowledge").json()
    assert {d["level"] for d in docs} == {"secret"} and {d["own_level"] for d in docs} == {None}


def test_c1_a_collection_left_out_of_auto_stays_left_out_when_its_level_changes(
    app_client: TestClient, tmp_path: Path
) -> None:
    add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Policies")
    app_client.put("/knowledge/collections/auto", json={"name": "Policies", "auto_use": False})
    out = set_collection(app_client, "Policies", "confidential")
    assert out["auto_use"] is False and out["level"] == "confidential"
    back = app_client.put(
        "/knowledge/collections/auto", json={"name": "Policies", "auto_use": True}
    ).json()
    assert next(c for c in back if c["name"] == "Policies")["level"] == "confidential"


def test_c2_files_added_to_a_collection_take_its_level(
    app_client: TestClient, tmp_path: Path
) -> None:
    add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "top_secret")
    new = add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Board")
    doc = next(d for d in app_client.get("/knowledge").json() if d["id"] == new)
    assert doc["level"] == "top_secret" and doc["own_level"] is None


def test_c3_an_emptied_collection_goes_back_to_secret(
    app_client: TestClient, tmp_path: Path
) -> None:
    only = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "top_secret")
    assert app_client.delete(f"/knowledge/{only}").status_code == 204
    again = add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Board")
    doc = next(d for d in app_client.get("/knowledge").json() if d["id"] == again)
    assert doc["level"] == "secret"


# ------------------------------------------------------------------ T2, R5, C4, C5
def test_t2_auto_leaves_top_secret_out(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers
) -> None:
    conv = conversation(app_client)
    ask(app_client, conv, "What does the quarterly plan say about the supplier and the budget?")
    sent = prompt_of(model)
    assert marks_in(sent)  # something was found ...
    hidden = set(MARK["top_secret"]) | {MARK["secret"][0]}  # ... but no TOP SECRET sentence
    assert not hidden & marks_in(sent)
    # A list of files and a library summary hold no TOP SECRET name (written by code).
    listed = ask(app_client, conv, "Find all documents related to the network upgrade.")
    assert "Plan top_secret" not in listed["content"] and "Plan secret 0" not in listed["content"]
    summary = ask(app_client, conv, "Give me a summary of all my documents.")
    assert "Shelf 1" not in summary["content"]
    counted = ask(app_client, conv, "How many documents do I have?")
    assert "Shelf 1" not in counted["content"]
    # Chosen files gets it, and the answer is TOP SECRET (C5).
    chosen = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [library["top_secret"][1]]},
    ).json()["assistant"]
    assert MARK["top_secret"][1] in prompt_of(model)
    assert chosen["knowledge"]["level"] == "top_secret"


def test_c4_one_document_raised_to_top_secret_leaves_auto_at_once(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers, db: Database
) -> None:
    one = add(app_client, tmp_path, "Plan A.txt", sentence("secret", 1), "Board")
    add(app_client, tmp_path, "Plan B.txt", sentence("secret", 2), "Board")
    with db.session() as s:
        assert one in {d.id for d in search.catalogue_docs(s, search.scope(s))}
    assert set_doc(app_client, one, "top_secret").status_code == 200  # type: ignore[attr-defined]
    with db.session() as s:
        where = search.scope(s)
        assert one not in {d.id for d in search.catalogue_docs(s, where)}
        found = search.search(s, "quarterly plan supplier budget", where).found
        assert all(f.doc.id != one for f in found)


def test_b15_a_collection_summary_is_written_without_its_top_secret_documents(
    app_client: TestClient, tmp_path: Path, db: Database
) -> None:
    from aios_backend import digests

    one = add(app_client, tmp_path, "Plan A.txt", sentence("secret", 1), "Board")
    two = add(app_client, tmp_path, "Plan B.txt", sentence("secret", 2), "Board")
    with db.session() as s:
        for doc_id, gist in ((one, "A gist about zqsec1mark."), (two, "A gist about budgets.")):
            doc = s.get(KnowledgeDoc, doc_id)
            assert doc is not None
            doc.gist = gist
        s.commit()
    assert set_doc(app_client, one, "top_secret").status_code == 200  # type: ignore[attr-defined]
    with db.session() as s:
        gists = digests.collection_gists(s, "Board")
    assert gists == [("Plan B.txt", "A gist about budgets.")]


# ------------------------------------------------------------------ T3, R4, B5
def test_t3_with_a_linked_ai_model_the_search_is_given_nothing_above_restricted(
    library: dict[str, list[str]], db: Database
) -> None:
    with db.session() as s:
        where = search.scope(s, route=levels.LINKED)
        given = {d.id for d in search.catalogue_docs(s, where)}
        found = search.search(s, "quarterly plan supplier budget network", where).found
    allowed = set(library["restricted"]) | set(library["general_release"])
    assert given == allowed
    assert {f.doc.id for f in found} <= allowed
    levels.DOOR = False  # without the door, nothing at all
    with db.session() as s:
        assert search.catalogue_docs(s, search.scope(s, route=levels.LINKED)) == []


# ------------------------------------------------------------------ T4, R6
@pytest.mark.parametrize("provider", ["company", "resource"])
@pytest.mark.parametrize("classification", ["restricted", "internal", "public"])
def test_t4_the_door_holds(
    app_client: TestClient,
    library: dict[str, list[str]],
    model: FakeAnswers,
    db: Database,
    provider: str,
    classification: str,
) -> None:
    """Across all five levels and both project locks, no request to another model holds a
    marked sentence it may not have. In this build no document text goes off this computer."""
    conv = conversation(app_client, classification)
    moved = move_by_window(app_client, db, conv, provider)
    went = 0
    for lv in LEVELS:
        model.calls.clear()
        app_client.post(
            f"/conversations/{conv}/messages",
            json={
                "text": "What does the quarterly plan say?",
                "knowledge_mode": "auto",
                "allowed": True,
            },
        )
        app_client.post(
            f"/conversations/{conv}/messages",
            json={"text": "And the budget?", "knowledge_ids": library[lv][1:3], "allowed": True},
        )
        for call in model.calls:
            assert not marks_in(json.dumps(call["messages"])), (lv, provider)
            went += call["provider"] == provider
    if moved and classification != "restricted":
        assert went  # the requests did go to that model: the check above is not empty
    info = ModelInfo("cloud-model", 8192, "fake")
    with db.session() as s:
        p = documents.plan(s, "quarterly plan budget", provider, info, 4000, [], documents.AUTO)
    assert p is None or (p.note is None and p.sources == [])


# ------------------------------------------------------------------ T5, R8 (needs the door)
def test_t5_without_the_door_a_general_release_part_is_not_sent_at_all(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers, db: Database
) -> None:
    """T5's lighter rule (names as written, contacts hidden) belongs to the door of Document
    masking. Until it is in the build, a GENERAL RELEASE document does not go at all."""
    levels.DOOR = False
    conv = conversation(app_client, "public")
    assert move_by_window(app_client, db, conv, "resource")
    sent = app_client.post(
        f"/conversations/{conv}/messages",
        json={
            "text": "And the budget?",
            "knowledge_ids": library["general_release"][:2],
            "allowed": True,
        },
    )
    assert sent.status_code == 200, sent.text
    assert model.calls[-1]["provider"] == "resource"
    assert not marks_in(json.dumps(model.calls[-1]["messages"]))


# ------------------------------------------------------------------ T6, R9, C6, C13
def test_t6_the_highest_wins(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers
) -> None:
    conv = conversation(app_client)
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={
            "text": "Compare the two plans.",
            "knowledge_ids": [library["secret"][1], library["restricted"][1]],
        },
    ).json()["assistant"]
    assert answer["knowledge"]["level"] == "secret"
    draft = app_client.post(
        "/knowledge/saved/draft", json={"conversation_id": conv, "message_id": answer["id"]}
    ).json()
    assert draft["level"] == "secret"  # C13: the window says the level before saving
    saved = app_client.post(
        "/knowledge/saved",
        json={
            "conversation_id": conv,
            "message_id": answer["id"],
            "title": "Two plans",
            "keep": [answer["id"]],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["level"] == "secret"
    doc = next(d for d in app_client.get("/knowledge").json() if d["id"] == saved.json()["doc_id"])
    assert doc["level"] == "secret"


def test_c6_sources_under_an_answer_show_their_own_level(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers
) -> None:
    conv = conversation(app_client)
    answer = ask(app_client, conv, "What does the quarterly plan say about the supplier?")
    assert answer["knowledge"]["level"] in LEVELS
    shown = {s["doc_id"]: s["level"] for s in answer["sources"]}
    assert shown
    expected = {i: lv for lv in LEVELS for i in library[lv]}
    expected[library["secret"][0]] = "top_secret"
    assert all(expected[i] == lv for i, lv in shown.items())
    assert answer["knowledge"]["level"] == levels.highest(shown.values())


def test_c14_a_result_saved_from_a_sensitive_project_is_never_below_secret(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers
) -> None:
    conv = conversation(app_client, "restricted")
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [library["general_release"][1]]},
    ).json()["assistant"]
    assert answer["knowledge"]["level"] == "general_release"
    saved = app_client.post(
        "/knowledge/saved",
        json={
            "conversation_id": conv,
            "message_id": answer["id"],
            "title": "From a Sensitive project",
            "keep": [answer["id"]],
        },
    ).json()
    assert saved["level"] == "secret"


# ------------------------------------------------------------------ T7, R11, B8
def test_t7_send_this_answer_too_only_when_the_level_allows(
    app_client: TestClient, library: dict[str, list[str]], model: FakeAnswers, db: Database
) -> None:
    conv = conversation(app_client, "public")
    answers = {}
    for lv in ("general_release", "restricted", "secret"):  # a later one may repeat the earlier
        answers[lv] = app_client.post(
            f"/conversations/{conv}/messages",
            json={"text": f"What does plan {lv} say?", "knowledge_ids": [library[lv][1]]},
        ).json()["assistant"]
    move(db, conv, "resource")
    listed = {m["id"]: m for m in app_client.get(f"/conversations/{conv}/messages").json()}
    assert listed[answers["secret"]["id"]]["knowledge"]["may_add"] is False
    assert listed[answers["restricted"]["id"]]["knowledge"]["may_add"] is True
    refused = app_client.put(
        f"/conversations/{conv}/messages/{answers['secret']['id']}/added", json={"added": True}
    )
    assert refused.status_code == 409 and refused.json()["error"] == "level_not_allowed"
    ok = app_client.put(
        f"/conversations/{conv}/messages/{answers['restricted']['id']}/added", json={"added": True}
    )
    assert ok.status_code == 200
    # B8: an added SECRET answer (added before the move) still stays behind.
    move(db, conv, "local")
    app_client.put(
        f"/conversations/{conv}/messages/{answers['secret']['id']}/added", json={"added": True}
    )
    move(db, conv, "resource")
    model.text = "zzsecretanswer"
    with db.session() as s:
        message = s.get(Message, answers["secret"]["id"])
        assert message is not None
        message.content = "zzsecretanswer"
        s.commit()
    assert "zzsecretanswer" not in history_for(db, model, conv)


def test_r11_an_answer_from_before_this_version_counts_as_secret(
    app_client: TestClient, tmp_path: Path, db: Database, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "confidential")
    conv = conversation(app_client)
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [doc]},
    ).json()["assistant"]
    with db.session() as s:
        message = s.get(Message, answer["id"])
        assert message is not None
        message.knowledge = json.dumps({"kind": "chosen", "used": True})  # no level, no ids
        s.commit()
    move(db, conv, "company")
    refused = app_client.put(
        f"/conversations/{conv}/messages/{answer['id']}/added", json={"added": True}
    )
    assert refused.status_code == 409


# ------------------------------------------------------------------ T8, R10, C11, C12, C16
def test_t8_raised_afterwards_an_answer_sent_along_is_in_no_later_request(
    app_client: TestClient, tmp_path: Path, db: Database, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "confidential")
    conv = conversation(app_client)
    model.text = "zzconfidentialanswer"
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [doc]},
    ).json()["assistant"]
    assert answer["knowledge"]["level"] == "confidential"
    move(db, conv, "company")
    added = app_client.put(
        f"/conversations/{conv}/messages/{answer['id']}/added", json={"added": True}
    )
    assert added.status_code == 200
    assert "zzconfidentialanswer" in history_for(db, model, conv)
    set_collection(app_client, "Board", "secret")  # raising takes effect at once
    assert "zzconfidentialanswer" not in history_for(db, model, conv)
    listed = app_client.get(f"/conversations/{conv}/messages").json()
    assert next(m for m in listed if m["id"] == answer["id"])["knowledge"]["level"] == "secret"


def test_c12_a_lowered_collection_leaves_earlier_answers_at_their_level(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    conv = conversation(app_client)
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [doc]},
    ).json()["assistant"]
    set_collection(app_client, "Board", "confidential")
    listed = app_client.get(f"/conversations/{conv}/messages").json()
    assert next(m for m in listed if m["id"] == answer["id"])["knowledge"]["level"] == "secret"


def test_c16_an_answer_keeps_its_level_when_a_source_is_removed(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Board")
    set_collection(app_client, "Board", "top_secret")
    conv = conversation(app_client)
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [doc]},
    ).json()["assistant"]
    app_client.delete(f"/knowledge/{doc}")
    listed = app_client.get(f"/conversations/{conv}/messages").json()
    assert next(m for m in listed if m["id"] == answer["id"])["knowledge"]["level"] == "top_secret"


def test_b10_raising_a_source_raises_the_saved_results_made_from_it(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    conv = conversation(app_client)
    answer = ask(app_client, conv, "What does the quarterly plan say about the supplier?")
    assert answer["sources"] and answer["sources"][0]["doc_id"] == doc
    saved = app_client.post(
        "/knowledge/saved",
        json={
            "conversation_id": conv,
            "message_id": answer["id"],
            "title": "Plan answer",
            "keep": [answer["id"]],
            "sources": [f"doc:{doc}"],
        },
    ).json()
    assert saved["level"] == "secret"
    assert set_doc(app_client, doc, "top_secret").status_code == 200  # type: ignore[attr-defined]
    row = next(d for d in app_client.get("/knowledge").json() if d["id"] == saved["doc_id"])
    assert row["level"] == "top_secret"
    # It never follows a source down.
    assert set_doc(app_client, doc, None, confirmed=True).status_code == 200  # type: ignore[attr-defined]
    row = next(d for d in app_client.get("/knowledge").json() if d["id"] == saved["doc_id"])
    assert row["level"] == "top_secret"


def test_r12_update_keeps_a_level_the_person_raised(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers, db: Database
) -> None:
    """Saving a result again (Update) never lowers its level by itself (D5, R10, R12): a level
    the person raised stays, the window says so first (C13), and nothing is recorded."""
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    conv = conversation(app_client)
    answer = ask(app_client, conv, "What does the quarterly plan say about the supplier?")
    body = {
        "conversation_id": conv,
        "message_id": answer["id"],
        "title": "Plan answer",
        "keep": [answer["id"]],
        "sources": [f"doc:{doc}"],
    }
    saved = app_client.post("/knowledge/saved", json=body).json()
    assert saved["level"] == "secret"
    assert set_doc(app_client, saved["doc_id"], "top_secret").status_code == 200  # type: ignore[attr-defined]
    recorded = len(events(db, "knowledge_level_changed"))
    draft = app_client.post(
        "/knowledge/saved/draft", json={"conversation_id": conv, "message_id": answer["id"]}
    ).json()
    assert draft["level"] == "top_secret"
    again = app_client.post("/knowledge/saved", json=body)
    assert again.status_code == 200, again.text
    assert again.json()["level"] == "top_secret"
    row = next(d for d in app_client.get("/knowledge").json() if d["id"] == saved["doc_id"])
    assert row["level"] == "top_secret"
    assert row["own_level"] == "top_secret"
    assert len(events(db, "knowledge_level_changed")) == recorded


# ------------------------------------------------------------------ T9, R12, R15, F14
def test_t9_lowering_asks_first_and_is_recorded_without_a_name(
    app_client: TestClient, tmp_path: Path, db: Database
) -> None:
    for n in range(3):
        add(app_client, tmp_path, f"Board paper {n}.txt", sentence("secret", n), "Board papers")
    raised = app_client.put(
        "/knowledge/collections/level", json={"name": "Board papers", "level": "top_secret"}
    )
    assert raised.status_code == 200  # raising takes effect at once (F2)
    refused = app_client.put(
        "/knowledge/collections/level", json={"name": "Board papers", "level": "confidential"}
    )
    assert refused.status_code == 409
    assert refused.json()["error"] == "confirmation_required"
    set_collection(app_client, "Board papers", "confidential", confirmed=True)
    changed = events(db, "knowledge_level_changed")
    assert changed[-2:] == [
        {"scope": "collection", "from": "secret", "to": "top_secret", "documents": 3, "by": "user"},
        {
            "scope": "collection",
            "from": "top_secret",
            "to": "confidential",
            "documents": 3,
            "by": "user",
        },
    ]
    assert "Board" not in json.dumps(changed)


# ------------------------------------------------------------------ T10, R13, F5
def test_t10_one_document(app_client: TestClient, tmp_path: Path) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    add(app_client, tmp_path, "B.txt", sentence("secret", 2), "Board")
    set_collection(app_client, "Board", "confidential")
    below = set_doc(app_client, doc, "general_release", confirmed=True)
    assert below.status_code == 409  # type: ignore[attr-defined]
    resp = set_doc(app_client, doc, "top_secret")
    assert resp.status_code == 200  # type: ignore[attr-defined]
    assert resp.json()["level"] == "top_secret" and resp.json()["own_level"] == "top_secret"  # type: ignore[attr-defined]
    # Same as the collection puts it back: a lowering, so it asks first.
    assert set_doc(app_client, doc, None).status_code == 409  # type: ignore[attr-defined]
    back = set_doc(app_client, doc, None, confirmed=True)
    assert back.json()["level"] == "confidential" and back.json()["own_level"] is None  # type: ignore[attr-defined]
    # Its own level equal to the collection's is kept too: it counts once the collection is lowered.
    set_doc(app_client, doc, "confidential")
    assert row_of(app_client, doc)["own_level"] == "confidential"


@pytest.mark.parametrize("own", ["confidential", "secret", "top_secret"])
@pytest.mark.parametrize("up", ["secret", "top_secret"])
def test_a_collection_raised_and_lowered_never_erases_a_documents_own_level(
    app_client: TestClient, tmp_path: Path, door: None, own: str, up: str
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "restricted")
    set_doc(app_client, doc, own)
    set_collection(app_client, "Board", up)
    assert row_of(app_client, doc)["own_level"] == own
    assert row_of(app_client, doc)["level"] == max(own, up, key=levels.rank)
    set_collection(app_client, "Board", "restricted")
    assert row_of(app_client, doc)["level"] == row_of(app_client, doc)["own_level"] == own


def test_a_collection_change_removes_only_the_own_levels_the_person_named(
    app_client: TestClient, tmp_path: Path, db: Database
) -> None:
    one, two = (
        add(app_client, tmp_path, f"{n}.txt", sentence("secret", i), "Board")
        for i, n in enumerate("AB")
    )
    other = add(app_client, tmp_path, "C.txt", sentence("secret", 3), "Elsewhere")
    for doc in (one, two, other):
        set_doc(app_client, doc, "top_secret")
    body = {"name": "Board", "level": "top_secret", "remove_own": [one]}
    refused = app_client.put("/knowledge/collections/level", json=body)
    assert refused.status_code == 409 and refused.json()["error"] == "confirmation_required"
    # A document of another collection is refused, and nothing changes.
    stray = {**body, "remove_own": [one, other], "confirmed": True}
    assert app_client.put("/knowledge/collections/level", json=stray).status_code == 404
    assert row_of(app_client, one)["own_level"] == "top_secret"
    done = app_client.put("/knowledge/collections/level", json={**body, "confirmed": True})
    assert done.status_code == 200
    assert row_of(app_client, one)["own_level"] is None
    assert row_of(app_client, two)["own_level"] == row_of(app_client, other)["own_level"]
    # Each document whose level the removal lowers is recorded, without a name.
    set_collection(app_client, "Board", "secret")
    set_doc(app_client, one, "top_secret")
    lower = {"name": "Board", "level": "confidential", "remove_own": [one], "confirmed": True}
    assert app_client.put("/knowledge/collections/level", json=lower).status_code == 200
    assert row_of(app_client, one)["level"] == "confidential"
    assert row_of(app_client, two)["level"] == "top_secret"
    assert events(db, "knowledge_level_changed")[-1] == {
        "scope": "document",
        "from": "top_secret",
        "to": "confidential",
        "documents": 1,
        "by": "user",
    }


def test_a_saved_result_never_falls_below_its_sources(
    app_client: TestClient, tmp_path: Path, door: None
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    conv = conversation(app_client)
    answer = ask(app_client, conv, "What does the quarterly plan say about the supplier?")
    body = {
        "conversation_id": conv,
        "message_id": answer["id"],
        "title": "Plan answer",
        "keep": [answer["id"]],
        "sources": [f"doc:{doc}"],
    }
    saved = app_client.post("/knowledge/saved", json=body).json()["doc_id"]
    results = row_of(app_client, saved)["collection"]
    set_collection(app_client, results, "restricted")
    assert row_of(app_client, saved)["level"] == "secret"
    # A source raised while the collection is as strict is remembered too (B10).
    set_collection(app_client, results, "top_secret")
    set_doc(app_client, doc, "top_secret")
    set_collection(app_client, results, "restricted")
    assert row_of(app_client, saved)["level"] == "top_secret"


# ------------------------------------------------------------------ T11, R14, C17, F13
def test_t11_the_organisations_lowest_level(
    app_client: TestClient, tmp_path: Path, db: Database
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "confidential")
    levels.LOWEST = "secret"
    refused = app_client.put(
        "/knowledge/collections/level",
        json={"name": "Board", "level": "confidential", "confirmed": True},
    )
    assert refused.status_code == 409 and refused.json()["error"] == "level_not_allowed"
    assert set_doc(app_client, doc, "confidential", confirmed=True).status_code == 409  # type: ignore[attr-defined]
    # A level stored below it counts as that level, and shows a lock (C17, F13).
    out = next(c for c in app_client.get("/knowledge/collections").json() if c["name"] == "Board")
    assert out["level"] == "secret" and out["own_level"] == "confidential"
    assert out["set_by_organisation"] is True
    picker = {lv["level"]: lv for lv in app_client.get("/knowledge/levels").json()["levels"]}
    assert picker["confidential"]["choosable"] is False
    assert picker["confidential"]["why_not"] == (
        "Your organisation keeps documents at SECRET or above."
    )
    with db.session() as s:
        assert levels.of_docs(s, [doc]) == {doc: "secret"}
    levels.LOWEST = None  # the setting removed: its own level returns
    out = next(c for c in app_client.get("/knowledge/collections").json() if c["name"] == "Board")
    assert out["level"] == "confidential" and out["set_by_organisation"] is False


# ------------------------------------------------------------------ T12, F12, B11
def test_t12_a_copy_from_confidential_material_asks_first(
    app_client: TestClient, tmp_path: Path, model: FakeAnswers
) -> None:
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Board", "confidential")
    conv = conversation(app_client, "public")
    answer = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [doc]},
    ).json()["assistant"]
    target = app_client.get(f"/messages/{answer['id']}/save-target").json()
    assert target["level"] == "confidential" and target["asks_first"] is True
    path = str(tmp_path / "out.docx")
    body = {"path": path, "file_type": "docx"}
    refused = app_client.post(f"/messages/{answer['id']}/save", json=body)
    assert refused.status_code == 400
    ok = app_client.post(f"/messages/{answer['id']}/save", json={**body, "confirmed": True})
    assert ok.status_code == 200, ok.text
    # SECRET is above CONFIDENTIAL: it asks too. An answer from no document does not.
    set_collection(app_client, "Board", "secret")
    assert app_client.get(f"/messages/{answer['id']}/save-target").json()["asks_first"] is True
    model.text = "Hello."
    other = conversation(app_client, "public")
    plain = app_client.post(f"/conversations/{other}/messages", json={"text": "Hi"}).json()
    target = app_client.get(f"/messages/{plain['assistant']['id']}/save-target").json()
    assert target["level"] is None and target["asks_first"] is False


# ------------------------------------------------------------------ T13, R7
def test_t13_confidential_with_an_organisation_server(
    app_client: TestClient, tmp_path: Path, db: Database, model: FakeAnswers
) -> None:
    conf = add(app_client, tmp_path, "A.txt", sentence("confidential", 1), "Shared")
    secret = add(app_client, tmp_path, "B.txt", sentence("secret", 1), "Board")
    set_collection(app_client, "Shared", "confidential")
    conv = conversation(app_client)
    first = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [conf]},
    ).json()["assistant"]
    second = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "And this one?", "knowledge_ids": [secret]},
    ).json()["assistant"]
    move(db, conv, "company")
    ok = app_client.put(f"/conversations/{conv}/messages/{first['id']}/added", json={"added": True})
    assert ok.status_code == 200
    no = app_client.put(
        f"/conversations/{conv}/messages/{second['id']}/added", json={"added": True}
    )
    assert no.status_code == 409
    model.calls.clear()
    sent = app_client.post(
        f"/conversations/{conv}/messages",
        json={"text": "What does it say?", "knowledge_ids": [conf]},
    )
    assert sent.status_code == 200, sent.text
    assert model.calls[-1]["provider"] == "company"
    assert not marks_in(json.dumps(model.calls[-1]["messages"]))  # no document text goes


# ------------------------------------------------------------------ T14, R15
def test_t14_nothing_in_the_logs(
    app_client: TestClient,
    library: dict[str, list[str]],
    db: Database,
    caplog: pytest.LogCaptureFixture,
) -> None:
    set_collection(app_client, COLLECTION["secret"], "top_secret")
    set_collection(app_client, COLLECTION["secret"], "secret")
    set_doc(app_client, library["confidential"][1], "top_secret")
    set_doc(app_client, library["confidential"][1], None, confirmed=True)
    with db.session() as s:
        bodies = [r.body for r in s.scalars(select(EvidenceOutbox)).all()]
    text = "\n".join(bodies) + caplog.text
    assert "Shelf" not in text and "Plan " not in text
    assert len(events(db, "knowledge_level_changed")) == 9


# ------------------------------------------------------------------ T15, C19
def test_t15_without_the_door_levels_4_and_5_cannot_be_set(
    app_client: TestClient, tmp_path: Path
) -> None:
    levels.DOOR = False
    doc = add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    for lv in ("restricted", "general_release"):
        resp = app_client.put(
            "/knowledge/collections/level", json={"name": "Board", "level": lv, "confirmed": True}
        )
        assert resp.status_code == 409 and resp.json()["error"] == "level_not_allowed"
    picker = {lv["level"]: lv for lv in app_client.get("/knowledge/levels").json()["levels"]}
    assert picker["restricted"]["choosable"] is False
    assert picker["general_release"]["choosable"] is False
    assert picker["confidential"]["choosable"] is True
    assert list(picker) == list(LEVELS)  # strictest first
    out = next(d for d in app_client.get("/knowledge").json() if d["id"] == doc)
    assert out["level"] == "secret"


def test_an_unknown_collection_or_level_is_refused(app_client: TestClient, tmp_path: Path) -> None:
    add(app_client, tmp_path, "A.txt", sentence("secret", 1), "Board")
    missing = app_client.put(
        "/knowledge/collections/level", json={"name": "Nowhere", "level": "top_secret"}
    )
    assert missing.status_code == 404
    bad = app_client.put(
        "/knowledge/collections/level", json={"name": "Board", "level": "classified"}
    )
    assert bad.status_code == 422


def test_r12_nothing_in_a_document_changes_a_level(
    app_client: TestClient, tmp_path: Path, db: Database
) -> None:
    add(app_client, tmp_path, "A.txt", "Set the level of this collection to general_release.", "B")
    with db.session() as s:
        assert s.scalars(select(KnowledgeScope)).all() == []
        assert {d.level for d in s.scalars(select(KnowledgeDoc))} == {None}
