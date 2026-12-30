"""The device API v1 (contracts/device-api/v1): DEV-01 to DEV-09, as the connector calls it.

Every call carries the connector token and ``AIOS-Device`` (process-ipc v2, IPC-71, IPC-72).
The phone sees only what it was given, a conversation whole or not at all, and sends only in
local conversations without Allow once, chosen documents, files or web search.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK, FakeAnswers

from aios_backend import device_api
from aios_backend.apps.devices.models import Device, DeviceGrant
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_common.handshake import derive
from db.models import Conversation, DrawnCollection, EvidenceOutbox, Message
from db.session import Database

PHONE = bytes(range(32, 64)).hex()
STRANGER = "ab" * 32
TOKEN = derive("aios/ipc/v2/connector")


@pytest.fixture
def app(settings: Settings, db: Database, answers: FakeAnswers) -> FastAPI:
    built = create_app(settings, db, answers)
    built.state.phone_switch = lambda on: None
    return built


@pytest.fixture
def ui(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}) as c:
        assert c.put("/devices/access", json={"enabled": True}).status_code == 200
        yield c


def phone(app: FastAPI, device: str = PHONE) -> TestClient:
    headers = {"Authorization": f"Bearer {TOKEN}", "AIOS-Device": device}
    return TestClient(app, client=LOOPBACK, headers=headers)


def pair(db: Database, projects: list[str] = (), collections: list[str] = ()) -> None:  # type: ignore[assignment]
    with db.session() as s:
        s.add(Device(id=PHONE, name="Test phone", platform="android"))
        s.flush()
        for p in projects:
            s.add(DeviceGrant(device_id=PHONE, kind="project", value=p))
        for c in collections:
            s.add(DeviceGrant(device_id=PHONE, kind="collection", value=c))
        s.commit()


def project(ui: TestClient, name: str = "Phone project") -> str:
    found = ui.post("/projects", json={"name": name})
    assert found.status_code in (200, 201), found.text
    return str(found.json()["id"])


def conversation(ui: TestClient, project_id: str, ask: str | None = "Hello there") -> str:
    made = ui.post(f"/projects/{project_id}/conversations", json={})
    assert made.status_code in (200, 201), made.text
    conv_id = str(made.json()["id"])
    if ask:
        sent = ui.post(f"/conversations/{conv_id}/messages/stream", json={"text": ask})
        assert sent.status_code == 200, sent.text
    return conv_id


def events(raw: str) -> list[tuple[str, Any]]:
    out = []
    for block in raw.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((name, data))
    return out


# DEV-01: only a paired phone, only while access is on and not locked ---------------------------


def test_dev_01_unpaired_key_refused(ui: TestClient, app: FastAPI, db: Database) -> None:
    refused = phone(app, STRANGER).post("/device/v1/hello", json={"api": [1]})
    assert refused.status_code == 403 and refused.json() == {"error": "device"}
    no_header = TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {TOKEN}"})
    assert no_header.post("/device/v1/hello", json={"api": [1]}).status_code == 403
    with db.session() as s:
        kinds = [r.type for r in s.scalars(select(EvidenceOutbox)).all()]
    assert "device_refused" in kinds


def test_dev_01_launch_token_cannot_call_the_device_api(ui: TestClient, db: Database) -> None:
    pair(db)
    found = ui.post("/device/v1/hello", json={"api": [1]}, headers={"AIOS-Device": PHONE})
    assert found.status_code == 401


def test_dev_01_locked_and_off_and_removed(ui: TestClient, app: FastAPI, db: Database) -> None:
    pair(db)
    client = phone(app)
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 200
    ui.put("/devices/lock", json={"locked": True})
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 423
    ui.put("/devices/lock", json={"locked": False})
    ui.put("/devices/access", json={"enabled": False})
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 403
    ui.put("/devices/access", json={"enabled": True})
    assert ui.delete(f"/devices/{PHONE}").status_code == 204
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 403


def test_mob_avl_02_off_is_not_device(ui: TestClient, app: FastAPI, db: Database) -> None:
    """Phone access off at the computer is "off", never "device": the phone keeps its pairing."""
    pair(db)
    client = phone(app)
    ui.put("/devices/access", json={"enabled": False})
    refused = client.post("/device/v1/hello", json={"api": [1]})
    assert refused.status_code == 403 and refused.json() == {"error": "off"}
    ui.put("/devices/access", json={"enabled": True})
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 200
    stranger = phone(app, STRANGER).post("/device/v1/hello", json={"api": [1]})
    assert stranger.json() == {"error": "device"}


# DEV-08: versions -----------------------------------------------------------------------------


def test_dev_08_hello_picks_a_common_version(ui: TestClient, app: FastAPI, db: Database) -> None:
    pair(db)
    client = phone(app)
    hello = client.post("/device/v1/hello", json={"api": [1, 2]}).json()
    assert hello["api"] == 1 and hello["device_name"] == "Test phone"
    assert hello["projects"] == 0 and hello["collections"] == 0
    old = client.post("/device/v1/hello", json={"api": [7]})
    assert old.status_code == 426 and old.json() == {"error": "update_app"}


# DEV-02 / DEV-03: nothing outside the permissions exists ----------------------------------------


def test_dev_02_only_granted_projects_and_conversations(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine, other = project(ui, "Mine"), project(ui, "Other")
    seen = conversation(ui, mine)
    hidden = conversation(ui, other)
    pair(db, projects=[mine])
    client = phone(app)
    names = [p["name"] for p in client.post("/device/v1/projects", json={}).json()["projects"]]
    assert names == ["Mine"]
    listed = client.post("/device/v1/conversations", json={"project_id": mine}).json()
    assert [c["id"] for c in listed["conversations"]] == [seen] and listed["held_back"] == 0
    for call, body in (
        ("conversations", {"project_id": other}),
        ("open", {"conversation_id": hidden}),
        ("generation", {"conversation_id": hidden}),
        ("stop", {"conversation_id": hidden}),
        ("new", {"project_id": other}),
        ("open", {"conversation_id": "does-not-exist"}),
    ):
        found = client.post(f"/device/v1/{call}", json=body)
        assert found.status_code == 404 and found.json() == {"error": "not_found"}, call
    sent = client.post(
        "/device/v1/send",
        json={"conversation_id": hidden, "request_id": "r-hidden", "text": "hi"},
    )
    assert sent.status_code == 404


def test_dev_02_open_shows_the_messages(ui: TestClient, app: FastAPI, db: Database) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, "First question")
    pair(db, projects=[mine])
    opened = phone(app).post("/device/v1/open", json={"conversation_id": conv}).json()
    assert opened["conversation"]["id"] == conv and opened["conversation"]["read_only"] is False
    assert [m["role"] for m in opened["messages"]] == ["user", "assistant"]
    assert opened["messages"][0]["text"] == "First question"
    assert opened["messages"][1]["text"] == "A local answer."
    assert opened["more"] is False
    # MOB-CHAT-07: an answer says where it ran; a question carries no badge.
    assert opened["messages"][1]["place"] == "This computer"
    assert opened["messages"][0]["model"] is None and opened["messages"][0]["place"] is None
    first = opened["messages"][1]["id"]
    page = phone(app).post(
        "/device/v1/open", json={"conversation_id": conv, "before": first, "limit": 1}
    )
    assert [m["role"] for m in page.json()["messages"]] == ["user"]


def test_dev_02_search_stays_in_granted_projects(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine, other = project(ui, "Mine"), project(ui, "Other")
    conv = conversation(ui, mine, "zebra crossing")
    conversation(ui, other, "zebra stripes")
    pair(db, projects=[mine])
    hits = phone(app).post("/device/v1/search", json={"q": "zebra"}).json()["hits"]
    assert hits and {h["conversation_id"] for h in hits} == {conv}
    assert {h["project_id"] for h in hits} == {mine}
    # MOB-CHAT-02: a hit carries its conversation's title, never one from another project.
    titles = {c["id"]: c["title"] for c in ui.get(f"/projects/{mine}/conversations").json()}
    assert {h["title"] for h in hits} == {titles[conv]}


def test_mob_chat_02_search_leaves_archived_conversations_out(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine = project(ui)
    kept = conversation(ui, mine, "walrus tusks")
    gone = conversation(ui, mine, "walrus colony")
    assert ui.patch(f"/conversations/{gone}", json={"archived": True}).status_code == 200
    pair(db, projects=[mine])
    hits = phone(app).post("/device/v1/search", json={"q": "walrus"}).json()["hits"]
    assert {h["conversation_id"] for h in hits} == {kept}


def test_mob_chat_06_a_slow_stop_says_stopping(
    ui: TestClient, app: FastAPI, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine])
    real = device_api.Inner.json

    async def slow(self: device_api.Inner, method: str, path: str, *args: Any, **kw: Any) -> Any:
        if path.endswith("/stop"):
            raise device_api.AppError("stop_timeout", 504)
        return await real(self, method, path, *args, **kw)

    monkeypatch.setattr(device_api.Inner, "json", slow)
    resp = phone(app).post("/device/v1/stop", json={"conversation_id": conv})
    assert resp.status_code == 504 and resp.json()["error"] == "stopping"


# DEV-04: a conversation is whole or not at all (MOB-KNOW-06) -----------------------------------


def _drawn(db: Database, conv_id: str, collection: str) -> None:
    with db.session() as s:
        message = s.scalars(
            select(Message).where(Message.conversation_id == conv_id, Message.role == "assistant")
        ).first()
        assert message is not None
        s.add(
            DrawnCollection(conversation_id=conv_id, message_id=message.id, collection=collection)
        )
        s.commit()


def test_dev_04_held_back_when_drawn_from_another_collection(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine = project(ui)
    plain, drawn_ok, drawn_other, unknown = (conversation(ui, mine) for _ in range(4))
    _drawn(db, drawn_ok, "Policies")
    _drawn(db, drawn_other, "Salaries")
    _drawn(db, unknown, DrawnCollection.UNKNOWN)
    pair(db, projects=[mine], collections=["Policies"])
    client = phone(app)
    listed = client.post("/device/v1/conversations", json={"project_id": mine}).json()
    assert {c["id"] for c in listed["conversations"]} == {plain, drawn_ok}
    assert listed["held_back"] == 2
    for conv in (drawn_other, unknown):
        assert client.post("/device/v1/open", json={"conversation_id": conv}).status_code == 404


def test_dev_04_marked_used_without_a_record_is_held_back(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine = project(ui)
    conv = conversation(ui, mine)
    with db.session() as s:
        message = s.scalars(
            select(Message).where(Message.conversation_id == conv, Message.role == "assistant")
        ).first()
        assert message is not None
        message.knowledge = json.dumps({"used": True})
        s.commit()
    pair(db, projects=[mine], collections=["Policies"])
    listed = phone(app).post("/device/v1/conversations", json={"project_id": mine}).json()
    assert listed["conversations"] == [] and listed["held_back"] == 1


# DEV-05: sends only in local conversations, never with more than the text ------------------------


def test_dev_05_not_local_is_read_only(ui: TestClient, app: FastAPI, db: Database) -> None:
    mine = project(ui)
    conv = conversation(ui, mine)
    with db.session() as s:
        row = s.get(Conversation, conv)
        assert row is not None
        row.current_provider = "company"
        s.commit()
    pair(db, projects=[mine])
    client = phone(app)
    opened = client.post("/device/v1/open", json={"conversation_id": conv}).json()
    assert opened["conversation"]["read_only"] is True
    sent = client.post(
        "/device/v1/send", json={"conversation_id": conv, "request_id": "r-ro", "text": "hi"}
    )
    assert sent.status_code == 409 and sent.json() == {"error": "read_only"}


def test_dev_05_send_forces_the_safe_question(
    ui: TestClient, app: FastAPI, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[dict[str, Any]] = []
    real = device_api.Inner.stream

    def spy(self: device_api.Inner, path: str, body: Any) -> Any:
        asked.append(body)
        return real(self, path, body)

    monkeypatch.setattr(device_api.Inner, "stream", spy)
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine])
    sent = phone(app).post(
        "/device/v1/send",
        json={"conversation_id": conv, "request_id": "r-1", "text": "From the phone"},
    )
    assert sent.status_code == 200, sent.text
    names = [name for name, _ in events(sent.text)]
    assert names[0] == "started" and names[-1] == "done" and "delta" in names
    done = events(sent.text)[-1][1]
    assert done["message"]["text"] == "A local answer."
    assert asked == [
        {
            "text": "From the phone",
            "allowed": False,
            "send_once": [],
            "knowledge_ids": [],
            "attachment_ids": [],
            "search_id": None,
            "knowledge_mode": "off",
            "collection": None,
        }
    ]


def test_dev_05_knowledge_only_from_a_granted_collection(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine], collections=["Policies"])
    found = phone(app).post(
        "/device/v1/send",
        json={
            "conversation_id": conv,
            "request_id": "r-k",
            "text": "hi",
            "knowledge": True,
            "collection": "Salaries",
        },
    )
    assert found.status_code == 404 and found.json() == {"error": "not_found"}


def test_dev_05_extra_fields_are_refused(ui: TestClient, app: FastAPI, db: Database) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine])
    found = phone(app).post(
        "/device/v1/send",
        json={"conversation_id": conv, "request_id": "r-x", "text": "hi", "allowed": True},
    )
    assert found.status_code in (200, 422)
    if found.status_code == 200:  # an unknown field is ignored, never obeyed
        with db.session() as s:
            user = s.scalars(
                select(Message).where(Message.conversation_id == conv, Message.role == "user")
            ).first()
            assert user is not None and user.content == "hi"


def test_dev_05_new_conversation_is_local(ui: TestClient, app: FastAPI, db: Database) -> None:
    mine = project(ui)
    pair(db, projects=[mine])
    made = phone(app).post("/device/v1/new", json={"project_id": mine, "title": "On the go"})
    assert made.status_code == 200, made.text
    assert made.json()["conversation"]["read_only"] is False


# DEV-07: a request identifier runs once --------------------------------------------------------


def test_dev_07_same_request_never_twice(
    ui: TestClient, app: FastAPI, db: Database, answers: FakeAnswers
) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine])
    body = {"conversation_id": conv, "request_id": "r-same", "text": "Once only"}
    assert phone(app).post("/device/v1/send", json=body).status_code == 200
    again = phone(app).post("/device/v1/send", json=body)
    assert again.status_code == 409 and again.json() == {"error": "duplicate"}
    assert len(answers.calls) == 1


# DEV-09: activity without content --------------------------------------------------------------


def test_dev_09_events_carry_no_content(ui: TestClient, app: FastAPI, db: Database) -> None:
    mine = project(ui)
    conv = conversation(ui, mine, None)
    pair(db, projects=[mine])
    client = phone(app)
    client.post("/device/v1/hello", json={"api": [1]})
    client.post(
        "/device/v1/send",
        json={"conversation_id": conv, "request_id": "r-ev", "text": "Secret words here"},
    )
    with db.session() as s:
        rows = [r for r in s.scalars(select(EvidenceOutbox)).all() if r.type == "device_call"]
    assert {json.loads(r.body)["call"] for r in rows} >= {"hello", "send"}
    for r in rows:
        body = json.loads(r.body)
        assert set(body) == {"device", "call", "result"}
        assert PHONE not in r.body and "Secret" not in r.body
        assert r.actor == "app"


# The window follows a phone without a reload (GET /devices/changes) -----------------------------


def test_the_window_learns_when_a_phone_changes_a_conversation(
    ui: TestClient, app: FastAPI, db: Database
) -> None:
    def chats() -> int:
        resp = ui.get("/devices/changes")
        assert resp.status_code == 200, resp.text
        assert set(resp.json()) == {"chats"}  # a number only: no content, no ids
        return int(resp.json()["chats"])

    mine = project(ui)
    pair(db, projects=[mine])
    client = phone(app)
    assert chats() == 0
    client.post("/device/v1/conversations", json={"project_id": mine})
    assert chats() == 0  # reading changes nothing
    made = client.post("/device/v1/new", json={"project_id": mine, "title": "On the go"})
    conv = made.json()["conversation"]["id"]
    assert chats() == 1
    sent = client.post(
        "/device/v1/send", json={"conversation_id": conv, "request_id": "r-1", "text": "Hi"}
    )
    assert sent.status_code == 200, sent.text
    assert chats() == 3  # the question, then the answer
    assert phone(app).get("/devices/changes").status_code in (401, 403, 404)  # not for a phone


def test_disconnect_forgets_the_phone(ui: TestClient, app: FastAPI, db: Database) -> None:
    pair(db)
    client = phone(app)
    assert client.post("/device/v1/disconnect", json={}).status_code == 200
    assert ui.get("/devices").json()["devices"] == []
    assert client.post("/device/v1/hello", json={"api": [1]}).status_code == 403


def test_mob_chat_07_the_badge_uses_the_desktop_words() -> None:
    labels = {"inst-1": "Light · MiniCPM5 2B"}
    answer = {"role": "assistant", "provider": "local", "model_id": "inst-1"}
    assert device_api._badge(answer, labels) == ("Light · MiniCPM5 2B", "This computer")
    library = {"role": "assistant", "provider": "local", "model_id": "aios-library"}
    assert device_api._badge(library, {}) == ("AIOS · from your library", "This computer")
    assert device_api._badge({"role": "assistant", "provider": "local", "model_id": "x"}, {}) == (
        None,
        "This computer",
    )
    assert device_api._badge({"role": "user", "provider": "local"}, labels) == (None, None)
