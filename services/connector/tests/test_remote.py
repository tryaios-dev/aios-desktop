"""Remote access in the connector (process-ipc v2, IPC-83; network-allowlist v2, rule 7).

MOB-CONN-02: with remote access off, a path off this network or through a relay is refused, and
the link has relays disabled. MOB-CONN-03: with it on, a paired phone may come direct from
elsewhere or through the organisation's relay; pairing stays on-link. MOB-CONN-04: each session
report names the path the link selected.
"""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from aios_connector.core import ALPN_DEVICE, ALPN_PAIR, Connector
from connector_fakes import FakeBackend, FakeBi, FakeConn
from jsonschema import Draft202012Validator

PHONE = "ab" * 32
OTHER = "cd" * 32
RELAY = "https://relay-1.example.eu"
ALLOWLIST = Path(__file__).resolve().parents[3] / "contracts" / "network-allowlist" / "v2"


async def inline(fn: Any, *args: Any) -> Any:
    return fn(*args)


def connector(backend: FakeBackend, remote: bool) -> Connector:
    return Connector(
        backend,  # type: ignore[arg-type]
        lambda a: a.startswith("192.168."),
        run=inline,
        remote=remote,
    )


def call(name: str) -> dict[str, Any]:
    return {"v": 1, "id": "c1", "call": name, "args": {}}


def sessions(backend: FakeBackend) -> list[dict[str, Any]]:
    return [body for _, path, body, _ in backend.calls if path == "/connector/v1/session"]


# MOB-CONN-02 ----------------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("addresses", [["relay"], ["10.90.1.2:4000"], ["203.0.113.7:5000"]])
async def test_mob_conn_02_remote_off_refuses_relay_and_off_network(addresses: list[str]) -> None:
    backend = FakeBackend()
    c = connector(backend, remote=False)
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(PHONE, [FakeBi(call("projects"))], addresses=addresses)
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (403, b"not_local") and conn.read_any is False
    assert not any(path.startswith("/device/") for _, path, _, _ in backend.calls)


def test_mob_conn_02_relay_mode_is_disabled_without_relays() -> None:
    iroh = pytest.importorskip("iroh")
    from aios_connector import iroh_link

    mode = iroh_link.relay_mode(())
    assert isinstance(mode, iroh.RelayMode)
    assert mode.relay_map().get(RELAY) is None
    assert iroh_link.relay_mode(()).relay_map().get("https://relay.n0.computer") is None


# MOB-CONN-03 ----------------------------------------------------------------------------------


def test_mob_conn_03_relay_mode_names_only_the_given_relays() -> None:
    pytest.importorskip("iroh")
    from aios_connector import iroh_link

    found = iroh_link.relay_mode([RELAY]).relay_map()
    assert found.get(RELAY) is not None or found.get(RELAY + "/") is not None
    assert found.get("https://relay-2.example.eu") is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("addresses", "selected", "path"),
    [
        (["relay"], "relay", "relay"),
        (["203.0.113.7:5000", "relay"], "203.0.113.7:5000", "direct"),
        (["192.168.1.30:40000"], "192.168.1.30:40000", "local"),
        (["relay"], None, "relay"),
    ],
)
async def test_mob_conn_04_remote_on_accepts_a_paired_phone_and_names_its_path(
    addresses: list[str], selected: str | None, path: str
) -> None:
    backend = FakeBackend()
    backend.replies["/device/v1/projects"] = {"projects": []}
    c = connector(backend, remote=True)
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi(call("projects"))
    conn = FakeConn(PHONE, [bi], addresses=addresses, selected=selected)
    await asyncio.wait_for(c.handle(ALPN_DEVICE, conn), 2)
    await asyncio.sleep(0.05)
    assert bi.replies() == [{"id": "c1", "ok": True, "data": {"projects": []}}]
    assert sessions(backend)[0] == {"endpoint_id": PHONE, "event": "open", "path": path}
    assert sessions(backend)[-1] == {"endpoint_id": PHONE, "event": "close", "path": path}


