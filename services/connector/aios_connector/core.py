"""What the connector does with each connection (process-ipc v2 section 6, device API v1).

- ``aios/pair/1``: only while a pairing window is open. The phone's secret goes to the backend,
  which decides; the connector relays the answer (device API v1, section 5).
- ``aios/device/1``: only from a key the backend lists as allowed right now. An unknown key is
  closed before any request is read, and reported (MOB-PAIR-07). Each call goes to
  ``/device/v1/<call>`` with the key the link proved; the backend checks it again.
- The list of allowed keys comes from ``/connector/v1/watch``: a key that is removed or locked
  loses its sessions at once (VAL-11, MOB-AVL-02).
- The reason a phone hears (MOB-AVL-02): "device" only when the key really is not paired;
  "locked" while access is locked, "off" while phone access is off, and "starting" until the
  first watch answer (the connector does not know yet who is paired).
- Local only (IPC-81): a connection whose path is not on-link is closed. With remote access on
  (IPC-83) a paired phone may also come direct from elsewhere or through the organisation's
  relay; pairing stays on-link only either way.
- The path (MOB-CONN-04): each session report names it, "local", "direct" or "relay", from the
  path the link library selected.

Logs hold event names, the first 8 hex of a key, counts and error kinds; never a question, an
answer, a title, a secret or a code (IPC-79).
"""

import asyncio
import contextlib
from collections.abc import Callable, Iterable
from typing import Any, Protocol

from aios_common.logging import get_logger, log_event
from aios_connector import frames
from aios_connector.backend import Backend, BackendError
from aios_connector.frames import FrameError

ALPN_PAIR = b"aios/pair/1"
ALPN_DEVICE = b"aios/device/1"
PAIR_LIMIT_S = 140.0

log = get_logger("connector")


class Bi(Protocol):
    async def read_exact(self, n: int) -> bytes: ...
    async def write_all(self, data: bytes) -> None: ...
    async def finish(self) -> None: ...


class Conn(Protocol):
    def remote_id(self) -> str: ...
    async def accept_bi(self) -> Bi: ...
    def close(self, code: int, reason: bytes) -> None: ...
    def remote_addresses(self) -> list[str]: ...
    def selected_path(self) -> str | None: ...


def _event(name: str, *, call: str | None = None, code: str | None = None) -> None:
    """Content-free (IPC-79): the event, the call's name and an error code; never a key."""
    log_event(log, name, component=call, error_code=code)


