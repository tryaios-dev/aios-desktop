"""Start and stop the Desktop Connector (process-ipc v2, IPC-73 to IPC-78; ADR 0023).

The connector runs only while phone access is on. The backend writes one frame to its stdin,
``{"token": derive(T, connector), "backend_port": <port>, "remote": false}``, closes it and reads
one READY line with the host's endpoint id. With remote access on (MOB-CONN-01, only while the
organisation names a relay) the frame also carries ``"remote": true`` and ``"relays": [...]``;
with it off the frame is the one above, and the connector names no relay (MOB-CONN-02). The token never appears in argv or the environment.
The connector is in the backend's kill-on-close job, so it dies with the backend however the
backend ends (MOB-ARC-01). If it exits it is started again at most 3 times in 10 minutes; the
desktop app keeps working either way.
"""

import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from aios_backend.apps.devices.pairing import PhoneRuntime
from aios_backend.config import Profile, Settings
from aios_common import platforms
from aios_common.handshake import derive
from aios_common.logging import get_logger, log_event
from aios_common.platforms import ChildJob

CONNECTOR_PURPOSE = "aios/ipc/v2/connector"
EXE = "connector" + platforms.current().exe_suffix
START_TIMEOUT_S = 30.0
MAX_RESTARTS = 3
RESTART_WINDOW_S = 600.0
_ENDPOINT = re.compile(r"[0-9a-f]{64}")

log = get_logger("connector")


def connector_token() -> bytes | None:
    """What the middleware accepts on /device/v1 and /connector/v1 (IPC-71); None before the
    launch token is known (then those paths refuse everything)."""
    try:
        return derive(CONNECTOR_PURPOSE).encode()
    except RuntimeError:
        return None


def installed_program() -> Path | None:
    """resources/connector/connector.exe next to resources/backend/ when installed."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve().parents[1] / "connector" / EXE
    return exe if exe.is_file() else None


def command(settings: Settings) -> tuple[list[str], dict[str, str] | None]:
    logs = ["--log-dir", str(settings.log_file.parent)] if settings.log_file else []
    exe = installed_program()
    if getattr(sys, "frozen", False):
        if exe is None:
            raise ConnectorStartError("connector_missing")
        temp = settings.chats_db.parent.parent / "connector-tmp"
        temp.mkdir(parents=True, exist_ok=True)
        # It reads its link key from the key store itself (IPC-74; Linux: the session bus).
        return [str(exe), *logs], platforms.current().child_env(exe.parent, temp, key_store=True)
    profile = "desktop" if settings.profile is Profile.DESKTOP else "dev"
    return [sys.executable, "-m", "aios_connector", "--profile", profile, *logs], None


class ConnectorStartError(Exception):
    """``str(exc)`` is a short code."""


class Connector:
    """One running connector process."""

    def __init__(self, proc: "subprocess.Popen[bytes]", endpoint_id: str) -> None:
        self.process = proc
        self.endpoint_id = endpoint_id

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()


def frame(token: str, backend_port: int, remote: tuple[bool, list[str]]) -> dict[str, object]:
    """The stdin frame (process-ipc v2, IPC-73). ``relays`` only with remote access on."""
    on, relays = remote
    out: dict[str, object] = {"token": token, "backend_port": backend_port, "remote": False}
    if on and relays:
        out["remote"] = True
        out["relays"] = list(relays)
    return out


def start(
    settings: Settings,
    job: ChildJob,
    backend_port: int,
    remote: tuple[bool, list[str]] = (False, []),
) -> Connector:
    argv, env = command(settings)
    token = connector_token()
    if token is None:
        raise ConnectorStartError("no_launch_token")
    proc = platforms.current().start_child(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,  # never logged (SR-07, IPC-79)
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    job.assign(proc)
    assert proc.stdin is not None and proc.stdout is not None
    sent = frame(token.decode(), backend_port, remote)
    proc.stdin.write(json.dumps(sent).encode() + b"\n")
    proc.stdin.close()  # IPC-53

    found: list[str] = []

    def read_ready() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace")
            if not line.startswith("READY "):
                continue
            try:
                endpoint = json.loads(line[6:])["endpoint_id"]
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(endpoint, str) and _ENDPOINT.fullmatch(endpoint):
                found.append(endpoint)
                return

    reader = threading.Thread(target=read_ready, daemon=True)
    reader.start()
    reader.join(START_TIMEOUT_S)
    if not found:
        if not reader.is_alive():  # its output ended: it is exiting
            try:
                proc.wait(2)
            except subprocess.TimeoutExpired:
                pass
        code = proc.poll()
        if code is None:
            proc.kill()
        # An exit code says why (the connector's own codes: 2 handshake, 4 no link library,
        # 5 no key store); otherwise it never said READY in time.
        error = "connector_start_timeout" if code is None else f"connector_exit_{code}"
        log_event(log, "connector_start_failed", error_code=error)
        raise ConnectorStartError(error)
    log_event(log, "connector_started")
    return Connector(proc, found[0])


class ConnectorManager:
    """Phone access on: a running connector, started again if it exits (IPC-76, IPC-77)."""

    def __init__(
        self,
        runtime: PhoneRuntime,
        start_connector: Callable[[], Connector],
        now: Callable[[], float] = time.monotonic,
        poll_s: float = 2.0,
    ) -> None:
        self.runtime = runtime
        self._start = start_connector
        self._now = now
        self._poll_s = poll_s
        self._lock = threading.Lock()
        self._proc: Connector | None = None
        self._wanted = False
        self._restarts: list[float] = []
        self._watcher: threading.Thread | None = None

    def switch(self, enabled: bool) -> None:
        if enabled:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        with self._lock:
            self._wanted = True
            if self._proc is None or self._proc.process.poll() is not None:
                self._launch()
        if self._watcher is None or not self._watcher.is_alive():
            self._watcher = threading.Thread(target=self._watch, name="aios-connector", daemon=True)
            self._watcher.start()

    def stop(self) -> None:
        with self._lock:
            self._wanted = False
            proc, self._proc = self._proc, None
        if proc is not None:
            proc.stop()
            log_event(log, "connector_stopped")
        self.runtime.connector_stopped()

    def restart(self) -> None:
        """Remote access changed: a running connector starts again with the new frame. Not
        counted as a restart after an exit (IPC-77). Nothing happens while phone access is off.
        Held under the lock throughout, so the watcher does not start a second one meanwhile."""
        with self._lock:
            if not self._wanted:
                return
            proc, self._proc = self._proc, None
            if proc is not None:
                proc.stop()
                log_event(log, "connector_restarting")
            self.runtime.connector_stopped()
            self._launch()

    def _launch(self) -> None:
        try:
            self._proc = self._start()
        except ConnectorStartError as exc:
            self._proc = None
            self.runtime.connector_stopped()
            log_event(log, "connector_unavailable", error_code=str(exc))
            return
        self.runtime.connector_ready(self._proc.endpoint_id)

    def _watch(self) -> None:
        while True:
            time.sleep(self._poll_s)
            with self._lock:
                if not self._wanted:
                    return
                proc = self._proc
                if proc is not None and proc.process.poll() is None:
                    continue
                if proc is not None:
                    log_event(log, "connector_exited", error_code=f"exit_{proc.process.poll()}")
                self.runtime.connector_stopped()
                at = self._now()
                self._restarts = [t for t in self._restarts if at - t < RESTART_WINDOW_S]
                if len(self._restarts) >= MAX_RESTARTS:
                    self._proc = None
                    continue  # left down; the page says phone access stopped
                self._restarts.append(at)
                self._launch()
