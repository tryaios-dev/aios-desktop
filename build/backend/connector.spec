# PyInstaller spec for connector.exe (one-folder), the Desktop Connector (process-ipc v2, ADR 0023):
# the one AIOS program a paired phone can reach. It shares no code with backend.exe beyond
# aios_common (handshake, logging, keystore, platforms).
#
# The link library is the iroh wheel built by build/iroh/build.py windows-x64 from the pinned,
# patched source. It is not installed from PyPI: the published wheel holds port-mapping code
# (VAL-13). This spec takes the wheel's files from build/out/iroh, checks the wheel's SHA-256
# against manifest-built.json, runs build/iroh/check.py on its native library again, and refuses
# to build without them.
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 (PyInstaller gives SPECPATH)
IROH = ROOT / "build" / "out" / "iroh"
TARGET = {"win32": "windows-x64", "linux": "linux-x64"}[sys.platform]
EXPECTED = json.loads((ROOT / "build" / "iroh" / "manifest.json").read_text("utf-8"))
WHEEL = IROH / TARGET / EXPECTED["targets"][TARGET]["output"]

if not WHEEL.is_file():
    raise SystemExit(f"{WHEEL} is missing: run build/iroh/build.py {TARGET} first")
built = json.loads((IROH / "manifest-built.json").read_text("utf-8"))
if built.get("commit") != EXPECTED["commit"] or built.get("patch_sha256") != EXPECTED["patch_sha256"]:
    raise SystemExit("build/out/iroh was built from another pin: build it again")
if hashlib.sha256(WHEEL.read_bytes()).hexdigest() != built["files"].get(WHEEL.name):
    raise SystemExit(f"{WHEEL.name} does not match manifest-built.json")
UNPACKED = WHEEL.with_suffix("")  # build.py unpacks the wheel next to it
native = [p for p in UNPACKED.rglob("*") if p.suffix in (".dll", ".so", ".pyd")]
if not native:
    raise SystemExit(f"{UNPACKED}: no native library")
subprocess.run([sys.executable, str(ROOT / "build" / "iroh" / "check.py"), *map(str, native)], check=True)

# The bindings load their library with ctypes, so it is listed as a binary next to the package.
binaries = [(str(p), str(p.parent.relative_to(UNPACKED)).replace("\\", "/")) for p in native]
# The connector reads its link key from the key store itself (IPC-74): on Linux through keyring's
# Secret Service backend (secretstorage, jeepney). Not installed on Windows.
hidden = (collect_submodules("aios_connector") + collect_submodules("aios_common")
          + collect_submodules("keyring.backends") + collect_submodules("secretstorage")
          + collect_submodules("jeepney", filter=lambda name: ".trio" not in name) + ["iroh"])

a = Analysis(["../../services/connector/aios_connector/__main__.py"],
             pathex=[str(UNPACKED), "../../services/connector", "../../packages/py/aios-common/src"],
             hiddenimports=hidden, binaries=binaries)
SYSTEM_OPENSSL = {"libssl.so.3", "libcrypto.so.3"}  # Linux: the system's OpenSSL (ADR 0019)
a.binaries = [b for b in a.binaries if b[0].rsplit("/", 1)[-1] not in SYSTEM_OPENSSL]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="connector", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="connector")
