# PyInstaller spec for evidence-writer.exe (one-folder), the only program that opens evidence.db.
# It shares no code with backend.exe beyond aios_common (handshake, auth, canonical JSON, logging).
from PyInstaller.utils.hooks import collect_submodules

# The writer reads its signing seed from the key store itself: on Linux through keyring's Secret
# Service backend (secretstorage, jeepney). Not installed on Windows.
hidden = (collect_submodules("aios_evidence_writer") + collect_submodules("uvicorn")
          + collect_submodules("aios_common") + collect_submodules("keyring.backends")
          + collect_submodules("secretstorage")
          + collect_submodules("jeepney", filter=lambda name: ".trio" not in name))

# Never imported by the writer, but picked up while PyInstaller scans (numpy and mypy through
# hooks, Pillow through pygments, setuptools through cffi's build helpers): 92 MB without this,
# 45 MB with it (ready for testing C4). None of the modules dropped with them is loaded by the
# writer, aios_common or the key store backends; the packaged smoke test checks the rest.
a = Analysis(["../../services/evidence-writer/aios_evidence_writer/__main__.py"],
             pathex=["../../services/evidence-writer", "../../packages/py/aios-common/src"],
             hiddenimports=hidden,
             excludes=["numpy", "PIL", "mypy", "setuptools"])
# Linux: HTTPS and hashing use the system's OpenSSL (libssl3t64, a dependency of the .deb), which
# Ubuntu patches through apt; AIOS has no update check there (P6), so a bundled copy would never
# get its fixes (ADR 0019). These are the Linux file names only: Windows has no system OpenSSL
# and keeps its own DLLs. SQLCipher and cryptography carry their own crypto inside their wheels.
SYSTEM_OPENSSL = {"libssl.so.3", "libcrypto.so.3"}
a.binaries = [b for b in a.binaries if b[0].rsplit("/", 1)[-1] not in SYSTEM_OPENSSL]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="evidence-writer", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="evidence-writer")
