"""Build targets (ADR 0023): what AIOS can be built for, read from build/targets.json.

A target is an operating system plus a processor architecture, e.g. ``win-x64``. Every build
tool takes ``--target <id>`` and defaults to the machine it runs on (``host_target()``).

    uv run python build/targets.py            # the id of this machine's target
    uv run python build/targets.py --list     # every target, one per line, with its status
    python3 build/targets.py --github win-x64 >> "$GITHUB_OUTPUT"   # CI: a target's settings

Other tools load this file by path (``build/`` is not a package):

    sys.path.insert(0, str(ROOT / "build"))
    import targets
"""

import argparse
import importlib.util
import json
import platform
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType

FILE = Path(__file__).with_name("targets.json")

# platform.machine() spellings -> the architecture names in targets.json.
_ARCH = {"amd64": "x64", "x86_64": "x64", "x64": "x64", "arm64": "arm64", "aarch64": "arm64"}


class UnknownTarget(LookupError):
    """No target with that id, or none for this machine."""


@dataclass(frozen=True)
class Engines:
    #: llama-server and whisper-server builds that ship for this target ("cpu" always).
    variants: tuple[str, ...]
    #: The variant that runs on the graphics card ("vulkan", "metal"), or None.
    gpu: str | None


@dataclass(frozen=True)
class Target:
    id: str
    #: Platform id shared with the Python, Electron and UI platform layers.
    platform: str
    #: Node's process.platform and Python's sys.platform on this OS.
    node: str
    py: str
    arch: str
    #: GitHub Actions runner label that builds this target.
    runner: str
    engines: Engines
    #: electron-builder targets, e.g. ("nsis",).
    package: tuple[str, ...]
    #: Signing method, None for unsigned builds.
    sign: str | None
    #: electron-updater feed file, None when the target has no auto-update.
    update_feed: str | None
    shipped: bool
    #: Before it ships, its package starts as a marked test build; otherwise it refuses to start.
    test_build: bool


def load(path: Path = FILE) -> dict[str, Target]:
    """Every target, by id. Keys starting with "$" or "_" are metadata and skipped."""
    raw: dict[str, dict[str, object]] = json.loads(path.read_text("utf-8"))
    found: dict[str, Target] = {}
    for target_id, fields in raw.items():
        if target_id.startswith(("$", "_")):
            continue
        values = dict(fields)
        engines = values.pop("engines")
        if not isinstance(engines, dict):
            raise ValueError(f"{target_id}: engines must be an object")
        package = values.pop("package")
        if not isinstance(package, list):
            raise ValueError(f"{target_id}: package must be a list")
        found[target_id] = Target(
            id=target_id,
            engines=Engines(variants=tuple(engines["variants"]), gpu=engines["gpu"]),
            package=tuple(package),
            **values,  # type: ignore[arg-type]  # a missing or unknown key raises TypeError
        )
    return found


def by_id(target_id: str) -> Target:
    known = load()
    if target_id not in known:
        raise UnknownTarget(f"unknown target {target_id!r}; known: {', '.join(sorted(known))}")
    return known[target_id]


def find_host(sys_platform: str | None = None, machine: str | None = None) -> Target | None:
    """The target this machine builds, or None if AIOS has no target for it."""
    py = sys_platform if sys_platform is not None else sys.platform
    arch = _ARCH.get((machine if machine is not None else platform.machine()).lower())
    return next((t for t in load().values() if t.py == py and t.arch == arch), None)


def host_target() -> Target:
    """The target this machine builds; ``UnknownTarget`` if there is none."""
    found = find_host()
    if found is None:
        raise UnknownTarget(
            f"no build target for this machine ({sys.platform}, {platform.machine()}); "
            "pass --target or add one to build/targets.json"
        )
    return found


@cache
def _settings(platform_name: str) -> ModuleType:
    path = FILE.parent / "platforms" / platform_name / "settings.py"
    spec = importlib.util.spec_from_file_location(f"aios_build_{platform_name}_settings", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise UnknownTarget(f"no build settings for {platform_name} ({path})")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def platform_settings(target: Target) -> ModuleType:
    """The target's OS build settings, build/platforms/<platform>/settings.py: everything the
    shared build tools need to know about that OS (ADR 0023), so they never check the OS."""
    return _settings(target.platform)


def github_outputs(target: Target) -> dict[str, str]:
    """What a CI job needs to know about a target, as GitHub Actions step outputs."""
    return {
        "id": target.id,
        "platform": target.platform,
        "runner": target.runner,
        "variants": json.dumps(list(target.engines.variants)),
        "gpu": target.engines.gpu or "cpu",
        "exe_suffix": platform_settings(target).EXE_SUFFIX,
        "sign": target.sign or "",
        "shipped": json.dumps(target.shipped),
        "test_build": json.dumps(target.test_build),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list every target")
    parser.add_argument("--github", metavar="ID", help="print a target as key=value step outputs")
    args = parser.parse_args()
    if args.list:
        for t in load().values():
            print(f"{t.id}\t{'shipped' if t.shipped else 'not shipped'}")
    elif args.github:
        for key, value in github_outputs(by_id(args.github)).items():
            print(f"{key}={value}")
    else:
        print(host_target().id)


if __name__ == "__main__":
    main()
