"""Per-OS build settings (ADR 0024): the shared build tools never check the OS.

Each OS keeps what the build tools need to know about it in build/platforms/<os>/settings.py
(CLAUDE.md: platform-specific code only in the platform layers and build/platforms/<os>/).
"""

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHARED_TOOLS = [
    ROOT / "build" / "targets.py",
    ROOT / "build" / "package.py",
    ROOT / "build" / "engines" / "build.py",
    ROOT / "tools" / "smoke_backend.py",
]
OS_CHECK = re.compile(
    r"""platform\s*==|["'](windows|macos|linux|win32|darwin)["']|powershell|\.exe["']"""
    r"|@loader_path|\$ORIGIN|VCToolsRedistDir|OSX_DEPLOYMENT"
)


@pytest.fixture(scope="module")
def targets() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aios_build_targets", ROOT / "build/targets.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_every_target_platform_has_build_settings(targets: ModuleType) -> None:
    for target in targets.load().values():
        settings = targets.platform_settings(target)
        assert isinstance(settings.EXE_SUFFIX, str), target.id
        assert isinstance(settings.PHONE_CONNECTOR, bool), target.id
        assert callable(settings.engine_cmake_flags) and callable(settings.engine_files), target.id
        if target.shipped:  # the shipped-backend smoke test needs these (tools/smoke_backend.py)
            for name in ("backend_env", "listening_addresses", "writer_listening_addresses"):
                assert callable(getattr(settings, name)), f"{target.id}: {name}"
            assert callable(settings.command_line), target.id


def test_the_shared_build_tools_do_not_check_the_os() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{n}"
        for path in SHARED_TOOLS
        for n, line in enumerate(path.read_text("utf-8").splitlines(), 1)
        if OS_CHECK.search(line)
    ]
    assert offenders == [], "move it into build/platforms/<os>/settings.py: " + ", ".join(offenders)


def test_the_guard_catches_an_os_check() -> None:
    assert OS_CHECK.search('if target.platform == "windows":')
    assert OS_CHECK.search('suffix = ".exe" if windows else ""')
    assert not OS_CHECK.search("settings = targets.platform_settings(target)")
