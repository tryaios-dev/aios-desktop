"""The ONLY module that imports keyring (FR-30). The OS key store of the current platform.

On a shipped platform the keyring backend must be the one the platform names (Windows: Credential
Manager; Linux: the login keyring through Secret Service), so a misconfigured machine can never
fall back to a plaintext or third-party store.
"""

from functools import cache

import keyring

from aios_common import platforms

# Looked up, never written: asking for it makes a locked keyring ask the person to unlock it.
_PROBE = "availability-check"


class KeystoreUnavailable(RuntimeError):
    """The OS key store this platform requires is not the one keyring would use, or it is
    locked or cannot be reached."""


def ensure_available() -> None:
    """Raise ``KeystoreUnavailable`` unless the platform's key store answers (R3: no keyring, no
    start). Reads one entry that does not exist, so nothing is written. A locked login keyring
    shows its own unlock prompt here; if it stays locked, this raises."""
    _checked()
    if platforms.current().keyring_backend is None:
        return  # development fallback
    try:
        keyring.get_password(platforms.current().key_service, _PROBE)
    except Exception as exc:  # KeyringLocked, a lost D-Bus connection, a backend error
        raise KeystoreUnavailable(type(exc).__name__) from None


@cache
def _checked() -> None:
    expected = platforms.current().keyring_backend
    if expected is None:
        return  # development fallback: whatever keyring offers
    backend = keyring.get_keyring()
    actual = f"{type(backend).__module__}.{type(backend).__name__}"
    if actual != expected:
        raise KeystoreUnavailable(f"expected key store {expected}, found {actual}")


def get_secret(name: str) -> str | None:
    _checked()
    return keyring.get_password(platforms.current().key_service, name)


def set_secret(name: str, value: str) -> None:
    _checked()
    keyring.set_password(platforms.current().key_service, name, value)


def delete_secret(name: str) -> None:
    _checked()
    keyring.delete_password(platforms.current().key_service, name)
