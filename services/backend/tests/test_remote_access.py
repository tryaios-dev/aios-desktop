"""Remote access, the second switch (Mobile and Desktop Connectivity v1.1, B3 and C4).

MOB-CONN-01: off by default, never switched on by AIOS, on only after the relay is explained and
confirmed. MOB-CONN-02: with it off (or with no relay named by the organisation) nothing names a
relay: not the page, not the connector's frame, not the phone's hello. MOB-CONN-04: the path the
connector reports is shown per phone. MOB-RLY-02: the relays come from operator.json only.
"""

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import select
from tests.conftest import LAUNCH_TOKEN, LOOPBACK

from aios_backend import connector_manager
from aios_backend.apps.devices.models import Device
from aios_backend.apps.devices.pairing import PhoneRuntime
from aios_backend.config import Settings, relays_from_file
from aios_backend.main import create_app
from aios_common.handshake import derive, parse_connector_frame
from db.models import EvidenceOutbox
from db.session import Database

PHONE = bytes(range(32, 64)).hex()
RELAY = "https://relay-1.example.eu"
TOKEN = derive("aios/ipc/v2/connector")
SCHEMA = (
    Path(__file__).resolve().parents[3]
    / "contracts"
    / "process-ipc"
    / "v2"
    / "connector-handshake.schema.json"
)


def build(settings: Settings, db: Database, relays: tuple[str, ...]) -> FastAPI:
    app = create_app(replace(settings, phone_relay_urls=relays), db)
    restarts: list[int] = []
    app.state.phone_switch = lambda on: None
    app.state.phone_restart = lambda: restarts.append(1)
    app.state.restarts = restarts
    return app


@pytest.fixture
def no_relay(settings: Settings, db: Database) -> FastAPI:
    return build(settings, db, ())


@pytest.fixture
def with_relay(settings: Settings, db: Database) -> FastAPI:
    return build(settings, db, (RELAY,))


def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}) as c:
        assert c.put("/devices/access", json={"enabled": True}).status_code == 200
        yield c


@pytest.fixture
def ui_no_relay(no_relay: FastAPI) -> Iterator[TestClient]:
    yield from client(no_relay)


@pytest.fixture
def ui(with_relay: FastAPI) -> Iterator[TestClient]:
    yield from client(with_relay)


def pair(db: Database) -> None:
    with db.session() as s:
        s.add(Device(id=PHONE, name="Test phone", platform="android"))
        s.commit()


def phone(app: FastAPI) -> TestClient:
    headers = {"Authorization": f"Bearer {TOKEN}", "AIOS-Device": PHONE}
    return TestClient(app, client=LOOPBACK, headers=headers)


def events(db: Database, kind: str) -> list[dict[str, Any]]:
    with db.session() as s:
        rows = s.scalars(select(EvidenceOutbox).where(EvidenceOutbox.type == kind)).all()
        return [json.loads(r.body) for r in rows]


# MOB-CONN-01 / MOB-RLY-02: no relay named, no remote access -------------------------------------


def test_mob_conn_01_unavailable_without_a_relay(ui_no_relay: TestClient, db: Database) -> None:
    phones = ui_no_relay.get("/devices").json()
    assert phones["remote_available"] is False and phones["remote"] is False
    assert phones["relay_hosts"] == []
    refused = ui_no_relay.put("/devices/remote", json={"enabled": True, "confirmed": True})
    assert refused.status_code == 409 and refused.json() == {"error": "remote_unavailable"}
    assert events(db, "phone_remote_changed") == []


def test_mob_conn_01_off_by_default_after_phone_access_is_on(
    ui: TestClient, with_relay: FastAPI
) -> None:
    phones = ui.get("/devices").json()
    assert phones["enabled"] is True
    assert phones["remote_available"] is True and phones["remote"] is False
    assert phones["relay_hosts"] == ["relay-1.example.eu"]
    assert with_relay.state.restarts == []


def test_mob_conn_01_on_needs_the_explanation_confirmed(
    ui: TestClient, with_relay: FastAPI, db: Database
) -> None:
    asked = ui.put("/devices/remote", json={"enabled": True})
    assert asked.status_code == 409 and asked.json() == {"error": "confirm_needed"}
    assert ui.get("/devices").json()["remote"] is False
    on = ui.put("/devices/remote", json={"enabled": True, "confirmed": True})
    assert on.status_code == 200 and on.json()["remote"] is True
    assert with_relay.state.restarts == [1]  # the connector starts again with the relay
    # Off never asks, and the connector starts again without it.
    off = ui.put("/devices/remote", json={"enabled": False})
    assert off.status_code == 200 and off.json()["remote"] is False
    assert with_relay.state.restarts == [1, 1]
    # B10: the setting and its new state, nothing else.
    assert events(db, "phone_remote_changed") == [{"remote": True}, {"remote": False}]


