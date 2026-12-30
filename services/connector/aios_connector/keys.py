"""The host's link key (process-ipc v2, IPC-74): an Ed25519 secret key in the system key store,
made there on the first start. It never travels in a frame, an argument, the environment, a
file or a log, and it is not in the Recovery Package (MOB-PAIR-03, MOB-PAIR-06)."""

from collections.abc import Callable

from aios_common.keystore import get_secret, set_secret

ENTRY = "link-key"


def link_key(generate: Callable[[], bytes]) -> bytes:
    found = get_secret(ENTRY)
    if found:
        try:
            key = bytes.fromhex(found)
        except ValueError:
            key = b""
        if len(key) == 32:
            return key
    key = generate()
    set_secret(ENTRY, key.hex())
    return key
