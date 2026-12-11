"""Orphan clean-up at start-up (IPC-52, AC-09 "verified after a forced crash")."""

import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from aios_backend.engine.launcher import EXE
from aios_backend.engine.orphans import is_orphan, kill_orphans


class FakeProc:
    def __init__(self, exe: Path, parent: object | None, name: str = EXE) -> None:
        self._exe, self._parent, self._name = exe, parent, name
        self.killed = False

    def name(self) -> str:
        return self._name

    def exe(self) -> str:
        return str(self._exe)

    def parent(self) -> object | None:
        return self._parent

    def kill(self) -> None:
        self.killed = True


class FakeParent:
    def __init__(self, pid: int, name: str = "backend") -> None:
        self.pid = pid
        self._name = name

    def name(self) -> str:
        return self._name

    def uids(self) -> object:
        return type("Uids", (), {"real": os.getuid() if hasattr(os, "getuid") else 0})()


def test_only_engines_from_this_installation_without_a_parent_are_orphans(tmp_path: Path) -> None:
    root = tmp_path / "llama"
    mine = root / "cpu" / EXE
    other = tmp_path / "elsewhere" / EXE
    assert is_orphan(FakeProc(mine, None), root)  # type: ignore[arg-type]
    assert not is_orphan(FakeProc(mine, FakeParent(4242)), root)  # type: ignore[arg-type]  # owner alive
    assert not is_orphan(FakeProc(other, None), root)  # type: ignore[arg-type]  # not ours
    assert not is_orphan(FakeProc(mine, None, name="python"), root)  # type: ignore[arg-type]


@pytest.mark.skipif(sys.platform == "win32", reason="re-parenting to init is POSIX")
def test_posix_orphan_is_reparented_to_init(tmp_path: Path) -> None:
    assert is_orphan(FakeProc(tmp_path / "llama" / "cpu" / EXE, FakeParent(1)), tmp_path / "llama")  # type: ignore[arg-type]


def test_kill_orphans_kills_only_orphans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "llama"
    orphan = FakeProc(root / "cpu" / EXE, None)
    owned = FakeProc(root / "cpu" / EXE, FakeParent(4242))
    monkeypatch.setattr(psutil, "wait_procs", lambda procs, timeout: (procs, []))
    assert kill_orphans(root, [orphan, owned]) == 1  # type: ignore[list-item]
    assert orphan.killed and not owned.killed


@pytest.mark.skipif(sys.platform != "win32", reason="real orphan: Windows (no re-parenting)")
def test_ac_09_real_orphan_left_by_a_crash_is_killed(tmp_path: Path) -> None:
    """An engine whose parent died without cleaning up, then a backend start."""
    root = tmp_path / "llama"
    (root / "cpu").mkdir(parents=True)
    exe = root / "cpu" / EXE
    # Stand-in engine: a copy of the Python base interpreter under the engine's name.
    base = Path(sys.base_prefix) / "python.exe"
    for dll in Path(sys.base_prefix).glob("*.dll"):
        (root / "cpu" / dll.name).write_bytes(dll.read_bytes())
    exe.write_bytes(base.read_bytes())
    # The "crashed backend" starts the engine and dies at once, leaving it behind.
    launcher = subprocess.run(  # noqa: S603 - test helper
        [
            sys.executable,
            "-c",
            "import os, subprocess, sys; "
            f"p = subprocess.Popen([r'{exe}', '-c', 'import time; time.sleep(120)'], "
            f"env={{**os.environ, 'PYTHONHOME': r'{sys.base_prefix}'}}, "
            "creationflags=subprocess.DETACHED_PROCESS); "
            "print(p.pid)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    pid = int(launcher.stdout.strip())
    orphan = psutil.Process(pid)
    try:
        assert orphan.is_running()
        assert kill_orphans(root) == 1
        deadline = time.monotonic() + 10
        while orphan.is_running() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not orphan.is_running()
    finally:
        if orphan.is_running():
            orphan.kill()


@pytest.mark.skipif(sys.platform != "linux", reason="real orphan: Linux re-parenting")
def test_t11_real_orphan_left_by_a_crash_is_killed_on_linux(tmp_path: Path) -> None:
    """T11: a hand-made orphan is ended at the next start. A stand-in engine (a copy of sleep
    under the engine's name) is started without the platform's parent-death tie by a process that
    then exits, so the kernel hands it to init or the user's systemd (B7)."""
    root = tmp_path / "llama"
    (root / "cpu").mkdir(parents=True)
    exe = root / "cpu" / EXE
    # Stand-in engine: a copy of the base Python interpreter under the engine's name. Not
    # sleep: on newer Ubuntu releases sleep is a multi-call binary that exits when renamed.
    base = Path(sys._base_executable).resolve()  # noqa: SLF001 - the real interpreter, not a venv shim
    exe.write_bytes(base.read_bytes())
    exe.chmod(0o755)
    env = {
        **os.environ,
        "PYTHONHOME": sys.base_prefix,
        "LD_LIBRARY_PATH": f"{Path(sys.base_prefix) / 'lib'}:{os.environ.get('LD_LIBRARY_PATH', '')}",
    }
    launcher = subprocess.run(  # noqa: S603 - test helper
        [
            sys.executable,
            "-c",
            "import subprocess, sys; "
            f"p = subprocess.Popen([{str(exe)!r}, '-c', 'import time; time.sleep(120)'], "
            "start_new_session=True, "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            "print(p.pid)",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    pid = int(launcher.stdout.strip())
    engine = psutil.Process(pid)
    try:
        time.sleep(0.5)  # the launcher has exited; the kernel has re-parented the engine
        assert engine.is_running(), "the stand-in engine must still be running"
        adopter = engine.parent()
        if adopter is not None and adopter.pid != 1 and adopter.name() not in ("systemd", "init"):
            pytest.skip(
                f"orphans here are adopted by {adopter.name()} (e.g. WSL), not init/systemd"
            )
        assert kill_orphans(root) == 1
        assert not engine.is_running() or engine.status() == psutil.STATUS_ZOMBIE
    finally:
        if engine.is_running():
            engine.kill()