def test_mob_conn_01_switching_phone_access_keeps_remote_off(
    ui: TestClient, with_relay: FastAPI
) -> None:
    ui.put("/devices/access", json={"enabled": False})
    ui.put("/devices/access", json={"enabled": True})
    assert ui.get("/devices").json()["remote"] is False


def test_mob_conn_01_no_restart_while_phone_access_is_off(
    ui: TestClient, with_relay: FastAPI
) -> None:
    ui.put("/devices/access", json={"enabled": False})
    assert ui.put("/devices/remote", json={"enabled": True, "confirmed": True}).status_code == 200
    assert with_relay.state.restarts == []


def test_mob_rly_02_a_relay_removed_by_the_organisation_turns_remote_off(
    settings: Settings, db: Database
) -> None:
    first = build(settings, db, (RELAY,))
    with TestClient(
        first, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    ) as c:
        c.put("/devices/remote", json={"enabled": True, "confirmed": True})
    later = build(settings, db, ())
    with TestClient(
        later, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}
    ) as c:
        phones = c.get("/devices").json()
    assert phones["remote_available"] is False and phones["remote"] is False


# MOB-CONN-02: the phone learns a relay only while remote access is on ------------------------------


def test_mob_conn_02_hello_names_no_relay_while_remote_is_off(
    ui: TestClient, with_relay: FastAPI, db: Database
) -> None:
    pair(db)
    hello = phone(with_relay).post("/device/v1/hello", json={"api": [1]})
    assert hello.status_code == 200 and hello.json()["relays"] == []


def test_mob_conn_02_hello_without_a_relay_names_none(
    ui_no_relay: TestClient, no_relay: FastAPI, db: Database
) -> None:
    pair(db)
    with_db_remote_on(db)  # even a stored "on" means nothing without a relay
    assert phone(no_relay).post("/device/v1/hello", json={"api": [1]}).json()["relays"] == []


def with_db_remote_on(db: Database) -> None:
    from aios_backend.apps.devices import repository

    with db.session() as s:
        repository.access(s).remote = True
        s.commit()


def test_mob_conn_03_hello_names_the_relays_while_remote_is_on(
    ui: TestClient, with_relay: FastAPI, db: Database
) -> None:
    pair(db)
    ui.put("/devices/remote", json={"enabled": True, "confirmed": True})
    assert phone(with_relay).post("/device/v1/hello", json={"api": [1]}).json()["relays"] == [RELAY]


# MOB-CONN-04: the path per phone ---------------------------------------------------------------


@pytest.mark.parametrize("path", ["local", "direct", "relay"])
def test_mob_conn_04_the_path_the_connector_reports_is_shown(
    ui: TestClient, with_relay: FastAPI, db: Database, path: str
) -> None:
    pair(db)
    conn = TestClient(with_relay, client=LOOPBACK, headers={"Authorization": f"Bearer {TOKEN}"})
    sent = conn.post(
        "/connector/v1/session", json={"endpoint_id": PHONE, "event": "open", "path": path}
    )
    assert sent.status_code == 204
    device = ui.get("/devices").json()["devices"][0]
    assert device["connected"] is True and device["path"] == path
    # B10: connection accepted, with the path and a key prefix only.
    assert events(db, "device_connected") == [{"device": PHONE[:8], "path": path}]
    conn.post("/connector/v1/session", json={"endpoint_id": PHONE, "event": "close"})
    assert ui.get("/devices").json()["devices"][0]["path"] is None


def test_mob_conn_04_an_unknown_path_is_refused(ui: TestClient, with_relay: FastAPI) -> None:
    conn = TestClient(with_relay, client=LOOPBACK, headers={"Authorization": f"Bearer {TOKEN}"})
    found = conn.post(
        "/connector/v1/session", json={"endpoint_id": PHONE, "event": "open", "path": "vpn"}
    )
    assert found.status_code == 422


