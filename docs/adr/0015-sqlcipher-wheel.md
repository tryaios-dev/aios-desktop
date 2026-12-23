# ADR 0015 — SQLCipher through the `sqlcipher3` wheel (E-01)

**Status:** accepted, amended 2026-12-08 (one wheel for every build target, below) · **Date:** 2026-11-12

**Context.** `chats.db` must be encrypted at rest with a raw 32-byte key from the keystore
(MVP 9.1, FR-30). The backend uses SQLAlchemy + Alembic and is frozen by PyInstaller, so the
SQLCipher build must be a Python wheel that ships its own native library. Building SQLCipher
from source in CI was the alternative. Migrations also need a safe copy of the database before
they run (E-06), and that copy must stay encrypted.

**Decision.**
- **Windows and Linux:** `sqlcipher3==0.6.4`, which bundles SQLCipher 4.19.0 community (on Linux
  its manylinux_2_28 x86_64 wheel, B11 of the Linux requirements, 2026-12-08; it replaced
  `sqlcipher3-binary==0.6.0`, which was for CI only). It is pinned in
  `services/backend/pyproject.toml` and `build/sqlcipher/pin.json`, and both are changed together.
  `test_database.py` fails if the installed build differs from the pin, and `tools/release/sbom.py`
  lists it.
- Only `db/sqlcipher` imports the driver (import-linter). The key is applied as a raw hex key
  (`PRAGMA key = "x'…'"`) on every connection, before any other statement.
- **Backups use SQLite's online backup API** between two keyed connections
  (`db.sqlcipher.backup_encrypted`). The copy is encrypted with the same key, and
  `PRAGMA integrity_check` verifies it before a migration is allowed to run. Copying the file
  bytes was rejected: it can capture a half-written WAL state.
- **Full-text search** uses FTS5 with the trigram tokenizer as a contentless table. SQLCipher
  4.19.0 builds FTS5, and `aios-backend rebuild-search` rebuilds the index from the messages.

**Verified (2026-11-12, Windows 11, the pinned wheel).** The backend test suite checks:
- opening with a raw key, and a wrong key being refused;
- the online backup to a keyed copy, and the integrity check of that copy;
- the refusal of a newer schema (`NewerSchema`, exit code 4);
- FTS5 trigram search and its rebuild;
- every Alembic migration.

Separately, the frozen `backend.exe` creates and opens the encrypted store in
`tools/smoke_backend_exe.py`.

**Consequences.**
- No native toolchain is needed to build the backend. A security fix in SQLCipher waits for a
  wheel release; if one is late, building from source is the fallback and needs a new ADR.
- Linux and Windows now run the same SQLCipher release, so Linux CI tests the binary the `.deb`
  ships, and `test_database.py` checks the cipher version against the pin on both.

**Amendment (2026-12-08, ADR 0023).** The same `sqlcipher3==0.6.4` wheel is used on every build
target (`win-x64`, `macos-arm64`, `linux-x64`); `sqlcipher3-binary` is gone. The release publishes
wheels for all three, each with SQLCipher 4.19.0 community statically linked: on Linux
`PRAGMA cipher_version` returns `4.19.0 community`, and the macOS arm64 binary carries the same
version strings. Linux CI therefore tests the shipped SQLCipher, not a different build, and
`build/sqlcipher/pin.json` records the cipher version for every target. A test checks the pins
against `services/backend/pyproject.toml`.
