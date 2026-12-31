"""Build targets (ADR 0024): build/targets.json is valid and agrees with the platform layers.

A target marked shipped must be one the Python platform layer ships for, and the other way
round; the Electron side is checked by apps/desktop/tests/unit/targets.test.ts. Every shipped
target needs a shipping SQLCipher pin with its cipher version recorded.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import jsonschema
import pytest

from aios_common import platforms

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
OS_NAMES = {
    "windows": ("win32", "win32"),
    "macos": ("darwin", "darwin"),
    "linux": ("linux", "linux"),
}


@pytest.fixture(scope="module")
def targets() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aios_build_targets", BUILD / "targets.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while being defined
    spec.loader.exec_module(module)
    return module


def test_targets_json_matches_its_schema() -> None:
    schema = json.loads((BUILD / "targets.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads((BUILD / "targets.json").read_text("utf-8")), schema)


def test_loader_reads_every_target(targets: ModuleType) -> None:
    loaded = targets.load()
    assert {"win-x64", "macos-arm64", "linux-x64"} <= set(loaded)
    win = loaded["win-x64"]
    assert (win.platform, win.arch, win.engines.variants, win.engines.gpu) == (
        "windows",
        "x64",
        ("cpu", "vulkan"),
        "vulkan",
    )


def test_each_target_is_consistent(targets: ModuleType) -> None:
    for t in targets.load().values():
        assert (t.node, t.py) == OS_NAMES[t.platform], t.id
        assert t.id.endswith(f"-{t.arch}"), t.id
        assert "cpu" in t.engines.variants, t.id
        assert t.engines.gpu is None or t.engines.gpu in t.engines.variants, t.id


def test_shipped_matches_the_python_platform_layer(targets: ModuleType) -> None:
    for t in targets.load().values():
        # The implementation the backend picks on that OS; GenericPlatform when there is none.
        chosen = platforms._BY_SYS_PLATFORM.get(t.py, platforms.GenericPlatform)
        assert chosen.shipped == t.shipped, t.id
        if t.shipped:
            assert chosen.id == t.platform, t.id
        if chosen is not platforms.GenericPlatform:  # the OS has its own layer
            assert chosen.id == t.platform, t.id
            assert chosen.gpu_build == t.engines.gpu, t.id  # the folder the backend looks in


def test_a_shipped_target_is_not_a_test_build(targets: ModuleType) -> None:
    """Linux refuses to start until its security review (B14); macOS starts as a test build."""
    assert not [t.id for t in targets.load().values() if t.shipped and t.test_build]
    assert {t.id: t.test_build for t in targets.load().values() if not t.shipped} == {
        "macos-arm64": True,
        "linux-x64": False,
    }
    for t in targets.load().values():  # the backend asks its platform too, not only the package
        chosen = platforms._BY_SYS_PLATFORM.get(t.py, platforms.GenericPlatform)
        assert chosen.allows_test_builds == t.test_build, t.id


def test_every_shipped_target_has_a_shipping_sqlcipher_pin(targets: ModuleType) -> None:
    pins = json.loads((BUILD / "sqlcipher" / "pin.json").read_text("utf-8"))
    loaded = targets.load()
    assert {k for k in pins if not k.startswith("_")} <= set(loaded), "pin for an unknown target"
    for t in loaded.values():
        if t.shipped:
            assert pins[t.id]["ships"] is True, t.id
            assert pins[t.id]["cipher_version"], t.id


@pytest.mark.parametrize(
    ("sys_platform", "machine", "expected"),
    [
        ("win32", "AMD64", "win-x64"),
        ("darwin", "arm64", "macos-arm64"),
        ("linux", "x86_64", "linux-x64"),
        ("linux", "aarch64", None),
        ("darwin", "x86_64", None),
    ],
)
def test_host_target(
    targets: ModuleType, sys_platform: str, machine: str, expected: str | None
) -> None:
    found = targets.find_host(sys_platform, machine)
    assert (found.id if found else None) == expected


def test_unknown_target_names_the_known_ones(targets: ModuleType) -> None:
    with pytest.raises(targets.UnknownTarget, match="win-x64"):
        targets.by_id("beos-x86")


def test_sqlcipher_pins_match_the_backend_dependency(targets: ModuleType) -> None:
    """build/sqlcipher/pin.json and services/backend/pyproject.toml change together (CLAUDE.md)."""
    import tomllib

    project = tomllib.loads((ROOT / "services/backend/pyproject.toml").read_text("utf-8"))
    deps = [d for d in project["project"]["dependencies"] if d.startswith("sqlcipher3")]
    assert deps == ["sqlcipher3==0.6.4"] or all(";" in d for d in deps), deps
    pins = json.loads((BUILD / "sqlcipher" / "pin.json").read_text("utf-8"))
    for target_id in targets.load():
        pin = pins[target_id]
        assert f"{pin['package']}=={pin['version']}" in [d.split(";")[0].strip() for d in deps]
