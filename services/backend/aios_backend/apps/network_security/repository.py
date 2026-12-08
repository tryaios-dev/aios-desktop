"""Where Network security keeps the last check, the findings and the explanations (R7).

One encrypted file next to chats.db, ``network-security.bin``, AES-256-GCM, with a key of its own
in the OS key store (``network-security-key``). It is not in chats.db, so a backup, which copies
chats.db, never holds a finding, and the Recovery Package does not hold its key: findings are
not worth restoring. Deleting the findings deletes the file and its key, so a copy of the file
left on the disk cannot be read either. A file whose key is gone is deleted.

Only ids and the skill's version go to the activity record, through ``db.outbox`` like every app.
"""

import hashlib
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError
from sqlalchemy.orm import Session

from aios_backend.apps.network_security.schemas import Kept
from aios_backend.config import Settings
from aios_common.keystore import delete_secret, get_secret, set_secret
from db import outbox
from db.models import Skill

SKILL_ID = "network-security"
FILE_NAME = "network-security.bin"
KEYSTORE_ENTRY = "network-security-key"
MAGIC = b"AIOSNS1\n"
NONCE_BYTES = 12

record_event = outbox.record


def skill(session: Session) -> Skill | None:
    return session.get(Skill, SKILL_ID)


class Store:
    """The encrypted file. Not thread-safe: the service holds its lock around every call."""

    def __init__(self, settings: Settings) -> None:
        self.path = settings.chats_db.parent / FILE_NAME
        # Development and tests: a fixed key from the fixed database key, no key store.
        self._fixed = (
            hashlib.sha256(bytes.fromhex(settings.db_key) + b"network-security").digest()
            if settings.db_key is not None
            else None
        )

    def _key(self, create: bool) -> bytes | None:
        if self._fixed is not None:
            return self._fixed
        value = get_secret(KEYSTORE_ENTRY)
        if value:
            try:
                key = bytes.fromhex(value)
            except ValueError:
                key = b""
            if len(key) == 32:
                return key
            # A damaged entry: the file cannot be read with it, so it is deleted (load), and a
            # new key is made for the next save.
        if not create:
            return None
        key = secrets.token_bytes(32)
        set_secret(KEYSTORE_ENTRY, key.hex())
        return key

    def load(self) -> Kept:
        """What is kept; empty if nothing is, or if it cannot be read (then it is deleted)."""
        if not self.path.is_file():
            return Kept()
        key = self._key(create=False)
        data = self.path.read_bytes()
        if key is None or not data.startswith(MAGIC):
            self.delete()
            return Kept()
        body = data[len(MAGIC) :]
        try:
            plain = AESGCM(key).decrypt(body[:NONCE_BYTES], body[NONCE_BYTES:], MAGIC)
            return Kept.model_validate_json(plain)
        except (InvalidTag, ValidationError, ValueError):
            self.delete()
            return Kept()

    def save(self, kept: Kept) -> None:
        key = self._key(create=True)
        assert key is not None
        nonce = secrets.token_bytes(NONCE_BYTES)
        sealed = AESGCM(key).encrypt(nonce, kept.model_dump_json().encode("utf-8"), MAGIC)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(MAGIC + nonce + sealed)
        os.replace(tmp, self.path)

    def delete(self) -> None:
        """The file and its key. The next check starts from nothing, with a new key."""
        for path in (self.path, self.path.with_suffix(".tmp")):
            _remove(path)
        if self._fixed is None:
            try:
                delete_secret(KEYSTORE_ENTRY)
            except Exception:  # noqa: S110 - no key stored: nothing to delete
                pass


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
