"""B-05: CycloneDX 1.5 SBOM for the desktop build -> build/out/sbom/aios-sbom.cdx.json

    uv run python tools/release/sbom.py [--target win32|linux]

Covers what ships in the installer (Windows) or the .deb (Linux, P10):
* Python runtime packages in the backend (from uv.lock, no dev tools; only those whose platform
  marker matches the target)
* Node production packages of the Electron app and UI (from pnpm-lock.yaml)
* bundled binaries: Electron, SQLCipher (build/sqlcipher/pin.json), and llama.cpp and
  whisper.cpp built from the sources pinned in build/engines/llama/ and build/engines/whisper/manifest.json

    uv run python tools/release/sbom.py [--target win-x64]   # default: this machine's target
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

from packaging.markers import Marker

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "out" / "sbom"
sys.path.insert(0, str(ROOT / "build"))
import targets  # noqa: E402  # build/targets.py, loaded by path (ADR 0023)


def python_components(target: targets.Target) -> list[dict[str, object]]:
    text = subprocess.check_output(
        [
            "uv",
            "export",
            "--frozen",
            "--no-dev",
            "--all-packages",
            "--no-emit-workspace",
            "--no-hashes",
            "--no-header",
        ],
        cwd=ROOT,
        text=True,
    )
    comps = []
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", line.strip())
        if m and ships_on_target(line, target):
            name, ver = m.group(1).lower(), m.group(2)
            comps.append(
                {"type": "library", "name": name, "version": ver, "purl": f"pkg:pypi/{name}@{ver}"}
            )
    return comps


#: platform.system() and platform.machine() as Python reports them, by build target OS and arch.
SYSTEMS = {"win32": "Windows", "darwin": "Darwin", "linux": "Linux"}
MACHINES = {("win32", "x64"): "AMD64", ("linux", "x64"): "x86_64", ("darwin", "arm64"): "arm64"}


def ships_on_target(requirement: str, target: targets.Target) -> bool:
    """False when the line's environment marker (``; sys_platform == 'win32'``) excludes the
    target the release is built for."""
    _, _, marker = requirement.partition(";")
    if not marker.strip():
        return True
    env = {
        "sys_platform": target.py,
        "platform_system": SYSTEMS[target.py],
        "os_name": "nt" if target.py == "win32" else "posix",
        "platform_machine": MACHINES[(target.py, target.arch)],
        "python_version": "3.12",
        "python_full_version": "3.12.0",
        "implementation_name": "cpython",
        "platform_python_implementation": "CPython",
    }
    return Marker(marker.strip()).evaluate(env)


def node_components() -> list[dict[str, object]]:
    raw = subprocess.check_output(  # noqa: S602 - fixed command; pnpm is a .cmd on Windows
        "pnpm list --prod --depth Infinity --json --filter @aios/desktop --filter @aios/ui",
        cwd=ROOT,
        text=True,
        shell=True,
    )
    seen: dict[str, dict[str, object]] = {}

    def walk(deps: dict[str, dict[str, object]]) -> None:
        for name, info in (deps or {}).items():
            ver = str(info.get("version", ""))
            if ver.startswith("link:") or name.startswith("@aios/"):
                walk(info.get("dependencies", {}))  # type: ignore[arg-type]
                continue
            purl_name = name.replace("@", "%40", 1) if name.startswith("@") else name
            seen.setdefault(
                f"{name}@{ver}",
                {
                    "type": "library",
                    "name": name,
                    "version": ver,
                    "purl": f"pkg:npm/{purl_name}@{ver}",
                },
            )
            walk(info.get("dependencies", {}))  # type: ignore[arg-type]

    for project in json.loads(raw):
        walk(project.get("dependencies", {}))
    return sorted(seen.values(), key=lambda c: str(c["purl"]))


def sqlcipher_component(target: targets.Target) -> dict[str, object]:
    pins = json.loads((ROOT / "build/sqlcipher/pin.json").read_text("utf-8"))
    if target.id not in pins:
        raise SystemExit(f"no SQLCipher pin for {target.id} in build/sqlcipher/pin.json")
    pin = pins[target.id]
    comp: dict[str, object] = {
        "type": "library",
        "name": "sqlcipher",
        "description": f"SQLCipher Community Edition, bundled in {pin['package']} {pin['version']}",
        "licenses": [{"license": {"id": "BSD-3-Clause"}}],
    }
    if pin["cipher_version"] is not None:  # recorded for a shipped build only
        cipher = str(pin["cipher_version"]).split()[0]  # "4.19.0 community" -> "4.19.0"
        comp["version"] = cipher
        comp["purl"] = f"pkg:github/sqlcipher/sqlcipher@v{cipher}"
    return comp


def binary_components(target: targets.Target) -> list[dict[str, object]]:
    electron = json.loads(
        (ROOT / "apps/desktop/node_modules/electron/package.json").read_text("utf-8")
    )["version"]
    comps: list[dict[str, object]] = [
        {
            "type": "application",
            "name": "electron",
            "version": electron,
            "purl": f"pkg:github/electron/electron@v{electron}",
        },
    ]
    comps.append(sqlcipher_component(target))
    llama = json.loads((ROOT / "build/engines/llama/manifest.json").read_text("utf-8"))
    rel = str(llama.get("llama_cpp_release", ""))
    if re.fullmatch(r"b\d+", rel):
        comps.append(
            {
                "type": "application",
                "name": "llama.cpp",
                "version": rel,
                "description": "llama-server built from source with the patches in build/engines/llama/patches/",
                "purl": f"pkg:github/ggml-org/llama.cpp@{rel}",
            }
        )
    whisper = json.loads((ROOT / "build/engines/whisper/manifest.json").read_text("utf-8"))
    wrel = str(whisper.get("whisper_cpp_release", ""))
    if re.fullmatch(r"v\d+\.\d+\.\d+", wrel):
        comps.append(
            {
                "type": "application",
                "name": "whisper.cpp",
                "version": wrel,
                "description": "whisper-server built from source with the patches in build/engines/whisper/patches/",
                "licenses": [{"license": {"id": "MIT"}}],
                "purl": f"pkg:github/ggml-org/whisper.cpp@{wrel}",
            }
        )
    return comps


def main() -> None:
    parser = argparse.ArgumentParser(description="CycloneDX SBOM for one build target")
    parser.add_argument(
        "--target", help="target id from build/targets.json (default: this machine)"
    )
    args = parser.parse_args()
    target = targets.by_id(args.target) if args.target else targets.host_target()
    if not target.shipped:
        print(f"note: {target.id} is not a shipped target")
    version = json.loads((ROOT / "apps/desktop/package.json").read_text("utf-8"))["version"]
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "component": {"type": "application", "name": "AIOS", "version": version},
            "properties": [{"name": "aios:target", "value": target.id}],
        },
        "components": binary_components(target) + python_components(target) + node_components(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "aios-sbom.cdx.json"
    out.write_text(json.dumps(bom, indent=2) + "\n", "utf-8")
    print(f"wrote {out.relative_to(ROOT)} for {target.id} ({len(bom['components'])} components)")


if __name__ == "__main__":
    main()
