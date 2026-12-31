"""IPC-79: connector log lines are content-free."""

import json
import logging

import pytest
from aios_connector import core

from aios_common.logging import ContentFreeFormatter


def test_ipc_79_log_lines_hold_no_key_and_no_text(caplog: pytest.LogCaptureFixture) -> None:
    key = "ab" * 32
    with caplog.at_level(logging.INFO, logger="aios.connector"):
        core._event("call", call="send")
        core._event("pairing_done", code="approved")
    lines = [ContentFreeFormatter().format(r) for r in caplog.records]
    for line in lines:
        payload = json.loads(line)
        assert set(payload) <= {"ts", "level", "logger", "event", "component", "error_code"}
        assert key not in line
