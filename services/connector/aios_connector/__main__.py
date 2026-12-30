"""connector.exe entry point (process-ipc v2, IPC-73 to IPC-82).

1. Read the frame from stdin (IPC-73): a bad frame exits with code 2 before the link is opened,
   and no READY line is printed.
2. Read the link key from the key store, or make it there (IPC-74).
3. Open the link (iroh, minimal preset; no relay unless remote access is on, and then only the
   relays in the frame, IPC-83) and print one READY line with the endpoint id (IPC-75). Nothing
   else goes to stdout.
4. Report the on-link addresses to the backend, follow ``/connector/v1/watch``, serve phones.
5. Exit when the parent (the backend) is gone (IPC-51); the backend's job also ends it.

Exit codes: 2 bad frame, 4 the link library is missing, 5 the key store is not available.
"""

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

import psutil

from aios_common.handshake import HandshakeError, read_connector_handshake, token
from aios_common.keystore import KeystoreUnavailable
from aios_common.logging import file_handler, get_logger, log_event
from aios_connector import local
from aios_connector.backend import Backend, BackendError
from aios_connector.core import Connector

EXIT_BAD_HANDSHAKE = 2
EXIT_NO_LINK = 4
EXIT_KEYSTORE = 5
ADDRESS_CHECK_S = 5.0
PARENT_CHECK_S = 1.0

log = get_logger("connector")


def configure_logging(log_dir: str | None) -> None:
    """Content-free, rotating (SR-07, IPC-79); nothing when no folder is given."""
    handler: logging.Handler = (
        file_handler(Path(log_dir) / "connector.log", "connector")
        if log_dir
        else logging.NullHandler()
    )
    logger = logging.getLogger("aios")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)


def address_report(addresses: list[str], home: str | None) -> dict[str, object]:
    """``/connector/v1/addresses``: the on-link addresses, and with remote access on the relay
    this computer is reachable at now, so the phone dials that one first (IPC-83)."""
    out: dict[str, object] = {"addresses": addresses}
    if home:
        out["home_relay"] = home
    return out


async def addresses_forever(
    backend: Backend, port: int, home: Callable[[], str | None] = lambda: None
) -> None:
    sent: dict[str, object] | None = None
    while True:
        found = address_report(local.advertised(port, local.own_networks()), home())
        if found != sent:
            try:
                await asyncio.to_thread(backend.json, "POST", "/connector/v1/addresses", found)
                sent = found
            except BackendError:
                pass
        await asyncio.sleep(ADDRESS_CHECK_S)


async def parent_gone(parent: psutil.Process | None) -> None:
    while parent is not None and parent.is_running():
        await asyncio.sleep(PARENT_CHECK_S)
    os._exit(0)


async def serve(backend: Backend, relays: tuple[str, ...] = ()) -> None:
    try:
        from aios_connector import iroh_link
    except ImportError:
        sys.stderr.write("connector: the link library is missing\n")
        sys.exit(EXIT_NO_LINK)
    from aios_connector.keys import link_key

    try:
        key = link_key(iroh_link.new_secret_key)
    except KeystoreUnavailable:
        sys.stderr.write("connector: the key store is not available\n")
        sys.exit(EXIT_KEYSTORE)
    endpoint = await iroh_link.IrohEndpoint.bind(key, relays)
    del key
    networks = local.own_networks
    connector = Connector(backend, lambda a: local.is_local(a, networks()), remote=bool(relays))
    sys.stdout.write('READY {"endpoint_id": "' + endpoint.endpoint_id() + '"}\n')
    sys.stdout.flush()
    log_event(log, "connector_ready", component="remote" if relays else "local")
    tasks = [
        asyncio.create_task(connector.watch_forever()),
        asyncio.create_task(
            addresses_forever(
                backend, endpoint.port(), endpoint.home_relay if relays else lambda: None
            )
        ),
        asyncio.create_task(parent_gone(psutil.Process(os.getppid()))),
    ]
    async for alpn, conn in endpoint.incoming():
        asyncio.create_task(connector.handle(alpn, conn))
    for task in tasks:
        task.cancel()


def main() -> None:
    parser = argparse.ArgumentParser(prog="connector")
    parser.add_argument("--profile", default="desktop")
    parser.add_argument("--log-dir", default=None)
    args = parser.parse_args()
    try:
        frame = read_connector_handshake()
    except HandshakeError as exc:
        sys.stderr.write(f"connector: handshake rejected: {exc}\n")
        sys.exit(EXIT_BAD_HANDSHAKE)
    configure_logging(args.log_dir)
    backend = Backend(frame.backend_port, token().decode())
    # Remote access needs a relay: "remote" without one stays local-only (IPC-83, IPC-81).
    asyncio.run(serve(backend, frame.relays if frame.remote else ()))


if __name__ == "__main__":
    main()
