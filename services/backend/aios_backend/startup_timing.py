"""Start-up phases in the log (Ready for testing, M3): a phase name and milliseconds, nothing else.

Each mark logs the time since the previous mark, in the ``duration_ms`` field the content-free
log already allows (SR-07). The names are fixed strings in the code, never built from data.
"""

import time

import psutil

from aios_common.logging import get_logger, log_event

log = get_logger("startup")


def since_process_start_ms() -> int:
    """Milliseconds from the start of this process: the interpreter and the imports."""
    return round((time.time() - psutil.Process().create_time()) * 1000)


class Phases:
    def __init__(self, began: float | None = None) -> None:
        self._last = time.perf_counter() if began is None else began

    def mark(self, event: str) -> None:
        now = time.perf_counter()
        log_event(log, event, duration_ms=round((now - self._last) * 1000))
        self._last = now
