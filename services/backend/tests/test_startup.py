"""Start-up order of backend.exe (Process and IPC Contract v1, sections 4 and 8)."""

import asyncio
import dataclasses
import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest
from tests.conftest import LAUNCH_TOKEN

from aios_backend import linked_config
from aios_backend.__main__ import EXIT_BAD_HANDSHAKE, serve
from aios_backend.config import Settings
from aios_backend.gateway.app import GATEWAY_PURPOSE
from aios_backend.privacy import entities as privacy_entities
from aios_common.handshake import derive
from db.session import Database


def test_ready_is_announced_only_once_requests_are_served(settings: Settings, db: Database) -> None:
    ports: list[int] = []
    gateway: list[int] = []
    announced = threading.Event()

    def on_ready(port: int, gateway_port: int | None = None) -> None:  # where READY is printed
        ports.append(port)
        if gateway_port is not None:
            gateway.append(gateway_port)
        announced.set()

    loop = asyncio.new_event_loop()

    def run() -> None:
        try:
            loop.run_until_complete(serve(settings, db, 0, on_ready))
        except asyncio.CancelledError:
            pass  # how the test stops the server

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert announced.wait(15), "READY never announced"
        assert ports[0] > 0  # port 0 -> OS-assigned port
        # The very first request after READY is answered: no retry loop needed in Electron.
        resp = httpx.get(
            f"http://127.0.0.1:{ports[0]}/health",
            headers={"Authorization": f"Bearer {LAUNCH_TOKEN}"},
            timeout=5,
        )
        assert resp.status_code == 200
        # G-01: the gateway runs on its own loopback port and takes only its derived token.
        assert gateway and gateway[0] not in (0, ports[0])
        url = f"http://127.0.0.1:{gateway[0]}/v1/chat/completions"
        body = {"model": "none", "messages": [{"role": "user", "content": "hi"}]}
        launch = {"Authorization": f"Bearer {LAUNCH_TOKEN}"}
        assert httpx.post(url, json=body, headers=launch, timeout=5).status_code == 401
        derived = {"Authorization": f"Bearer {derive(GATEWAY_PURPOSE)}"}
        missing = httpx.post(url, json=body, headers=derived, timeout=5)
        assert missing.status_code == 404 and missing.json() == {"error": "model_not_found"}
    finally:
        for task in asyncio.all_tasks(loop):
            loop.call_soon_threadsafe(task.cancel)
        thread.join(10)


def test_ac_10_api_is_reachable_on_loopback_only() -> None:
    from aios_backend.__main__ import bind_loopback

    sock = bind_loopback(0)
    try:
        assert sock.getsockname()[0] == "127.0.0.1"
    finally:
        sock.close()


def test_bad_handshake_exits_2_before_opening_any_database(tmp_path: Path) -> None:
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path)}  # where the desktop profile would write
    result = subprocess.run(
        [sys.executable, "-m", "aios_backend"],
        input=b'{"token": "too-short"}\n',
        capture_output=True,
        env=env,
        timeout=60,
        cwd=Path(__file__).resolve().parents[1],
    )
    assert result.returncode == EXIT_BAD_HANDSHAKE
    assert b"READY" not in result.stdout
    assert b"too-short" not in result.stderr  # the frame is never echoed
    assert not list(tmp_path.rglob("*.db"))


def test_port_taken_by_another_socket_is_not_shared() -> None:
    from aios_backend.__main__ import bind_loopback

    first = bind_loopback(0)
    try:
        port = first.getsockname()[1]
        second = socket.socket()
        try:
            try:
                second.bind(("127.0.0.1", port))
                bound = True
            except OSError:
                bound = False
            assert not bound
        finally:
            second.close()
    finally:
        first.close()


def test_ready_line_matches_the_canonical_golden_vector(capsys) -> None:  # type: ignore[no-untyped-def]
    from aios_backend.__main__ import print_ready

    vectors = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "contracts/process-ipc/v1/golden-vectors/ready-lines.json"
        ).read_text("utf-8")
    )["vectors"]
    canonical = next(v for v in vectors if v.get("canonical"))
    print_ready(canonical["api_port"])
    assert capsys.readouterr().out == canonical["line"] + "\n"


def test_ipc_51_backend_exits_when_its_parent_is_gone(settings: Settings, db: Database) -> None:
    """A crashed Electron main cannot leave the backend (and so the engine) running."""
    import psutil

    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    ready = threading.Event()

    async def main() -> None:
        task = asyncio.create_task(
            serve(settings, db, 0, lambda *_: ready.set(), parent=psutil.Process(parent.pid))
        )
        while not ready.is_set():
            await asyncio.sleep(0.01)
        parent.kill()  # Electron main crashes
        parent.wait()  # reaped (here it is our child; a dead Electron is not a zombie of ours)
        await asyncio.wait_for(task, timeout=15)  # serve() returns: the backend exits

    try:
        asyncio.run(main())
    finally:
        if parent.poll() is None:
            parent.kill()
    assert ready.is_set()