class Connector:
    def __init__(
        self,
        backend: Backend,
        is_local: Callable[[str], bool],
        run: Callable[..., Any] = asyncio.to_thread,
        remote: bool = False,
    ) -> None:
        self.backend = backend
        self.is_local = is_local
        self.run = run
        # Remote access on, with the organisation's relays in the link (IPC-83).
        self.remote = remote
        self.peers: set[str] = set()
        self.locked = False
        # Phone access on at the computer; a watch answer without the field means on.
        self.enabled = True
        # False until the first watch answer: before it, who is paired is not known.
        self.ready = False
        self.pairing = False
        self.version = -1
        self.sessions: dict[str, set[Conn]] = {}

    # The backend's view of who may connect -------------------------------------------------------

    def apply(self, watch: dict[str, Any]) -> None:
        self.version = int(watch.get("version", self.version))
        self.locked = bool(watch.get("locked"))
        self.enabled = watch.get("enabled") is not False
        self.pairing = bool(watch.get("pairing"))
        self.peers = {p for p in watch.get("peers") or [] if isinstance(p, str)}
        self.ready = True
        for device in list(self.sessions):
            if device not in self.peers:
                self._close_device(device, self._why_not(removed=b"removed"))
        for device in watch.get("kick") or []:
            if isinstance(device, str):
                self._close_device(device, b"disconnected")

    async def watch_forever(self) -> None:
        while True:
            try:
                found = await self.run(
                    self.backend.json,
                    "GET",
                    f"/connector/v1/watch?version={self.version}",
                    None,
                    None,
                    40.0,
                )
                self.apply(found)
            except BackendError as err:
                _event("watch_failed", code=err.code)
                await asyncio.sleep(1.0)

    def _why_not(self, removed: bytes = b"device") -> bytes:
        """Why a key is not in the list now: locked, off, or really not paired (MOB-AVL-02)."""
        if self.locked:
            return b"locked"
        if not self.enabled:
            return b"off"
        return removed

    def _close_device(self, device: str, reason: bytes) -> None:
        for conn in self.sessions.pop(device, set()):
            with contextlib.suppress(Exception):  # already closed
                conn.close(403, reason)
        _event("sessions_closed", code=reason.decode())

    # Connections -------------------------------------------------------------------------------

    async def handle(self, alpn: bytes, conn: Conn) -> None:
        device = conn.remote_id()
        # Pairing is on-link only; the device API too, unless remote access is on (IPC-83).
        if (alpn == ALPN_PAIR or not self.remote) and not self._local(conn):
            _event("connection_refused", code="not_local")
            conn.close(403, b"not_local")
            return
        if alpn == ALPN_PAIR:
            if not self.pairing:
                conn.close(403, b"no_window")
                return
            await self.pair(conn, device)
        elif alpn == ALPN_DEVICE:
            if not self.ready:  # AIOS is starting: the phone retries, it is not removed
                _event("connection_refused", code="starting")
                conn.close(503, b"starting")
                return
            if device not in self.peers:
                reason = self._why_not()
                _event(
                    "connection_refused",
                    code="unknown_key" if reason == b"device" else reason.decode(),
                )
                await self._report(device, "refused", self.path(conn))
                conn.close(403, reason)
                return
            await self.session(conn, device)
        else:
            conn.close(400, b"alpn")

    def _local(self, conn: Conn) -> bool:
        addresses = conn.remote_addresses()
        return bool(addresses) and all(self.is_local(a) for a in addresses)

    def path(self, conn: Conn) -> str:
        """MOB-CONN-04: "relay", "local" (on-link) or "direct" (an IP path off this network),
        from the path the link selected; without one, from the paths it has."""
        try:
            selected = conn.selected_path()
        except Exception:
            selected = None
        addresses = [selected] if selected else conn.remote_addresses()
        if not addresses or "relay" in addresses:
            return "relay" if addresses else "local"
        return "local" if all(self.is_local(a) for a in addresses) else "direct"

    async def _report(self, device: str, event: str, path: str = "local") -> None:
        try:
            await self.run(
                self.backend.json,
                "POST",
                "/connector/v1/session",
                {"endpoint_id": device, "event": event, "path": path},
            )
        except BackendError:
            pass

    async def session(self, conn: Conn, device: str) -> None:
        self.sessions.setdefault(device, set()).add(conn)
        path = self.path(conn)
        await self._report(device, "open", path)
        _event("session_opened", code=path)
        try:
            while True:
                try:
                    bi = await conn.accept_bi()
                except Exception:
                    return
                if not self.remote and not self._local(conn):  # moved off this network
                    conn.close(403, b"not_local")
                    return
                now = self.path(conn)
                if now != path:  # e.g. relay -> direct once a hole is punched
                    path = now
                    await self._report(device, "open", path)
                asyncio.create_task(self.call(conn, device, bi))
        finally:
            self.sessions.get(device, set()).discard(conn)
            if not self.sessions.get(device):
                self.sessions.pop(device, None)
            await self._report(device, "close", path)
            _event("session_closed")

    async def call(self, conn: Conn, device: str, bi: Bi) -> None:
        call_id = "-"
        try:
            call_id, name, args = frames.request(await frames.read(bi))
            if name == "send":
                await self._stream(bi, device, call_id, args)
            else:
                data = await self.run(self.backend.json, "POST", f"/device/v1/{name}", args, device)
                await frames.write(bi, {"id": call_id, "ok": True, "data": data})
            _event("call", call=name)
        except FrameError:
            await self._reply_error(bi, call_id, "invalid")
        except BackendError as err:
            await self._reply_error(bi, call_id, err.code)
            _event("call_refused", code=err.code)
            if err.code in ("device", "locked", "off"):
                conn.close(403, err.code.encode())
        except Exception as exc:  # the phone went away: the host carries on (C5)
            _event("call_ended", code=type(exc).__name__)
            return
        with contextlib.suppress(Exception):  # the phone closed the stream first
            await bi.finish()

    async def _reply_error(self, bi: Bi, call_id: str, code: str) -> None:
        with contextlib.suppress(Exception):  # the phone is gone: nothing to tell
            await frames.write(bi, {"id": call_id, "ok": False, "error": code})

    async def _stream(self, bi: Bi, device: str, call_id: str, args: dict[str, Any]) -> None:
        """``send``: the device API's events as frames, in order, as they come."""
        queue: asyncio.Queue[tuple[str, Any] | BaseException | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def pump() -> None:
            try:
                for item in self.backend.events("/device/v1/send", args, device):
                    loop.call_soon_threadsafe(queue.put_nowait, item)
            except BaseException as exc:  # noqa: BLE001 - handed to the reader
                loop.call_soon_threadsafe(queue.put_nowait, exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        # If the phone goes away the reader goes on to the end: the answer finishes at the host.
        loop.run_in_executor(None, pump)
        while (item := await queue.get()) is not None:
            if isinstance(item, BaseException):
                raise item
            event, data = item
            await frames.write(bi, {"id": call_id, "event": event, "data": data})

    async def pair(self, conn: Conn, device: str) -> None:
        """Device API v1, section 5, steps 3 to 7."""
        try:
            bi = await conn.accept_bi()
            hello = await frames.read(bi)
            secret, name, platform = hello.get("secret"), hello.get("name"), hello.get("platform")
            if hello.get("v") != 1 or not all(isinstance(x, str) for x in (secret, name, platform)):
                raise FrameError("bad pairing frame")
            try:
                claimed = await self.run(
                    self.backend.json,
                    "POST",
                    "/connector/v1/pair",
                    {"endpoint_id": device, "secret": secret, "name": name, "platform": platform},
                )
            except BackendError as err:
                code = err.code if err.code != "internal" else "refused"
                await frames.write(bi, {"error": _pair_error(err.status, code)})
                await bi.finish()
                _event("pairing_refused")
                await asyncio.sleep(0.2)
                conn.close(403, b"refused")
                return
            await frames.write(bi, {"state": "waiting"})
            request_id = claimed["request_id"]
            state: dict[str, Any] = {"state": "waiting"}
            deadline = asyncio.get_running_loop().time() + PAIR_LIMIT_S
            while state.get("state") == "waiting":
                if asyncio.get_running_loop().time() > deadline:
                    state = {"state": "expired"}
                    break
                state = await self.run(
                    self.backend.json, "GET", f"/connector/v1/pair/{request_id}", None, None, 40.0
                )
            reply = {"state": state.get("state")}
            if state.get("state") == "approved":
                reply["host_name"] = state.get("host_name")
            await frames.write(bi, reply)
            await bi.finish()
            _event("pairing_done", code=str(reply["state"]))
            await asyncio.sleep(0.5)
            conn.close(0, b"done")
        except (FrameError, BackendError) as exc:
            _event("pairing_failed", code=type(exc).__name__)
            conn.close(400, b"pairing")


def _pair_error(status: int, code: str) -> str:
    """The backend refuses with no_window, bad_secret, expired or busy (devices service)."""
    if status == 403:
        return "bad_secret"
    if status == 410:
        return "expired"
    if status == 423:
        return "locked"
    return "busy" if status == 409 else code


def local_check(networks: Callable[[], Iterable[Any]]) -> Callable[[str], bool]:
    from aios_connector.local import is_local

    return lambda address: is_local(address, networks())
