"""The link through iroh (process-ipc v2, IPC-80): minimal preset, no publisher DNS, built from
source without port mapping (build/iroh). No relay, unless remote access is on: then only the
organisation's relays from the stdin frame, through iroh's custom relay mode (IPC-83). Imported
only when the connector runs, so the tests and the backend never need the library."""

from collections.abc import AsyncIterator, Sequence
from typing import Any

import iroh  # the source build (build/iroh); ImportError when missing: connector exits 4

from aios_connector.core import ALPN_DEVICE, ALPN_PAIR


class IrohBi:
    def __init__(self, bi: Any) -> None:
        self._send, self._recv = bi.send(), bi.recv()

    async def read_exact(self, n: int) -> bytes:
        return bytes(await self._recv.read_exact(n))

    async def write_all(self, data: bytes) -> None:
        await self._send.write_all(data)

    async def finish(self) -> None:
        await self._send.finish()


class IrohConn:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def remote_id(self) -> str:
        return str(self._conn.remote_id())

    async def accept_bi(self) -> IrohBi:
        return IrohBi(await self._conn.accept_bi())

    def close(self, code: int, reason: bytes) -> None:
        self._conn.close(code, reason)

    def remote_addresses(self) -> list[str]:
        """The direct paths' remote addresses; a relay path counts as not local."""
        out = []
        for path in self._conn.paths():
            if path.is_relay:
                out.append("relay")
            elif path.is_ip:
                out.append(str(path.remote_addr))
        return out

    def selected_path(self) -> str | None:
        """The path iroh uses for data now (MOB-CONN-04): "relay", an "ip:port", or None."""
        for path in self._conn.paths():
            if path.is_selected:
                return "relay" if path.is_relay else str(path.remote_addr)
        return None


def relay_mode(relays: Sequence[str]) -> Any:
    """Disabled without relays (MOB-CONN-02); else exactly these relays and no other (IPC-83)."""
    if not relays:
        return iroh.RelayMode.disabled()
    return iroh.RelayMode.custom_from_urls(list(relays))


class IrohEndpoint:
    def __init__(self, endpoint: Any) -> None:
        self._ep = endpoint

    @classmethod
    async def bind(cls, secret_key: bytes, relays: Sequence[str] = ()) -> "IrohEndpoint":
        options = iroh.EndpointOptions(
            preset=iroh.preset_minimal(),
            relay_mode=relay_mode(relays),
            alpns=[ALPN_PAIR, ALPN_DEVICE],
            secret_key=secret_key,
        )
        return cls(await iroh.Endpoint.bind(options))

    def endpoint_id(self) -> str:
        return str(self._ep.id())

    def home_relay(self) -> str | None:
        """The relay this endpoint is reachable at now (remote access only), without the
        trailing slash iroh adds; None with relays disabled or before one answered."""
        url = self._ep.addr().relay_url()
        return str(url).rstrip("/") if url else None

    def port(self) -> int:
        for sock in self._ep.bound_sockets():
            text = str(sock)
            if text.startswith("0.0.0.0:") or text.count(":") == 1:
                return int(text.rsplit(":", 1)[1])
        return int(str(self._ep.bound_sockets()[0]).rsplit(":", 1)[1])

    async def incoming(self) -> AsyncIterator[tuple[bytes, IrohConn]]:
        while True:
            found = await self._ep.accept_next()
            if found is None:
                return
            try:
                accepting = await found.accept()
                alpn = bytes(await accepting.alpn())
                conn = await accepting.connect()
            except Exception:  # noqa: S112 - a failed handshake: nothing was read, next one
                continue
            yield alpn, IrohConn(conn)


def new_secret_key() -> bytes:
    return bytes(iroh.SecretKey.generate().to_bytes())