# ------------------------------------------------------------------ names model after READY
def test_importing_the_backend_does_not_import_spacy() -> None:
    """spaCy is imported only when the names model loads (in the background, after READY). Its
    import held Python's lock for seconds on a fresh install, while the antivirus scanned the files."""
    out = subprocess.run(
        [sys.executable, "-c", "import sys, aios_backend.__main__; print('spacy' in sys.modules)"],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=Path(__file__).resolve().parents[1],
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


@pytest.mark.parametrize(
    ("linked", "masking", "loads"),
    [(True, True, True), (False, True, False), (True, False, False)],
    ids=["cloud-model-linked", "nothing-linked", "masking-switched-off"],
)
def test_names_model_loads_after_ready_and_only_with_a_cloud_model_linked(
    settings: Settings,
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    linked: bool,
    masking: bool,
    loads: bool,
) -> None:
    """VM test findings: entity_model_loaded came 94 s after start, and READY only after it, past
    Electron's 120 s limit. Loading the model holds Python's lock, so it starts after READY."""
    order: list[str] = []
    monkeypatch.setattr(privacy_entities, "_model", None)
    monkeypatch.setattr(privacy_entities, "_warming", None)
    monkeypatch.setattr(privacy_entities, "warm", lambda: order.append("model loaded"))
    asked = threading.Event()

    def any_linked() -> bool:
        order.append("linked?")
        asked.set()
        return linked

    monkeypatch.setattr(linked_config, "any_linked", any_linked)
    settings = dataclasses.replace(settings, prompt_masking=masking)
    announced = threading.Event()

    def on_ready(*_: int) -> None:
        order.append("READY")
        announced.set()

    loop = asyncio.new_event_loop()

    def run() -> None:
        try:
            loop.run_until_complete(serve(settings, db, 0, on_ready))
        except asyncio.CancelledError:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert announced.wait(15), "READY never announced"
        if masking:
            assert asked.wait(10)
            assert privacy_entities._warming is not None
            privacy_entities._warming.join(10)
            assert order == ["READY", "linked?", *(["model loaded"] if loads else [])]
        else:
            assert not asked.wait(1)  # switched off: nothing is loaded, nothing asked
            assert order == ["READY"]
    finally:
        for task in asyncio.all_tasks(loop):
            loop.call_soon_threadsafe(task.cancel)
        thread.join(10)


def test_the_names_model_is_loaded_by_one_thread_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    calls: list[int] = []

    def slow() -> None:
        calls.append(1)
        release.wait(10)

    monkeypatch.setattr(privacy_entities, "_model", None)
    monkeypatch.setattr(privacy_entities, "_warming", None)
    monkeypatch.setattr(privacy_entities, "warm", slow)
    privacy_entities.warm_soon()
    first = privacy_entities._warming
    privacy_entities.warm_soon()  # still loading: no second thread
    assert privacy_entities._warming is first is not None
    release.set()
    first.join(10)
    assert calls == [1]
    monkeypatch.setattr(privacy_entities, "_model", object())
    privacy_entities.warm_soon()  # loaded already: nothing to do
    assert calls == [1]


def test_r3_backend_stops_with_its_own_code_when_the_key_store_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3 / T6: a missing or locked key store stops the backend with exit code 5 (Electron shows
    the key store message) before settings load, so no folder, log or database is written."""
    from aios_backend import __main__ as backend_main
    from aios_common import keystore
    from aios_common.platforms import WindowsPlatform

    class Shipped(WindowsPlatform):
        secured = False

        def secure_process(self) -> None:
            Shipped.secured = True

    def unavailable() -> None:
        raise keystore.KeystoreUnavailable("KeyringLocked")

    def must_not_load(*_: object) -> None:
        raise AssertionError("settings were loaded")

    monkeypatch.setattr(backend_main, "read_handshake", lambda: None)
    monkeypatch.setattr(backend_main, "shipped_platform", lambda: Shipped())
    monkeypatch.setattr(backend_main.keystore, "ensure_available", unavailable)
    monkeypatch.setattr(backend_main, "load", must_not_load)
    with pytest.raises(SystemExit) as exit_:
        backend_main.main()
    assert exit_.value.code == backend_main.EXIT_KEYSTORE == 5
    assert Shipped.secured  # umask before anything else (R4)


# ------------------------------------------------------------------ an OS that does not ship yet
@pytest.mark.parametrize(
    ("local", "frozen", "allowed"),
    [
        ('{"shipped": true}', False, True),  # from source, the developer said so
        ('{"shipped": true}', True, False),  # the installed backend never reads the file
        ('{"shipped": "yes"}', False, False),
        ("not json", False, False),
        (None, False, False),
    ],
)
def test_from_source_a_gitignored_file_can_treat_this_os_as_shipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local: str | None, frozen: bool, allowed: bool
) -> None:
    from aios_backend import config
    from aios_common.platforms import UnsupportedPlatform
    from aios_common.platforms.generic import GenericPlatform

    if local is not None:
        (tmp_path / "local.json").write_text(local, "utf-8")
    monkeypatch.setattr(config, "LOCAL", tmp_path / "local.json")
    monkeypatch.setattr(config.sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(config.platforms, "current", GenericPlatform)  # never shipped
    if allowed:
        assert config.shipped_platform().id == "generic"
    else:
        with pytest.raises(UnsupportedPlatform):
            config.shipped_platform()


def test_the_local_file_is_never_committed() -> None:
    from aios_backend import config

    ignored = (config.REPO_ROOT / ".gitignore").read_text("utf-8").splitlines()
    assert config.DEV_DIR.name + "/" in ignored and config.DEV_DIR.name == ".dev"
