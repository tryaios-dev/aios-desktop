"""The connector's rules with a fake link and a fake backend (process-ipc v2 section 6,
device API v1)."""

import asyncio
from typing import Any

import pytest
from aios_connector.backend import BackendError
from aios_connector.core import ALPN_DEVICE, ALPN_PAIR, Connector
from connector_fakes import FakeBackend, FakeBi, FakeConn

pytestmark = pytest.mark.anyio

PHONE = "ab" * 32
OTHER = "cd" * 32


async def inline(fn: Any, *args: Any) -> Any:
    return fn(*args)


def connector(backend: FakeBackend) -> Connector:
    return Connector(backend, lambda a: a.startswith("192.168."), run=inline)  # type: ignore[arg-type]


def call(name: str, **args: Any) -> dict[str, Any]:
    return {"v": 1, "id": "c1", "call": name, "args": args}


async def run_session(c: Connector, conn: FakeConn) -> None:
    await asyncio.wait_for(c.handle(ALPN_DEVICE, conn), 2)
    await asyncio.sleep(0.05)


async def test_mob_pair_07_unknown_key_is_closed_before_any_read() -> None:
    backend = FakeBackend()
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE], "locked": False})
    conn = FakeConn(OTHER, [FakeBi(call("projects"))])
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (403, b"device") and conn.read_any is False
    assert (
        "POST",
        "/connector/v1/session",
        {"endpoint_id": OTHER, "event": "refused", "path": "local"},
        None,
    ) in backend.calls
    assert not any(path.startswith("/device/") for _, path, _, _ in backend.calls)


async def test_ipc_72_calls_carry_the_proved_key() -> None:
    backend = FakeBackend()
    backend.replies["/device/v1/projects"] = {"projects": []}
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi(call("projects"))
    await run_session(c, FakeConn(PHONE, [bi]))
    assert ("POST", "/device/v1/projects", {}, PHONE) in backend.calls
    assert bi.replies() == [{"id": "c1", "ok": True, "data": {"projects": []}}]


async def test_a_refused_device_loses_its_connection() -> None:
    backend = FakeBackend()
    backend.replies["/device/v1/hello"] = BackendError("device", 403)
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi(call("hello", api=[1]))
    conn = FakeConn(PHONE, [bi])
    await run_session(c, conn)
    assert bi.replies() == [{"id": "c1", "ok": False, "error": "device"}]
    assert conn.closed == (403, b"device")


async def test_val_11_removed_or_locked_sessions_close_at_once() -> None:
    c = connector(FakeBackend())
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(PHONE, [])
    c.sessions[PHONE] = {conn}
    c.apply({"version": 2, "peers": [], "locked": True})
    assert conn.closed == (403, b"locked") and PHONE not in c.sessions


async def test_mob_avl_02_while_starting_the_reason_is_starting() -> None:
    """Before the first watch answer the connector cannot know who is paired: never "device"."""
    backend = FakeBackend()
    c = connector(backend)
    conn = FakeConn(PHONE, [FakeBi(call("projects"))])
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (503, b"starting") and conn.read_any is False
    assert not any(path.startswith("/device/") for _, path, _, _ in backend.calls)


async def test_mob_avl_02_refusal_reasons_off_locked_device() -> None:
    c = connector(FakeBackend())
    c.apply({"version": 1, "peers": [], "enabled": False})
    off = FakeConn(PHONE, [])
    await c.handle(ALPN_DEVICE, off)
    assert off.closed == (403, b"off")
    c.apply({"version": 2, "peers": [], "locked": True, "enabled": False})
    locked = FakeConn(PHONE, [])
    await c.handle(ALPN_DEVICE, locked)
    assert locked.closed == (403, b"locked")
    c.apply({"version": 3, "peers": [PHONE], "enabled": True})
    stranger = FakeConn(OTHER, [])
    await c.handle(ALPN_DEVICE, stranger)
    assert stranger.closed == (403, b"device")


async def test_mob_avl_02_watch_without_enabled_means_on() -> None:
    c = connector(FakeBackend())
    c.apply({"version": 1, "peers": []})
    conn = FakeConn(PHONE, [])
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (403, b"device")


async def test_mob_avl_02_access_off_closes_sessions_with_off() -> None:
    c = connector(FakeBackend())
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(PHONE, [])
    c.sessions[PHONE] = {conn}
    c.apply({"version": 2, "peers": [], "enabled": False})
    assert conn.closed == (403, b"off") and PHONE not in c.sessions
    removed = FakeConn(PHONE, [])
    c.apply({"version": 3, "peers": [PHONE]})
    c.sessions[PHONE] = {removed}
    c.apply({"version": 4, "peers": []})
    assert removed.closed == (403, b"removed")


