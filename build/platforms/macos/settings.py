"""macOS build settings (ADR 0024): what the shared build tools need to know about macOS.

Loaded by path through ``targets.platform_settings(target)`` (``build/`` is not a package).
macOS does not ship yet: its packaged test build is what the smoke test starts
(tools/smoke_backend.py --packaged).
"""

import os
import re
import secrets
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

#: Appended to program names: none.
EXE_SUFFIX = ""

#: The Desktop Connector for phone access (ADR 0023) is not packaged for macOS yet.
PHONE_CONNECTOR = False

#: The packaged app's resources folder, under apps/desktop/release.
PACKAGED_RESOURCES = "mac*/AIOS.app/Contents/Resources"

#: Oldest macOS the engines run on: AIOS's minimum, macOS 15 Sequoia (ADR 0024, D7). Without it
#: they would require the build machine's macOS. electron-builder.mjs asks the same of the app.
DEPLOYMENT_TARGET = "15.0"


def engine_cmake_flags(src: Path, variant: str) -> list[str]:
    """CMake flags for an engine (llama.cpp, whisper.cpp) on macOS, any variant."""
    flags = [
        # The program finds its libraries next to itself, wherever it is installed (CMake's
        # default build rpath is the absolute build folder, which does not exist after install).
        "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
        "-DCMAKE_INSTALL_RPATH=@loader_path",
        f"-DCMAKE_OSX_DEPLOYMENT_TARGET={DEPLOYMENT_TARGET}",
    ]
    if variant == "cpu":
        flags.append("-DGGML_METAL=OFF")  # upstream turns Metal on by default on macOS
    return flags


def engine_files(program: str, bin_dir: Path) -> list[Path]:
    """The files that ship from an engine's build folder."""
    return [bin_dir / program, *bin_dir.glob("*.dylib")]


# ---------------------------------------------------------------- packaged test build smoke test
def _security(*args: str) -> str:
    return subprocess.run(
        ["security", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _cdhash(program: Path) -> str:
    """How the Keychain names an ad-hoc signed program (it has no team to name it by)."""
    shown = subprocess.run(["codesign", "-dvvv", str(program)], capture_output=True, text=True)
    found = re.search(r"^CDHash=([0-9a-f]+)$", shown.stderr, re.M)
    if not found:
        raise SystemExit(f"{program.name} has no code signature")
    return found.group(1)


@contextmanager
def smoke_session(programs: list[Path]) -> Iterator[tuple[dict[str, str], Path]]:
    """The environment the packaged app gives the backend (apps/desktop/src/main/platform/macos.ts)
    and its data folder, with a throw-away keychain as the default one.

    Only on a CI machine: the evidence writer always uses the user's real home folder (that is how
    it finds the Keychain), so there is no private home to give it.

    The signing seed is made here, readable by ``programs``. The backend and the writer are two
    programs without a Developer ID, so the writer reading a key the backend made asks the person
    (ADR 0024, D2), and nobody answers on CI.
    """
    if os.environ.get("CI") != "true":
        raise SystemExit("this test uses the real home folder and Keychain: CI machines only")
    data = Path.home() / "Library" / "Application Support" / "AIOS"
    if data.exists():
        raise SystemExit(f"{data} exists: not a clean machine")
    keychain, password = "aios-smoke.keychain-db", secrets.token_hex(16)
    before = _security("default-keychain").strip().strip('"')
    listed = [k.strip().strip('"') for k in _security("list-keychains", "-d", "user").splitlines()]
    _security("create-keychain", "-p", password, keychain)
    try:
        _security("set-keychain-settings", keychain)  # never locks by itself
        _security("unlock-keychain", "-p", password, keychain)
        _security("list-keychains", "-d", "user", "-s", keychain, *listed)
        _security("default-keychain", "-s", keychain)
        entry = ("-s", "AIOS", "-a", "evidence-signing-seed")
        _security("add-generic-password", *entry, "-w", secrets.token_hex(32), "-A", keychain)
        allowed = ",".join(["apple-tool:", "apple:", *(f"cdhash:{_cdhash(p)}" for p in programs)])
        _security(
            "set-generic-password-partition-list", "-S", allowed, "-k", password, *entry, keychain
        )
        home = str(Path.home())
        yield {"HOME": home, "TMPDIR": os.environ.get("TMPDIR", "/tmp")}, data  # noqa: S108
    finally:
        _security("default-keychain", "-s", before)
        _security("list-keychains", "-d", "user", "-s", *listed)
        _security("delete-keychain", keychain)
