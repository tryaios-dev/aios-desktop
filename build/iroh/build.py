"""Build the pinned iroh link library with the AIOS patch (ADR 0023).

    uv run python build/iroh/build.py windows-x64      # wheel for the connector (maturin)
    uv run python build/iroh/build.py android-arm64    # libiroh_ffi.so for the phone app

Clones iroh-ffi at the pinned tag into build/out/iroh/src, checks the commit and the patch
digest against manifest.json, applies the patch, builds, and runs check.py on the result: a
library that still holds port-mapping or hosted-service code fails the build (VAL-13).
Needs git, a Rust toolchain, maturin (wheels) or cargo-ndk and the Android NDK (Android).
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build" / "out" / "iroh"
SRC = OUT / "src"


def run(*args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True, env=env)


def anonymous_env() -> dict[str, str]:
    """The build environment with the builder's own folders renamed inside the library.

    Rust writes source paths into a release build (panic and log locations). Without this the
    library would carry the builder's home folder and user name, for example
    ``C:\\Users\\<name>\\.cargo\\registry\\...``. check.py refuses any that are left."""
    home = Path.home()
    cargo = Path(os.environ.get("CARGO_HOME", home / ".cargo"))
    rustup = Path(os.environ.get("RUSTUP_HOME", home / ".rustup"))
    pairs = [(cargo, "/cargo"), (rustup, "/rustup"), (SRC, "/iroh-ffi"), (home, "/home")]
    flags = [f"--remap-path-prefix={source}={target}" for source, target in pairs]
    env = dict(os.environ)
    env["RUSTFLAGS"] = " ".join(filter(None, [env.get("RUSTFLAGS", ""), *flags]))
    return env


def source(manifest: dict[str, object]) -> None:
    patch = HERE / str(manifest["patch"])
    digest = hashlib.sha256(patch.read_bytes()).hexdigest()
    if digest != manifest["patch_sha256"]:
        raise SystemExit("patch digest differs from manifest.json")
    if not SRC.exists():
        OUT.mkdir(parents=True, exist_ok=True)
        run(
            "git",
            "clone",
            "--depth",
            "1",
            "--branch",
            str(manifest["tag"]),
            str(manifest["repository"]),
            str(SRC),
        )
        run("git", "apply", str(patch), cwd=SRC)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=SRC, check=True, capture_output=True, text=True
    ).stdout.strip()
    if head != manifest["commit"]:
        raise SystemExit("cloned commit differs from manifest.json")


def build(target: str) -> list[Path]:
    if target in ("windows-x64", "linux-x64"):
        run(
            "maturin",
            "build",
            "--release",
            "--out",
            str(OUT / target),
            cwd=SRC,
            env=anonymous_env(),
        )
        return sorted((OUT / target).glob("*.whl"))
    if target == "android-arm64":
        run(
            "cargo",
            "ndk",
            "-t",
            "arm64-v8a",
            "-o",
            str(OUT / target),
            "build",
            "--release",
            "--lib",
            cwd=SRC,
            env=anonymous_env(),
        )
        return sorted((OUT / target).rglob("libiroh_ffi.so"))
    raise SystemExit(f"unknown target {target}")


def libraries(built: list[Path]) -> list[Path]:
    """The native files inside the built artefacts (a wheel is a zip)."""
    import zipfile

    found: list[Path] = []
    for path in built:
        if path.suffix == ".whl":
            folder = path.with_suffix("")
            with zipfile.ZipFile(path) as wheel:
                wheel.extractall(folder)
            found += [p for p in folder.rglob("*") if p.suffix in (".dll", ".so", ".dylib")]
        else:
            found.append(path)
    return found


def main(targets: list[str]) -> int:
    manifest = json.loads((HERE / "manifest.json").read_text("utf-8"))
    source(manifest)
    digests: dict[str, str] = {}
    for target in targets or ["windows-x64"]:
        built = build(target)
        native = libraries(built)
        if not native:
            raise SystemExit(f"{target}: nothing was built")
        run(sys.executable, str(HERE / "check.py"), *map(str, native))
        for path in built:
            digests[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (OUT / "manifest-built.json").write_text(
        json.dumps(
            {
                "commit": manifest["commit"],
                "patch_sha256": manifest["patch_sha256"],
                "files": digests,
            },
            indent=2,
        )
        + "\n",
        "utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
