"""Start-up phases in the log (Ready for testing M3): names and milliseconds, nothing else."""

import asyncio
import json
import logging
import threading

import pytest

from aios_backend.config import Settings
from aios_backend.serving import serve
from aios_backend.startup_timing import Phases, since_process_start_ms
from aios_common.logging import ContentFreeFormatter
from db.session import Database


class Recording(Phases):
    def __init__(self) -> None:
        super().__init__()
        self.names: list[str] = []

    def mark(self, event: str) -> None:
        self.names.append(event)
        super().mark(event)


def test_m3_a_phase_line_holds_only_its_name_and_milliseconds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="aios.startup")
    Phases().mark("startup.migrate")
    record = next(r for r in caplog.records if r.name == "aios.startup")
    line = json.loads(ContentFreeFormatter().format(record))
    assert set(line) == {"ts", "level", "logger", "event", "duration_ms"}
    assert line["event"] == "startup.migrate"
    assert isinstance(line["duration_ms"], int) and line["duration_ms"] >= 0


def test_m3_the_process_age_is_a_positive_number_of_milliseconds() -> None:
    assert since_process_start_ms() > 0


def test_m3_serve_marks_each_start_up_step_before_ready(
    settings: Settings, db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="aios.startup")
    phases = Recording()
    announced = threading.Event()
    marked_at_ready: list[str] = []

    def on_ready(port: int, gateway_port: int | None = None) -> None:
        marked_at_ready.extend(phases.names)
        announced.set()

    loop = asyncio.new_event_loop()

    def run() -> None:
        try:
            loop.run_until_complete(serve(settings, db, 0, on_ready, phases=phases))
        except asyncio.CancelledError:
            pass  # how the test stops the server

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert announced.wait(15), "READY never announced"
        assert marked_at_ready == ["startup.app", "startup.api", "startup.gateway"]
        lifespan = [r.msg for r in caplog.records if str(r.msg).startswith("startup.lifespan.")]
        assert lifespan == [
            "startup.lifespan.engine",
            "startup.lifespan.hardware",
            "startup.lifespan.writer",
        ]
    finally:
        for task in asyncio.all_tasks(loop):
            loop.call_soon_threadsafe(task.cancel)
        thread.join(10)