async def test_mob_avl_02_a_call_answered_off_closes_with_off() -> None:
    backend = FakeBackend()
    backend.replies["/device/v1/hello"] = BackendError("off", 403)
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi(call("hello", api=[1]))
    conn = FakeConn(PHONE, [bi])
    await run_session(c, conn)
    assert bi.replies() == [{"id": "c1", "ok": False, "error": "off"}]
    assert conn.closed == (403, b"off")


async def test_mob_dev_02_disconnect_now_ends_the_session_only() -> None:
    c = connector(FakeBackend())
    conn = FakeConn(PHONE, [])
    c.sessions[PHONE] = {conn}
    c.apply({"version": 3, "peers": [PHONE], "kick": [PHONE]})
    assert conn.closed == (403, b"disconnected") and PHONE in c.peers


async def test_ipc_81_a_path_off_this_network_is_refused() -> None:
    backend = FakeBackend()
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE]})
    conn = FakeConn(PHONE, [FakeBi(call("projects"))], addresses=["10.90.1.2:4000"])
    await c.handle(ALPN_DEVICE, conn)
    assert conn.closed == (403, b"not_local") and conn.read_any is False
    relay = FakeConn(PHONE, [], addresses=["relay"])
    await c.handle(ALPN_DEVICE, relay)
    assert relay.closed == (403, b"not_local")


async def test_bad_frames_answer_invalid() -> None:
    c = connector(FakeBackend())
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi({"v": 1, "id": "c1", "call": "settings", "args": {}})
    await run_session(c, FakeConn(PHONE, [bi]))
    assert bi.replies() == [{"id": "-", "ok": False, "error": "invalid"}]


async def test_send_streams_the_events_in_order() -> None:
    backend = FakeBackend()
    backend.events_out = [
        ("started", {"assistant_id": "m2"}),
        ("delta", {"text": "Hel"}),
        ("delta", {"text": "lo"}),
        ("done", {"message": {"id": "m2"}}),
    ]
    c = connector(backend)
    c.apply({"version": 1, "peers": [PHONE]})
    bi = FakeBi(call("send", conversation_id="x", request_id="r1", text="Hi"))
    await run_session(c, FakeConn(PHONE, [bi]))
    await asyncio.sleep(0.1)
    events = [r["event"] for r in bi.replies()]
    assert events == ["started", "delta", "delta", "done"]
    assert "".join(r["data"]["text"] for r in bi.replies() if r["event"] == "delta") == "Hello"


async def test_pairing_only_while_a_window_is_open() -> None:
    c = connector(FakeBackend())
    conn = FakeConn(PHONE, [FakeBi({"v": 1, "secret": "s", "name": "P", "platform": "android"})])
    await c.handle(ALPN_PAIR, conn)
    assert conn.closed == (403, b"no_window") and conn.read_any is False


async def test_pairing_relays_the_backends_decision() -> None:
    backend = FakeBackend()
    backend.replies["/connector/v1/pair"] = {"request_id": "q1"}
    backend.replies["/connector/v1/pair/q1"] = {"state": "approved", "host_name": "Office"}
    c = connector(backend)
    c.apply({"version": 1, "peers": [], "pairing": True})
    bi = FakeBi({"v": 1, "secret": "s3cret", "name": "Phone", "platform": "android"})
    conn = FakeConn(PHONE, [bi])
    await asyncio.wait_for(c.handle(ALPN_PAIR, conn), 3)
    assert bi.replies() == [{"state": "waiting"}, {"state": "approved", "host_name": "Office"}]
    sent = [b for m, p, b, _ in backend.calls if p == "/connector/v1/pair"]
    assert sent == [
        {"endpoint_id": PHONE, "secret": "s3cret", "name": "Phone", "platform": "android"}
    ]


async def test_pairing_refused_names_the_reason() -> None:
    backend = FakeBackend()
    backend.replies["/connector/v1/pair"] = BackendError("internal", 403)
    c = connector(backend)
    c.apply({"version": 1, "pairing": True})
    bi = FakeBi({"v": 1, "secret": "wrong", "name": "Phone", "platform": "android"})
    conn = FakeConn(PHONE, [bi])
    await asyncio.wait_for(c.handle(ALPN_PAIR, conn), 3)
    assert bi.replies() == [{"error": "bad_secret"}]
    assert conn.closed is not None


async def test_unknown_alpn_is_closed() -> None:
    c = connector(FakeBackend())
    conn = FakeConn(PHONE, [])
    await c.handle(b"aios/echo/0", conn)
    assert conn.closed == (400, b"alpn")
