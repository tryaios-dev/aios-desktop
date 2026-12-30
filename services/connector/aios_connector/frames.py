"""Frames on the link (process-ipc v2, IPC-82; device API v1, section 3): a 4-byte big-endian
length, then that many bytes of UTF-8 JSON, at most 64 KiB."""

import json
import re
import struct
from typing import Any, Protocol

MAX_FRAME = 65536
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
CALLS = frozenset(
    {
        "hello",
        "projects",
        "conversations",
        "open",
        "new",
        "send",
        "generation",
        "stop",
        "search",
        "collections",
        "disconnect",
    }
)


class FrameError(Exception):
    """A frame that is too large, cut short or not one JSON object."""


class Reader(Protocol):
    async def read_exact(self, n: int) -> bytes: ...


class Writer(Protocol):
    async def write_all(self, data: bytes) -> None: ...


def encode(obj: dict[str, Any]) -> bytes:
    body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_FRAME:
        raise FrameError("frame too large")
    return struct.pack(">I", len(body)) + body


def decode(body: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise FrameError("not JSON") from None
    if not isinstance(obj, dict):
        raise FrameError("not an object")
    return obj


async def read(stream: Reader) -> dict[str, Any]:
    head = await stream.read_exact(4)
    if len(head) != 4:
        raise FrameError("cut short")
    (size,) = struct.unpack(">I", head)
    if size > MAX_FRAME:
        raise FrameError("frame too large")
    body = await stream.read_exact(size)
    if len(body) != size:
        raise FrameError("cut short")
    return decode(body)


async def write(stream: Writer, obj: dict[str, Any]) -> None:
    await stream.write_all(encode(obj))


def request(obj: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """(id, call, args) of a valid request frame; FrameError otherwise."""
    call_id, call, args = obj.get("id"), obj.get("call"), obj.get("args", {})
    if obj.get("v") != 1 or not isinstance(call_id, str) or not _ID.fullmatch(call_id):
        raise FrameError("bad request")
    if call not in CALLS or not isinstance(args, dict):
        raise FrameError("bad request")
    return call_id, str(call), args
