"""Phones and tablets: switches, pairing and the connector's token scope (ADR 0023).

Process-ipc v2 IPC-71: the connector token opens /device/v1 and /connector/v1 only, and the
launch token opens neither. Device API v1 section 5: the pairing window.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK

from aios_backend.apps.devices import pairing
from aios_backend.config import Settings
from aios_backend.main import create_app
from aios_common.handshake import derive
from db.models import EvidenceOutbox
from db.session import Database

HOST = bytes(range(32)).hex()
PHONE = bytes(range(32, 64)).hex()
VECTORS = Path(__file__).resolve().parents[3] / "contracts" / "device-api" / "v1" / "golden-vectors"
CONNECTOR = {"Authorization": f"Bearer {derive('aios/ipc/v2/connector')}"}


@pytest.fixture
def app(settings: Settings, db: Database) -> FastAPI:
    built = create_app(settings, db)
    switched: list[bool] = []
    built.state.phone_switch = switched.append
    built.state.switched = switched
    return built


@pytest.fixture
def ui(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}) as c:
        yield c


@pytest.fixture
def connector(app: FastAPI, ui: TestClient) -> TestClient:
    return TestClient(app, client=LOOPBACK, headers=CONNECTOR)


def connector_up(app: FastAPI) -> None:
    app.state.phone.connector_ready(HOST)
    app.state.phone.addresses = ["192.168.1.20:51234"]


def open_window(ui: TestClient, app: FastAPI) -> pairing.Window:
    assert ui.put("/devices/access", json={"enabled": True}).status_code == 200
    connector_up(app)
    opened = ui.post("/devices/pairing")
    assert opened.status_code == 200, opened.text
    window = app.state.phone.window
    assert window is not None
    return window


def claim(connector: TestClient, secret: str, phone: str = PHONE) -> dict[str, object]:
    found = connector.post(
        "/connector/v1/pair",
        json={"endpoint_id": phone, "secret": secret, "name": "Test phone", "platform": "android"},
    )
    return {"status": found.status_code, **found.json()}


def test_mob_pair_01_off_until_switched_on(ui: TestClient, app: FastAPI) -> None:
    phones = ui.get("/devices").json()
    assert phones["enabled"] is False and phones["devices"] == []
    assert phones["remote_available"] is False
    assert ui.put("/devices/access", json={"enabled": True}).json()["enabled"] is True
    assert app.state.switched == [True]
    ui.put("/devices/access", json={"enabled": False})
    assert app.state.switched == [True, False]


def test_ipc_71_connector_token_opens_only_its_paths(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    for path in ("/projects", "/devices", "/system/status", "/settings"):
        assert connector.get(path).status_code == 401
    assert ui.get("/connector/v1/watch", params={"version": 99}).status_code == 401
    assert ui.post("/device/v1/hello", json={"api": [1]}).status_code == 401
    anonymous = TestClient(app, client=LOOPBACK)
    assert anonymous.post("/device/v1/hello", json={"api": [1]}).status_code == 401
    assert connector.get("/connector/v1/watch", params={"version": 99}).status_code == 200


def test_pairing_needs_the_connector_and_a_network(ui: TestClient, app: FastAPI) -> None:
    assert ui.post("/devices/pairing").json() == {"error": "phone_access_off"}
    ui.put("/devices/access", json={"enabled": True})
    app.state.phone.connector_ready(HOST)
    assert ui.post("/devices/pairing").json() == {"error": "no_local_network"}


def test_mob_pair_02_qr_is_a_picture_and_the_secret_never_text(
    ui: TestClient, app: FastAPI
) -> None:
    ui.put("/devices/access", json={"enabled": True})
    connector_up(app)
    opened = ui.post("/devices/pairing").json()
    assert opened["qr"].startswith("data:image/png;base64,")
    secret = app.state.phone.window.secret
    assert secret not in json.dumps(opened)
    assert secret not in ui.get("/devices/pairing").text
    assert ui.get("/devices/pairing").json()["state"] == "open"


def test_mob_pair_04_matching_code_and_approval(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    assert claimed["status"] == 200
    waiting = ui.get("/devices/pairing").json()
    assert waiting["state"] == "waiting"
    assert waiting["request"]["code"] == pairing.matching_code(HOST, PHONE, window.secret)
    assert waiting["request"]["name"] == "Test phone"
    project = ui.post("/projects", json={"name": "Phone project"}).json()["id"]
    approved = ui.post(
        f"/devices/pairing/{claimed['request_id']}/approve",
        json={"projects": [project], "collections": []},
    )
    assert approved.status_code == 200, approved.text
    state = connector.get(f"/connector/v1/pair/{claimed['request_id']}").json()
    assert state["state"] == "approved"
    phones = ui.get("/devices").json()
    assert [d["id"] for d in phones["devices"]] == [PHONE]
    assert phones["devices"][0]["projects"] == [project]
    assert app.state.phone.window is None  # the secret is gone
    watch = connector.get("/connector/v1/watch", params={"version": -1}).json()
    assert watch["peers"] == [PHONE]


def test_mob_pair_05_approved_with_nothing_ticked_sees_nothing(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    device = ui.get("/devices").json()["devices"][0]
    assert device["projects"] == [] and device["collections"] == []


def test_mob_pair_02_single_use_and_attempts(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    for _ in range(pairing.MAX_ATTEMPTS - 1):
        assert claim(connector, "wrong")["error"] == "bad_secret"
    assert claim(connector, "wrong")["error"] == "expired"
    assert claim(connector, window.secret)["error"] == "no_window"


def test_mob_pair_02_window_expires(ui: TestClient, connector: TestClient, app: FastAPI) -> None:
    now = [1000.0]
    app.state.phone.clock = lambda: now[0]
    window = open_window(ui, app)
    now[0] += pairing.WINDOW_S + 1
    assert claim(connector, window.secret)["error"] == "no_window"
    assert ui.get("/devices/pairing").json()["state"] == "closed"


def test_mob_pair_04_rejected_leaves_nothing(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    assert ui.post(f"/devices/pairing/{claimed['request_id']}/reject").status_code == 204
    assert connector.get(f"/connector/v1/pair/{claimed['request_id']}").json()["state"] == (
        "rejected"
    )
    assert ui.get("/devices").json()["devices"] == []


def test_one_phone_at_a_time(ui: TestClient, connector: TestClient, app: FastAPI) -> None:
    window = open_window(ui, app)
    claim(connector, window.secret)
    assert claim(connector, window.secret, "ab" * 32)["error"] == "busy"


def test_mob_avl_02_lock_cuts_every_phone(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    version = connector.get("/connector/v1/watch", params={"version": -1}).json()["version"]
    ui.put("/devices/lock", json={"locked": True})
    watch = connector.get("/connector/v1/watch", params={"version": version}).json()
    assert watch["locked"] is True and watch["peers"] == []


def test_mob_avl_02_watch_says_when_access_is_off(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    assert connector.get("/connector/v1/watch", params={"version": -1}).json()["enabled"] is True
    ui.put("/devices/access", json={"enabled": False})
    watch = connector.get("/connector/v1/watch", params={"version": -1}).json()
    assert watch["enabled"] is False and watch["peers"] == [] and watch["locked"] is False


def test_mob_dev_02_remove_and_disconnect(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    assert ui.post(f"/devices/{PHONE}/disconnect").status_code == 204
    watch = connector.get("/connector/v1/watch", params={"version": -1}).json()
    assert watch["kick"] == [PHONE] and watch["peers"] == [PHONE]  # still paired
    assert ui.delete(f"/devices/{PHONE}").status_code == 204
    watch = connector.get("/connector/v1/watch", params={"version": -1}).json()
    assert watch["peers"] == []
    assert ui.delete(f"/devices/{PHONE}").status_code == 404


def test_mob_dev_01_connected_now_and_last_seen(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    connector.post("/connector/v1/session", json={"endpoint_id": PHONE, "event": "open"})
    device = ui.get("/devices").json()["devices"][0]
    assert device["connected"] is True and device["path"] == "local"
    assert device["last_seen"] is not None
    connector.post("/connector/v1/session", json={"endpoint_id": PHONE, "event": "close"})
    assert ui.get("/devices").json()["devices"][0]["connected"] is False


def test_permissions_name_only_what_exists(
    ui: TestClient, connector: TestClient, app: FastAPI
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    bad = ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={"projects": ["nope"]})
    assert bad.json() == {"error": "project_not_found"}
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    assert ui.put(f"/devices/{PHONE}/permissions", json={"collections": ["Nowhere"]}).json() == {
        "error": "collection_not_found"
    }


def test_pairing_codes_match_the_golden_vectors() -> None:
    vectors = json.loads((VECTORS / "pairing-codes.json").read_text("utf-8"))["vectors"]
    for v in vectors:
        assert pairing.matching_code(v["host"], v["phone"], v["secret"]) == v["code"], v["name"]


def test_qr_text_matches_the_golden_vector() -> None:
    v = json.loads((VECTORS / "qr.json").read_text("utf-8"))["vectors"][0]
    p = v["payload"]
    assert pairing.qr_text(p["h"], p["a"], p["s"], p["e"], p["n"]) == v["text"]


def test_events_carry_no_names(
    ui: TestClient, connector: TestClient, app: FastAPI, db: Database
) -> None:
    window = open_window(ui, app)
    claimed = claim(connector, window.secret)
    ui.post(f"/devices/pairing/{claimed['request_id']}/approve", json={})
    with db.session() as session:
        rows = session.scalars(select(EvidenceOutbox)).all()
        text = " ".join(f"{r.type} {r.body}" for r in rows)
    assert "device_paired" in text and "pairing_opened" in text
    assert "Test phone" not in text and window.secret not in text and PHONE not in text


def test_mob_pair_01_addresses_unknown_until_the_connector_reports_them() -> None:
    from aios_backend.apps.devices.pairing import PhoneRuntime

    runtime = PhoneRuntime(host_name="desk")
    runtime.connector_ready("e" * 64)
    assert runtime.running and not runtime.addresses_known
    runtime.addresses = ["192.168.0.10:5000"]
    runtime.addresses_known = True
    runtime.connector_stopped()
    assert not runtime.addresses_known and runtime.addresses == []


def test_mob_pair_01_an_early_address_report_is_not_lost() -> None:
    """The connector reports its addresses straight after READY, so the report can reach the
    backend before connector_ready() runs. It must still count, or Pair stays disabled."""
    from aios_backend.apps.devices.pairing import PhoneRuntime

    runtime = PhoneRuntime(host_name="desk")
    runtime.connector_stopped()
    runtime.addresses = ["192.168.0.10:5000"]
    runtime.addresses_known = True
    runtime.connector_ready("e" * 64)
    assert runtime.running and runtime.addresses_known
