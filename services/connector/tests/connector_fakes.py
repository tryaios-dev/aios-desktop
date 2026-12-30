"""Fakes for the connector tests: a stream pair, a link connection and the backend."""

import asyncio
import json
from collections.abc import Iterator
from typing import Any

from aios_connector import frames
from aios_connector.backend import BackendError


class FakeBi:
    """One bidirectional stream: what the phone wrote, and what the connector writes back."""

    def __init__(self, *requests: dict[str, Any]) -> None:
        self.incoming = b"".join(frames.encode(r) for r in requests)
        self.out = b""
        self.finished = False

    async def read_exact(self, n: int) -> bytes:
        chunk, self.incoming = self.incoming[:n], self.incoming[n:]
        return chunk

    async def write_all(self, data: bytes) -> None:
        self.out += data

    async def finish(self) -> None:
        self.finished = True

    def replies(self) -> list[dict[str, Any]]:
        out, data = [], self.out
        while data:
            size = int.from_bytes(data[:4], "big")
            out.append(json.loads(data[4 : 4 + size]))
            data = data[4 + size :]
        return out


class FakeConn:
    def __init__(
        self,
        device: str,
        streams: list[FakeBi],
        addresses: list[str] | None = None,
        selected: str | None = None,
    ):
        self.device = device
        self.streams = list(streams)
        self.addresses = addresses if addresses is not None else ["192.168.1.30:40000"]
        self.selected = selected  # the path iroh selected; None: not reported
        self.closed: tuple[int, bytes] | None = None
        self.read_any = False

    def remote_id(self) -> str:
        return self.device

    async def accept_bi(self) -> FakeBi:
        self.read_any = True
        if self.closed is not None or not self.streams:
            await asyncio.sleep(0.05)
            raise ConnectionError("closed")
        return self.streams.pop(0)

    def close(self, code: int, reason: bytes) -> None:
        self.closed = (code, reason)

    def remote_addresses(self) -> list[str]:
        return self.addresses

    def selected_path(self) -> str | None:
        return self.selected


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any, str | None]] = []
        self.replies: dict[str, Any] = {}
        self.events_out: list[tuple[str, Any]] = []

    def json(
        self,
        method: str,
        path: str,
        body: Any = None,
        device: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        self.calls.append((method, path, body, device))
        found = self.replies.get(path, {})
        if isinstance(found, BackendError):
            raise found
        return found

    def events(self, path: str, body: Any, device: str) -> Iterator[tuple[str, Any]]:
        self.calls.append(("POST", path, body, device))
        yield from self.events_out
