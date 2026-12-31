"""What phone access holds in memory while the backend runs (ADR 0023, device API v1 section 5).

- The pairing window: a one-time secret for 120 s, at most 5 wrong secrets, one phone at a time
  (MOB-PAIR-02). The secret is never logged, stored or sent to the renderer as text: the QR code
  is drawn here as a PNG.
- What the connector reported: the host's endpoint id and its on-link addresses.
- Which phones are connected now, and how (MOB-CONN-04, MOB-DEV-01).
- A version number the connector waits on (``/connector/v1/watch``): it changes whenever the
  set of allowed phones, the lock or the pairing window changes, so the connector closes a
  removed or locked phone's sessions at once (VAL-11).
"""

import base64
import hashlib
import hmac
import io
import json
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import segno

WINDOW_S = 120.0
MAX_ATTEMPTS = 5
WAIT_S = 25.0
QR_PREFIX = "aios-pair:1:"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def matching_code(host: str, phone: str, secret: str) -> str:
    """Device API v1 section 5, step 5; pinned by golden-vectors/pairing-codes.json."""
    digest = hashlib.sha256(f"aios-pair-v1|{host}|{phone}|{secret}".encode()).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 1_000_000:06d}"


def qr_text(host: str, addresses: list[str], secret: str, expires: int, host_name: str) -> str:
    payload = {"h": host, "a": addresses, "s": secret, "e": expires, "n": host_name}
    return QR_PREFIX + b64url(json.dumps(payload, separators=(",", ":")).encode())


def qr_png(text: str) -> str:
    """The QR code as a PNG data URL: the renderer shows a picture and never holds the text."""
    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="png", scale=8, border=3)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


@dataclass
class Request:
    """A phone that presented the right secret and waits for approval at the computer."""

    request_id: str
    endpoint_id: str
    name: str
    platform: str
    code: str
    state: str = "waiting"  # waiting | approved | rejected | expired


@dataclass
class Window:
    secret: str
    opened: float
    expires_at: int  # unix seconds, for the QR code and the page
    attempts: int = 0
    request: Request | None = None
    closed: bool = False

    def expired(self, now: float) -> bool:
        return now - self.opened > WINDOW_S


class PairingRefused(Exception):
    """``str(exc)`` is the device API error code: no_window, bad_secret, expired, busy."""


@dataclass
class PhoneRuntime:
    host_name: str
    endpoint_id: str | None = None
    addresses: list[str] = field(default_factory=list)
    # The connector has reported its addresses since it started: until then an empty list means
    # "not known yet", not "not on a network".
    addresses_known: bool = False
    home_relay: str | None = None  # remote access: the relay the connector is reachable at now
    connected: dict[str, str] = field(default_factory=dict)  # device id -> path
    kicked: list[str] = field(default_factory=list)  # sessions to end once (Disconnect now)
    window: Window | None = None
    finished: dict[str, Request] = field(default_factory=dict)
    running: bool = False
    version: int = 0
    # Counts what phones changed in conversations (new, send, answer done, stop): the Phones and
    # tablets page reads it so the window's lists follow without a reload. No content, no ids.
    chats: int = 0
    _cond: threading.Condition = field(default_factory=threading.Condition)
    clock: Callable[[], float] = time.monotonic

    def _now(self) -> float:
        return self.clock()

    def changed(self) -> None:
        with self._cond:
            self.version += 1
            self._cond.notify_all()

    def chats_changed(self) -> None:
        with self._cond:
            self.chats += 1

    def wait_for_change(self, after: int, timeout: float = WAIT_S) -> int:
        with self._cond:
            self._cond.wait_for(lambda: self.version != after, timeout)
            return self.version

    def connector_ready(self, endpoint_id: str) -> None:
        self.endpoint_id = endpoint_id
        self.running = True
        # addresses_known is left alone: connector_stopped() cleared it, and the first address
        # report can arrive before this line runs (it is sent straight after READY).
        self.changed()

    def connector_stopped(self) -> None:
        self.running = False
        self.addresses = []
        self.addresses_known = False
        self.home_relay = None
        self.connected.clear()
        self.close_window()
        self.changed()

    # Pairing window ---------------------------------------------------------------------------

    def open_window(self) -> Window:
        self.close_window()
        self.window = Window(
            secret=b64url(secrets.token_bytes(32)),
            opened=self._now(),
            expires_at=int(time.time() + WINDOW_S),
        )
        self.changed()
        return self.window

    def close_window(self) -> None:
        window = self.window
        if window is None:
            return
        if window.request is not None and window.request.state == "waiting":
            window.request.state = "expired"
            self.finished[window.request.request_id] = window.request
        window.closed = True
        self.window = None
        self.changed()

    def current(self) -> Window | None:
        window = self.window
        if (
            window is not None
            and window.expired(self._now())
            and (window.request is None or window.request.state == "waiting")
        ):
            self.close_window()
            return None
        return self.window

    def claim(self, endpoint_id: str, secret: str, name: str, platform: str) -> Request:
        """A phone presents the secret (step 4). The secret is compared in constant time."""
        window = self.current()
        if window is None or window.closed:
            raise PairingRefused("no_window")
        if window.request is not None:
            raise PairingRefused("busy")
        if not hmac.compare_digest(secret.encode(), window.secret.encode()):
            window.attempts += 1
            if window.attempts >= MAX_ATTEMPTS:
                self.close_window()
                raise PairingRefused("expired")
            raise PairingRefused("bad_secret")
        if self.endpoint_id is None:
            raise PairingRefused("no_window")
        window.request = Request(
            request_id=str(uuid.uuid4()),
            endpoint_id=endpoint_id,
            name=name,
            platform=platform,
            code=matching_code(self.endpoint_id, endpoint_id, window.secret),
        )
        self.changed()
        return window.request

    def waiting(self, request_id: str) -> Request | None:
        window = self.window
        if window is not None and window.request is not None:
            if window.request.request_id == request_id:
                return window.request
        return self.finished.get(request_id)

    def decide(self, request_id: str, state: str) -> Request | None:
        """approved or rejected at the computer; the secret is destroyed either way (step 7)."""
        window = self.window
        if window is None or window.request is None or window.request.request_id != request_id:
            return None
        if window.request.state != "waiting":
            return None
        window.request.state = state
        self.finished[request_id] = window.request
        self.window = None
        self.changed()
        return self.finished[request_id]

    def wait_decision(self, request_id: str, timeout: float = WAIT_S) -> Request | None:
        deadline = self._now() + timeout
        seen = self.version
        while True:
            request = self.waiting(request_id)
            if request is None or request.state != "waiting":
                return request
            if self.current() is None:  # the window ran out while waiting
                return self.waiting(request_id)
            left = deadline - self._now()
            if left <= 0:
                return request
            seen = self.wait_for_change(seen, min(left, 1.0))

    # Sessions ----------------------------------------------------------------------------------

    def session(self, endpoint_id: str, event: str, path: str) -> None:
        if event == "open":
            self.connected[endpoint_id] = path
        else:
            self.connected.pop(endpoint_id, None)

    def kick(self, endpoint_id: str) -> None:
        self.kicked.append(endpoint_id)
        self.changed()

    def take_kicked(self) -> list[str]:
        out, self.kicked = self.kicked, []
        return out