# MOB-RLY-02: the relays come from operator.json, checked like every allowlisted host ------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ([RELAY], (RELAY,)),
        ([RELAY, "https://Relay-2.Example.EU/"], (RELAY, "https://relay-2.example.eu")),
        (["http://relay.example.eu"], None),  # HTTPS only
        (["https://10.0.0.5"], None),  # a DNS name, not an address
        (["https://relay.example.eu:8443"], None),  # port 443 only
        (["https://relay.example.eu/path"], None),
        ([RELAY, "https://b.example.eu", "https://c.example.eu"], None),  # at most two
        ([RELAY, RELAY], None),
        ([RELAY, 5], None),  # one bad entry leaves out the whole list
        ([], None),
        ("https://relay.example.eu", None),  # a list, not a string
    ],
)
def test_mob_rly_02_relays_from_operator_json(
    tmp_path: Path, value: object, expected: tuple[str, ...] | None
) -> None:
    path = tmp_path / "operator.json"
    path.write_text(json.dumps({"phone_relay_urls": value}), "utf-8")
    found = relays_from_file(path)
    assert found == ({} if expected is None else {"phone_relay_urls": expected})


def test_mob_rly_02_no_file_or_unknown_field_names_no_relay(tmp_path: Path) -> None:
    assert relays_from_file(tmp_path / "missing.json") == {}
    path = tmp_path / "operator.json"
    path.write_text(json.dumps({"phone_relay_urls": [RELAY], "relay_key": "x"}), "utf-8")
    assert relays_from_file(path) == {}


# The connector's frame (process-ipc v2, IPC-73) -------------------------------------------------


def schema() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA.read_text("utf-8")))


def test_mob_conn_02_frame_with_remote_off_is_the_local_only_frame() -> None:
    for remote in ((False, []), (False, [RELAY]), (True, [])):
        sent = connector_manager.frame(TOKEN, 50123, remote)
        assert sent == {"token": TOKEN, "backend_port": 50123, "remote": False}
        assert not list(schema().iter_errors(sent))


def test_mob_conn_03_frame_with_remote_on_names_the_relays() -> None:
    sent = connector_manager.frame(TOKEN, 50123, (True, [RELAY]))
    assert sent == {"token": TOKEN, "backend_port": 50123, "remote": True, "relays": [RELAY]}
    assert not list(schema().iter_errors(sent))
    _, parsed = parse_connector_frame(json.dumps(sent).encode() + b"\n")
    assert parsed.remote is True and parsed.relays == (RELAY,)


# Restart on a change (IPC-76, IPC-77) -----------------------------------------------------------


class FakeProcess:
    def __init__(self) -> None:
        self.running = True

    def poll(self) -> int | None:
        return None if self.running else 0


class FakeConnector:
    def __init__(self, n: int) -> None:
        self.process = FakeProcess()
        self.endpoint_id = f"{n:064x}"
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True
        self.process.running = False


def test_mob_conn_01_restart_starts_a_new_connector_only_while_wanted() -> None:
    made: list[FakeConnector] = []

    def start() -> Any:
        made.append(FakeConnector(len(made) + 1))
        return made[-1]

    runtime = PhoneRuntime(host_name="test")
    manager = connector_manager.ConnectorManager(runtime, start, poll_s=60.0)
    manager.restart()  # phone access off: nothing starts
    assert made == []
    manager.start()
    manager.restart()
    assert len(made) == 2 and made[0].stopped and not made[1].stopped
    assert runtime.endpoint_id == made[1].endpoint_id
    manager.stop()
    assert made[1].stopped


def test_mob_conn_03_hello_names_first_the_relay_the_computer_is_at(
    settings: Settings, db: Database
) -> None:
    second = "https://relay-2.example.eu"
    app = build(settings, db, (RELAY, second))
    with TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"}) as c:
        c.put("/devices/access", json={"enabled": True})
        c.put("/devices/remote", json={"enabled": True, "confirmed": True})
        pair(db)
        conn = TestClient(app, client=LOOPBACK, headers={"Authorization": f"Bearer {TOKEN}"})
        sent = conn.post("/connector/v1/addresses", json={"addresses": [], "home_relay": second})
        assert sent.status_code == 204
        hello = phone(app).post("/device/v1/hello", json={"api": [1]}).json()
        assert hello["relays"] == [second, RELAY]
        # A relay the organisation did not name is never passed on.
        conn.post(
            "/connector/v1/addresses",
            json={"addresses": [], "home_relay": "https://other.example.eu"},
        )
        assert phone(app).post("/device/v1/hello", json={"api": [1]}).json()["relays"] == [
            RELAY,
            second,
        ]
