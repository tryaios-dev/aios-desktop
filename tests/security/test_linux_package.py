"""The Linux .deb keeps the Linux rules (AIOS for Linux Requirements v1.0, P1 to P3, P7, P9, R9).

Read from the files that build the package (build/platforms/linux/, merged into
apps/desktop/electron-builder.config.mjs; ADR 0023), so a change that breaks a rule fails here
before a package is built. The test machines prove the installed result (T1, T2, T13).
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LINUX = ROOT / "build" / "platforms" / "linux"
BUILDER = LINUX / "electron-builder.mjs"
WINDOWS_BUILDER = ROOT / "build" / "platforms" / "windows" / "electron-builder.mjs"


def _section(name: str) -> str:
    """The text of one part of the Linux packaging configuration (``linux: {`` or ``deb: {``)."""
    text = BUILDER.read_text("utf-8")
    match = re.search(rf"^    {name}: \{{\n(.*?)^    \}},$", text, re.M | re.S)
    assert match, f"{name}: section missing"
    return match.group(1)


def _sources() -> list[Path]:
    return [p for p in LINUX.iterdir() if p.is_file() and p.suffix != ".pyc"]


def test_r9_the_sandbox_is_never_switched_off() -> None:
    sources = [
        *_sources(),
        ROOT / "apps" / "desktop" / "electron-builder.config.mjs",
        *(ROOT / "apps" / "desktop" / "src").rglob("*.ts"),
        *(ROOT / "apps" / "desktop" / "src").rglob("*.cts"),
    ]
    for path in sources:
        text = path.read_text("utf-8")
        assert "no-sandbox" not in text, path
        assert "disable-setuid-sandbox" not in text, path
        assert "apparmor_restrict_unprivileged_userns" not in text, path  # no system-wide change
    assert "executableArgs" not in BUILDER.read_text("utf-8")


def test_p1_one_package_named_aios_with_its_own_scripts() -> None:
    deb = _section("deb")
    assert 'packageName: "aios"' in deb
    assert 'afterInstall: "../../build/platforms/linux/after-install.sh"' in deb
    assert 'afterRemove: "../../build/platforms/linux/after-remove.sh"' in deb
    linux = _section("linux")
    assert 'executableName: "aios"' in linux
    assert 'icon: "../../build/icons/icon.png"' in linux
    # The package formats come from the build target: one .deb.
    targets = json.loads((ROOT / "build" / "targets.json").read_text("utf-8"))
    assert targets["linux-x64"]["package"] == ["deb"]
    assert "target: target.package.map" in linux


def test_p2_the_package_declares_what_it_needs() -> None:
    deb = _section("deb")
    for needed in ("libvulkan1", "util-linux", "libnss3", "libgbm1", "xdg-utils"):
        assert re.search(rf'^\s+"{re.escape(needed)}",', deb, re.M), needed
    # The 24.04 and 26.04 names, with the old name as the alternative.
    # libssl: HTTPS and hashing use the system's OpenSSL, which Ubuntu patches (ADR 0019).
    for renamed in (
        "libgtk-3-0t64 | libgtk-3-0",
        "libasound2t64 | libasound2",
        "libssl3t64 | libssl3",
    ):
        assert f'"{renamed}"' in deb, renamed


def test_p3_the_apparmor_profile_only_allows_user_namespaces_for_aios() -> None:
    profile = (LINUX / "apparmor-profile").read_text("utf-8")
    assert "profile aios /opt/AIOS/aios flags=(unconfined)" in profile
    rules = [
        line.strip()
        for line in profile.splitlines()
        if line.strip() and not line.strip().startswith(("#", "abi ", "include", "profile", "}"))
    ]
    assert rules == ["userns,"]
    assert 'to: "apparmor/aios"' in BUILDER.read_text("utf-8")


def test_p7_removal_never_touches_the_data_folder_or_keys() -> None:
    def commands(name: str) -> str:
        lines = (LINUX / name).read_text("utf-8").splitlines()
        return "\n".join(line for line in lines if not line.lstrip().startswith("#"))

    remove, install = commands("after-remove.sh"), commands("after-install.sh")
    for script in (remove, install):
        for forbidden in (".local", "/home", "$HOME", "~", "secret-tool", "keyring", "rm -r"):
            assert forbidden not in script, forbidden
    # An update calls the old package's postrm with "upgrade": nothing is removed then.
    assert re.search(r"^\s+remove \| purge\)", remove, re.M)


def _is_executable(path: Path) -> bool:
    """The executable bit as the package gets it. A Windows checkout has no such bit on disk, so
    there the mode git records (100755) is the one that counts."""
    if sys.platform != "win32":
        return bool(path.stat().st_mode & 0o111)
    out = subprocess.run(  # noqa: S603 - test helper, fixed arguments
        ["git", "ls-files", "-s", "--", str(path)],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    ).stdout
    return out.startswith("100755")


def test_p9_the_verifier_runs_on_the_apps_own_runtime() -> None:
    script = (LINUX / "aios-verify").read_text("utf-8")
    assert script.startswith("#!/bin/sh")
    assert "ELECTRON_RUN_AS_NODE=1" in script
    assert '"$HERE/../../aios" "$HERE/dist/cli.js"' in script
    assert _is_executable(LINUX / "aios-verify")
    assert 'to: "verifier/aios-verify"' in BUILDER.read_text("utf-8")
    assert 'to: "verifier/aios-verify.cmd"' in WINDOWS_BUILDER.read_text("utf-8")
