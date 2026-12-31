"""Crash recovery for the evidence writer (report 16 Nov: "a writer that exits after start is not
restarted yet").

The backend starts the writer again the next time it needs it. Nothing is lost while it is down:
events wait in the outbox (F-05) and the pump replays them in order once the new writer answers.
A writer that keeps exiting is not restarted in a loop.
"""

import sys
from pathlib import Path
from typing import Any

import pytest

from aios_backend.config import Settings
from aios_backend.evidence import process as writer_process
from aios_backend.evidence.client import WriterUnavailable
from aios_backend.evidence.process import (
    MAX_RESTARTS,
    SupervisedWriter,
    WriterProcess,
    WriterStartError,
)


class FakeProc:
    def __init__(self) -> None:
        self.code: int | None = None
        self.terminated = False

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.terminated = True
        self.code = 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.code = -9


class FakeClient:
    def __init__(self, n: int) -> None:
        self.n = n

    def status(self) -> dict[str, Any]:
        return {"writer": self.n}


class Starter:
    def __init__(self) -> None:
        self.started: list[FakeProc] = []
        self.fail = False

    def __call__(self) -> WriterProcess:
        if self.fail:
            raise WriterStartError("writer_start_timeout")
        proc = FakeProc()
        self.started.append(proc)
        return WriterProcess(proc, 1000 + len(self.started), FakeClient(len(self.started)))  # type: ignore[arg-type]


def test_a_running_writer_is_used_as_it_is() -> None:
    start = Starter()
    writer = SupervisedWriter(start)
    assert writer.status() == {"writer": 1}
    assert writer.status() == {"writer": 1}
    assert len(start.started) == 1


def test_a_writer_that_exited_is_started_again_on_the_next_call() -> None:
    start = Starter()
    writer = SupervisedWriter(start)
    start.started[0].code = 1  # crashed
    assert writer.status() == {"writer": 2}
    assert len(start.started) == 2


def test_a_writer_that_keeps_exiting_is_not_restarted_in_a_loop() -> None:
    start = Starter()
    writer = SupervisedWriter(start, now=lambda: 100.0)
    for _ in range(MAX_RESTARTS):
        start.started[-1].code = 1
        writer.status()
    start.started[-1].code = 1
    with pytest.raises(WriterUnavailable):
        writer.status()
    assert len(start.started) == MAX_RESTARTS + 1


def test_restarts_are_allowed_again_after_a_quiet_while() -> None:
    start = Starter()
    clock = [100.0]
    writer = SupervisedWriter(start, now=lambda: clock[0])
    for _ in range(MAX_RESTARTS):
        start.started[-1].code = 1
        writer.status()
    clock[0] += 3600
    start.started[-1].code = 1
    assert writer.status() == {"writer": MAX_RESTARTS + 2}


def test_a_failed_restart_is_reported_as_unavailable() -> None:
    start = Starter()
    writer = SupervisedWriter(start)
    start.started[0].code = 1
    start.fail = True
    with pytest.raises(WriterUnavailable):
        writer.status()
    start.fail = False
    assert writer.status() == {"writer": 2}  # the next call tries again


def test_stop_ends_the_current_writer() -> None:
    start = Starter()
    writer = SupervisedWriter(start)
    writer.stop()
    assert start.started[0].terminated


def test_ipc_40_the_installed_writer_also_gets_what_the_key_store_needs(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The writer reads its signing key from the OS key store, so its environment is the one the
    platform gives a child that reads the key store (``child_env(..., key_store=True)``: macOS,
    the real HOME, through which the login keychain is found; Linux, the session bus). Without
    it the writer started but found no key."""
    resources = tmp_path / "resources"
    (resources / "backend").mkdir(parents=True)
    (resources / "evidence-writer").mkdir()
    (resources / "evidence-writer" / writer_process.EXE).write_bytes(b"")

    class Platform:
        def child_env(
            self, bin_dir: Path, temp_dir: Path, *, key_store: bool = False
        ) -> dict[str, str]:
            return {"PATH": str(bin_dir), "HOME": "/Users/someone" if key_store else str(temp_dir)}

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(resources / "backend" / "backend"))
    monkeypatch.setattr(writer_process.platforms, "current", Platform)
    argv, env = writer_process.command(settings)
    assert argv[0] == str(resources / "evidence-writer" / writer_process.EXE)
    assert env == {"PATH": str(resources / "evidence-writer"), "HOME": "/Users/someone"}
