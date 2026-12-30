"""Per-launch token handshake over stdin (Process and IPC Contract v1, SR-08).

The token is held only in process memory. It is never written to argv, env, logs or files.
"""

import hashlib
import hmac
import json
import re
import sys
from dataclasses import dataclass
from typing import IO

_TOKEN: bytes | None = None

MAX_FRAME_BYTES = 4096  # token-handshake.schema.json: object + LF, at most 4096 bytes
# Launch token (base64url of 32 bytes) or a derived token (64 lowercase hex).
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}|[0-9a-f]{64}")
_FIELDS = frozenset({"token", "api_port"})


class HandshakeError(Exception):
    """The stdin frame is missing or invalid. Messages never contain the frame."""


@dataclass(frozen=True)
class Handshake:
    api_port: int


def parse_frame(raw: bytes) -> tuple[bytes, int]:
    """Validate one frame against token-handshake.schema.json; return (token, api_port)."""
    if len(raw) > MAX_FRAME_BYTES:
        raise HandshakeError("frame larger than 4096 bytes")
    if not raw.endswith(b"\n"):
        raise HandshakeError("frame missing or not terminated by LF")
    try:
        frame = json.loads(raw[:-1].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HandshakeError("frame is not one JSON object") from None
    if not isinstance(frame, dict):
        raise HandshakeError("frame is not one JSON object")
    if not frame.keys() <= _FIELDS:
        raise HandshakeError("frame has unknown fields")
    token = frame.get("token")
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        raise HandshakeError("token missing or malformed")
    port = frame.get("api_port", 0)
    if type(port) is not int or not 0 <= port <= 65535:
        raise HandshakeError("api_port must be an integer 0-65535")
    return token.encode("ascii"), port


@dataclass(frozen=True)
class ConnectorFrame:
    """process-ipc v2, IPC-73: what the backend tells the connector. ``relays``: the relays for
    remote access (IPC-83), only ever with ``remote`` true; empty otherwise."""

    backend_port: int
    remote: bool
    relays: tuple[str, ...] = ()


_CONNECTOR_FIELDS = frozenset({"token", "backend_port", "remote"})
_CONNECTOR_OPTIONAL = frozenset({"relays"})
_DERIVED_RE = re.compile(r"[0-9a-f]{64}")
# IPC-83: an HTTPS relay on a lowercase DNS name, port 443, no path (network-allowlist v2 rule 7).
_RELAY_RE = re.compile(
    r"https://(?=[a-z0-9.-]{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
)
MAX_RELAYS = 2


def _relays(frame: dict[str, object]) -> tuple[str, ...]:
    if "relays" not in frame:
        return ()
    found = frame["relays"]
    if not isinstance(found, list) or len(found) > MAX_RELAYS:
        raise HandshakeError("relays must be a list of at most 2 addresses")
    if not all(isinstance(u, str) and _RELAY_RE.fullmatch(u) for u in found):
        raise HandshakeError("relays must be https addresses on a DNS name")
    if len(set(found)) != len(found):
        raise HandshakeError("relays must not repeat")
    if found and frame["remote"] is not True:
        raise HandshakeError("relays only with remote access on")
    return tuple(found)


def parse_connector_frame(raw: bytes) -> tuple[bytes, ConnectorFrame]:
    """Validate one frame against process-ipc v2 connector-handshake.schema.json."""
    if len(raw) > MAX_FRAME_BYTES:
        raise HandshakeError("frame larger than 4096 bytes")
    if not raw.endswith(b"\n"):
        raise HandshakeError("frame missing or not terminated by LF")
    try:
        frame = json.loads(raw[:-1].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HandshakeError("frame is not one JSON object") from None
    if not isinstance(frame, dict) or not (
        _CONNECTOR_FIELDS <= set(frame) <= _CONNECTOR_FIELDS | _CONNECTOR_OPTIONAL
    ):
        raise HandshakeError("frame fields are not token, backend_port, remote (and relays)")
    token = frame["token"]
    if not isinstance(token, str) or not _DERIVED_RE.fullmatch(token):
        raise HandshakeError("token missing or malformed")
    port = frame["backend_port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise HandshakeError("backend_port must be an integer 1-65535")
    if type(frame["remote"]) is not bool:
        raise HandshakeError("remote must be true or false")
    return token.encode("ascii"), ConnectorFrame(port, frame["remote"], _relays(frame))


def read_connector_handshake(stream: IO[bytes] | None = None) -> ConnectorFrame:
    """The connector's start-up (IPC-73): one frame, then stdin is closed."""
    global _TOKEN
    source = stream or sys.stdin.buffer
    raw = source.readline(MAX_FRAME_BYTES + 1)
    if stream is None:
        sys.stdin.close()
    _TOKEN, frame = parse_connector_frame(raw)
    return frame


def read_handshake(stream: IO[bytes] | None = None) -> Handshake:
    """Read exactly one frame from stdin (binary), keep the token, close stdin."""
    global _TOKEN
    source = stream or sys.stdin.buffer
    raw = source.readline(MAX_FRAME_BYTES + 1)
    if stream is None:
        sys.stdin.close()
    _TOKEN, port = parse_frame(raw)
    return Handshake(api_port=port)


def token() -> bytes:
    if _TOKEN is None:
        raise RuntimeError("launch token not received")
    return _TOKEN


def derive(purpose: str) -> str:
    """Derived token for a child (writer, engine). Distinct per purpose."""
    return hmac.new(token(), purpose.encode(), hashlib.sha256).hexdigest()


def check_bearer(header: str | None, expected: bytes | None = None) -> bool:
    if not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:].encode(), expected or token())


def set_token_for_tests(value: str) -> None:
    global _TOKEN
    _TOKEN = value.encode()