@pytest.mark.anyio
async def test_mob_conn_04_a_change_of_path_is_reported() -> None:
    backend = FakeBackend()
    backend.replies["/device/v1/projects"] = {"projects": []}
    c = connector(backend, remote=True)
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(PHONE, [FakeBi(call("projects")), FakeBi(call("projects"))], ["relay"], "relay")
    real_accept = conn.accept_bi
    count = 0

    async def accept() -> FakeBi:
        nonlocal count
        count += 1
        if count == 2:  # a hole was punched: iroh moved the connection to a direct path
            conn.selected = "203.0.113.7:5000"
        return await real_accept()

    conn.accept_bi = accept  # type: ignore[method-assign]
    await asyncio.wait_for(c.handle(ALPN_DEVICE, conn), 2)
    paths = [(s["event"], s["path"]) for s in sessions(backend)]
    assert paths == [("open", "relay"), ("open", "direct"), ("close", "direct")]


@pytest.mark.anyio
async def test_ipc_83_remote_on_still_refuses_an_unknown_key() -> None:
    backend = FakeBackend()
    c = connector(backend, remote=True)
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(OTHER, [FakeBi(call("projects"))], addresses=["relay"], selected="relay")
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (403, b"device") and conn.read_any is False
    assert sessions(backend) == [{"endpoint_id": OTHER, "event": "refused", "path": "relay"}]


@pytest.mark.anyio
async def test_ipc_83_pairing_stays_on_link_with_remote_on() -> None:
    backend = FakeBackend()
    c = connector(backend, remote=True)
    c.apply({"version": 1, "peers": [], "pairing": True})
    conn = FakeConn(OTHER, [FakeBi({"v": 1, "secret": "s"})], addresses=["relay"], selected="relay")
    await c.handle(ALPN_PAIR, conn)
    assert conn.closed == (403, b"not_local") and conn.read_any is False
    assert not any(path == "/connector/v1/pair" for _, path, _, _ in backend.calls)


# The frame on the real entry point (IPC-73, IPC-83) --------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"remote": False, "relays": [RELAY]},
        {"remote": True, "relays": ["http://relay-1.example.eu"]},
        {"remote": True, "relays": ["https://10.0.0.5"]},
    ],
)
def test_ipc_83_bad_relays_exit_2_before_the_link(extra: dict[str, Any]) -> None:
    frame = json.dumps({"token": "ab" * 32, "backend_port": 1, **extra}).encode() + b"\n"
    done = subprocess.run(
        [sys.executable, "-m", "aios_connector", "--profile", "dev"],
        input=frame,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 2 and b"READY" not in done.stdout
    assert b"handshake rejected" in done.stderr and b"relay-1" not in done.stderr


# network-allowlist v2 (rule 7, section 5) ------------------------------------------------------


def test_mob_rly_02_links_file_is_valid_and_names_no_relay_host() -> None:
    doc = json.loads((ALLOWLIST / "links.json").read_text("utf-8"))
    schema = json.loads((ALLOWLIST / "links.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    assert not list(Draft202012Validator(schema).iter_errors(doc))
    ids = [link["id"] for link in doc["links"]]
    assert len(ids) == len(set(ids))
    relay = next(link for link in doc["links"] if link["addresses"] == "relay")
    assert relay["relays"] == "configured"  # hosts come from operator.json only
    assert "pairing" in relay["when"] and "remote access" in relay["when"]
    assert "example" not in json.dumps(doc) and "n0" not in json.dumps(doc)


def test_ipc_83_the_address_report_names_the_home_relay_only_with_remote_on() -> None:
    from aios_connector.__main__ import address_report

    assert address_report(["192.168.1.20:5000"], None) == {"addresses": ["192.168.1.20:5000"]}
    assert address_report([], RELAY) == {"addresses": [], "home_relay": RELAY}
