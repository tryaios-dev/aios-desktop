"""Calls to the backend's /device/v1 and /connector/v1 on 127.0.0.1, with the connector token
(process-ipc v2, IPC-71, IPC-72). The connector reads no body it forwards."""

import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

# The backend's error, as the device API's codes (device API v1, section 3).
CODES = frozenset(
    {
        "device",
        "locked",
        "not_found",
        "read_only",
        "busy",
        "duplicate",
        "invalid",
        "update_app",
        "unavailable",
        "internal",
    }
)


class BackendError(Exception):
    """``str(exc)`` is a device API error code; ``status`` the HTTP status."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def code_of(status: int, body: bytes) -> str:
    try:
        found = json.loads(body).get("error")
    except (ValueError, AttributeError):
        found = None
    if isinstance(found, str) and found in CODES:
        return found
    if status == 422:
        return "invalid"
    if status == 404:
        return "not_found"
    if status == 423:
        return "locked"
    if status == 403:
        return "device"
    if status == 503:
        return "unavailable"
    return "internal"


class Backend:
    def __init__(self, port: int, token: str, timeout: float = 60.0) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.token = token
        self.timeout = timeout
        # Never a proxy: the backend is on loopback (IPC-78 builds the environment from scratch).
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def _request(
        self, method: str, path: str, body: Any = None, device: str | None = None
    ) -> urllib.request.Request:
        data = None if body is None else json.dumps(body).encode()
        # http://127.0.0.1 only: the base is fixed here, the path comes from this package.
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310
        req.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if device is not None:
            req.add_header("AIOS-Device", device)
        return req

    def json(
        self,
        method: str,
        path: str,
        body: Any = None,
        device: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        try:
            with self._open(
                self._request(method, path, body, device), timeout=timeout or self.timeout
            ) as r:
                raw = r.read()
        except urllib.error.HTTPError as err:
            raise BackendError(code_of(err.code, err.read() or b"{}"), err.code) from None
        except (urllib.error.URLError, OSError):
            raise BackendError("unavailable", 503) from None
        return json.loads(raw) if raw else None

    def events(self, path: str, body: Any, device: str) -> Iterator[tuple[str, Any]]:
        """The device API's Server-Sent Events for ``send``, one (event, data) at a time."""
        try:
            response = self._open(self._request("POST", path, body, device), timeout=600)
        except urllib.error.HTTPError as err:
            raise BackendError(code_of(err.code, err.read() or b"{}"), err.code) from None
        except (urllib.error.URLError, OSError):
            raise BackendError("unavailable", 503) from None
        with response:
            if not response.headers.get("Content-Type", "").startswith("text/event-stream"):
                yield "done", json.loads(response.read() or b"{}")
                return
            event: str | None = None
            for raw in response:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event is not None:
                    yield event, json.loads(line[6:])
                    event = None
