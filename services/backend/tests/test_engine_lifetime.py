"""The process manager with the real llama-server (D-05, AC-09).

Skipped unless AIOS_LLAMA_SERVER (a built llama-server inside a ``cpu`` folder) and
AIOS_TEST_MODEL (a small GGUF) are set, as in the CI engine jobs.
"""

import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
import pytest
from fastapi.testclient import TestClient
from tests.engine_support import MODEL, SERVER, ask, client, local_app, needs_engine

from aios_backend.config import Settings
from db.session import Database

pytestmark = needs_engine


def _answer(c: TestClient) -> None:
    assert ask(c).strip()


def _wait_gone(pid: int, timeout: float = 15) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:  # it may exit between any two checks
            return True
        time.sleep(0.1)
    return False


def _wait_health(c: TestClient, done: Callable[[dict[str, Any]], bool], timeout: float = 5) -> Any:
    deadline = time.monotonic() + timeout
    while True:
        health = c.get("/health").json()
        if done(health) or time.monotonic() > deadline:
            return health
        time.sleep(0.05)


def test_idle_unload_frees_the_engine_and_the_next_message_restarts_it(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    with client(local_app(settings, db, tmp_path, engine_idle_unload_s=1.0)) as c:
        _answer(c)
        health = c.get("/health").json()
        assert health["engine"] == "ok" and health["engine_model"] == Path(str(MODEL)).name
        proc = c.app.state.engine._engine.process  # type: ignore[attr-defined]
        assert proc.stdin.closed  # IPC-53: key written, pipe closed by the parent
        pid = proc.pid

        assert _wait_gone(pid), "engine still running after the idle period"
        # The manager marks the engine unloaded just after the process exits; wait for that.
        health = _wait_health(c, lambda h: h["engine"] == "not_started")
        assert health["engine"] == "not_started" and health["engine_idle_unloaded"]

        _answer(c)  # no user action needed: the next message restarts it
        assert c.get("/health").json()["engine"] == "ok"


def test_ac_09_gpu_engine_dying_still_answers_from_the_cpu_build(
    settings: Settings, db: Database, tmp_path: Path
) -> None:
    """D-06: a forced GPU failure falls back to CPU within one answer, with the notice flag.

    The "GPU build" is a copy of the CPU build that the probe reports as having a GPU, so the
    manager picks it; killing it is the forced failure."""
    from aios_backend.components import Components
    from aios_backend.engine import EngineManager
    from aios_common import platforms

    gpu_build = platforms.current().gpu_build  # vulkan, or metal on macOS
    root = tmp_path / "llama"
    shutil.copytree(Path(str(SERVER)).parent, root / "cpu", symlinks=True)
    shutil.copytree(Path(str(SERVER)).parent, root / gpu_build, symlinks=True)
    app = local_app(settings, db, tmp_path)
    components: Components = app.state.components
    manager = EngineManager(
        root,
        tmp_path / "models",
        tmp_path / "engine-tmp",
        components,
        probe_fn=lambda d, t: ["Vulkan0"],
    )
    app.state.engine = manager
    app.state.answers._manager = manager  # the local model module asks this manager
    with client(app) as c:
        _answer(c)
        assert c.get("/health").json()["engine_build"] == gpu_build
        gpu = app.state.engine._engine.process
        gpu.kill()  # forced GPU failure, right before the next question
        _answer(c)  # still answered
        health = c.get("/health").json()
        assert health["engine_build"] == "cpu" and health["engine_cpu_fallback"]
        assert health["engine"] == "ok"


HOLDER = r"""
import asyncio, sys
from pathlib import Path
from aios_backend.components import Components
from aios_backend.engine import EngineManager
from aios_common.handshake import set_token_for_tests

set_token_for_tests("test-launch-token")  # backend.exe gets it from the stdin handshake

async def main():
    root, models, tmp = map(Path, sys.argv[1:4])
    m = EngineManager(root, models, tmp, Components())
    engine = await m.ensure()
    print(engine.process.pid, flush=True)
    await asyncio.sleep(600)

asyncio.run(main())
"""


# Windows: the Job Object. Linux: PR_SET_PDEATHSIG through setpriv (ADR 0019, B6, T11).
@pytest.mark.skipif(sys.platform not in ("win32", "linux"), reason="no kill-on-close job here")
def test_ac_09_no_engine_remains_after_the_backend_is_killed(tmp_path: Path) -> None:
    """TerminateProcess / SIGKILL on the backend (no clean-up code runs): its engine dies with
    it."""
    models = tmp_path / "models"
    models.mkdir()
    shutil.copy(str(MODEL), models / "test.gguf")
    backend = subprocess.Popen(  # noqa: S603 - test helper
        [
            sys.executable,
            "-c",
            HOLDER,
            str(Path(str(SERVER)).parent.parent),
            str(models),
            str(tmp_path / "engine-tmp"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert backend.stdout is not None
        engine_pid = int(backend.stdout.readline())
        assert psutil.Process(engine_pid).is_running()
        backend.kill()  # TerminateProcess: no clean-up code runs
        backend.wait()
        assert _wait_gone(engine_pid), "llama-server survived the backend"
    finally:
        if backend.poll() is None:
            backend.kill()
