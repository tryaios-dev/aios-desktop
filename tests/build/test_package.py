"""build/package.py: the steps that package a target, checked without running them."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def package() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aios_package", ROOT / "build" / "package.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def commands(package: ModuleType, target: str, skip_engines: bool) -> list[list[str]]:
    found = package.steps(package.targets.by_id(target), skip_engines)
    return [[c if c != sys.executable else "python" for c in cmd] for cmd, _env in found]


def test_windows_builds_both_engines_in_every_variant_then_packages(package: ModuleType) -> None:
    assert commands(package, "win-x64", skip_engines=False) == [
        ["python", "build/engines/build.py", "llama", "cpu", "vulkan", "--target", "win-x64"],
        ["python", "build/engines/build.py", "whisper", "cpu", "vulkan", "--target", "win-x64"],
        ["pnpm", "build:backend"],
        ["pnpm", "build:connector"],
        ["pnpm", "build"],
        ["pnpm", "--filter", "@aios/desktop", "package"],
        ["python", "tools/release/sbom.py", "--target", "win-x64"],
    ]


def test_skip_engines_uses_the_engines_already_built(package: ModuleType) -> None:
    assert not any("build/engines/build.py" in cmd for cmd in commands(package, "win-x64", True))


def test_electron_builder_gets_the_target(package: ModuleType) -> None:
    target = package.targets.by_id("macos-arm64")
    envs = [env for cmd, env in package.steps(target, False) if "package" in cmd]
    assert envs == [{"AIOS_TARGET": "macos-arm64"}]


def test_refuses_another_machines_target(
    package: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "win-x64" if sys.platform != "win32" else "linux-x64"
    monkeypatch.setattr(sys, "argv", ["package.py", "--target", other])
    with pytest.raises(SystemExit, match="not here"):
        package.main()
