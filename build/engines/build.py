"""Build a patched engine from the source pinned in build/engines/<engine>/manifest.json.

    uv run python build/engines/build.py llama [cpu] [vulkan] [--target win-x64]
    uv run python build/engines/build.py whisper [cpu] [vulkan]

    -> build/out/<engine>/<variant>/ and build/out/<engine>/manifest-<variant>.json

Engines: llama-server (chat, D-03) and whisper-server (speech to text, ADR 0016). Variants default
to the target's (build/targets.json); the target defaults to this machine, and only this machine's
target can be built (no cross-builds).

Windows (shipped): run from a Visual Studio x64 developer shell (CI: ilammy/msvc-dev-cmd) with
clang, ninja and git on PATH; the vulkan variant also needs the Vulkan SDK (VULKAN_SDK set).
macOS: the Xcode command line tools, cmake, ninja and git; the metal variant needs nothing more.
Linux: a C/C++ compiler, cmake, ninja and git. On both, the program finds its libraries next to
itself (rpath), so the folder can be moved.

Fails if the tag does not point at the pinned commit or a patch differs from its pinned
SHA-256. The manifest it writes lists the digest of every shipped file.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "build"))
import targets  # noqa: E402  # build/targets.py, loaded by path (ADR 0023)

# Flags for every engine. OpenMP off: ggml's own thread pool, no extra runtime library to ship.
COMMON_FLAGS = ("-DCMAKE_BUILD_TYPE=Release", "-DGGML_NATIVE=OFF", "-DGGML_OPENMP=OFF")

GPU_FLAGS = {
    "vulkan": ("-DGGML_VULKAN=ON",),
    # The Metal shaders are compiled into the library, so no .metal file has to ship next to it.
    "metal": ("-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON"),
}


@dataclass(frozen=True)
class Engine:
    name: str
    #: The program that ships, and the CMake target that builds it.
    program: str
    #: The manifest key holding the upstream release tag.
    release_key: str
    licence: str
    flags: tuple[str, ...]


ENGINES = {
    "llama": Engine(
        name="llama",
        program="llama-server",
        release_key="llama_cpp_release",
        licence="llama.cpp-LICENSE.txt",
        # Upstream turns on the embedded web UI and HTTPS model downloads; the engine needs neither.
        flags=(
            "-DLLAMA_BUILD_UI=OFF",
            "-DLLAMA_USE_PREBUILT_UI=OFF",
            "-DLLAMA_OPENSSL=OFF",
            "-DLLAMA_BUILD_TESTS=OFF",
            "-DLLAMA_BUILD_EXAMPLES=OFF",
        ),
    ),
    "whisper": Engine(
        name="whisper",
        program="whisper-server",
        release_key="whisper_cpp_release",
        licence="whisper.cpp-LICENSE.txt",
        # Only the server: no tests, no other examples, no SDL2 (microphone), no curl (model
        # downloads), no ffmpeg.
        flags=(
            "-DWHISPER_BUILD_TESTS=OFF",
            "-DWHISPER_BUILD_EXAMPLES=ON",
            "-DWHISPER_BUILD_SERVER=ON",
            "-DWHISPER_SDL2=OFF",
            "-DWHISPER_CURL=OFF",
            "-DWHISPER_COMMON_FFMPEG=OFF",
        ),
    ),
}


def run(*cmd: str | Path, capture: bool = False) -> str:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    out = subprocess.run(
        [str(c) for c in cmd], check=True, stdout=subprocess.PIPE if capture else None, text=True
    ).stdout
    return (out or "").strip()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def out_dir(engine: Engine) -> Path:
    return ROOT / "build" / "out" / engine.name


def work_dir(engine: Engine) -> Path:
    return ROOT / "build" / "out" / f"{engine.name}-work"


def checkout(engine: Engine, manifest: dict[str, object]) -> Path:
    patches = manifest["patches"]
    assert isinstance(patches, list)
    patch_dir = HERE / engine.name / "patches"
    for patch in patches:
        got = sha256(patch_dir / patch["name"])
        if got != patch["sha256"]:
            raise SystemExit(f"{patch['name']}: SHA-256 {got} differs from manifest.json")

    src = work_dir(engine) / "src"
    remove_tree(src)
    tag, commit = str(manifest[engine.release_key]), str(manifest["commit"])
    # No CRLF conversion (Windows default): the patches must apply to the exact upstream bytes.
    run(
        "git",
        "-c",
        "core.autocrlf=false",
        "-c",
        "advice.detachedHead=false",
        "clone",
        "--quiet",
        "--depth",
        "1",
        "--branch",
        tag,
        str(manifest["repo"]),
        src,
    )
    actual = run("git", "-C", src, "rev-parse", "HEAD", capture=True)
    if actual != commit:
        raise SystemExit(f"tag {tag} points at {actual}, manifest.json pins {commit}")
    for patch in patches:
        run("git", "-C", src, "apply", patch_dir / patch["name"])
    return src


def remove_tree(path: Path) -> None:
    """Delete an earlier checkout. Git marks its object files read-only, which Windows refuses to
    delete; clear the flag and retry instead of silently leaving the folder behind."""

    def writable_then_retry(func: object, target: str, _exc: BaseException) -> None:
        os.chmod(target, 0o700)
        func(target)  # type: ignore[operator]

    if path.exists():
        shutil.rmtree(path, onexc=writable_then_retry)


def cmake_flags(engine: Engine, target: targets.Target, src: Path, variant: str) -> list[str]:
    """Flags for every engine, the engine's own, the OS's (build/platforms/<os>/settings.py),
    then the variant's."""
    flags = [*COMMON_FLAGS, *engine.flags]
    flags += targets.platform_settings(target).engine_cmake_flags(src, variant)
    if variant != "cpu":
        if variant not in GPU_FLAGS:
            raise SystemExit(f"the {variant} variant cannot be built yet")
        flags += GPU_FLAGS[variant]
    return flags


def build(engine: Engine, target: targets.Target, src: Path, variant: str) -> Path:
    out = work_dir(engine) / variant
    shutil.rmtree(out, ignore_errors=True)
    run("cmake", "-S", src, "-B", out, "-G", "Ninja", *cmake_flags(engine, target, src, variant))
    # ggml depends on every backend library, so this also builds the CPU variants and the GPU one.
    run("cmake", "--build", out, "--target", engine.program)
    return out / "bin"


def shipped_files(engine: Engine, target: targets.Target, bin_dir: Path) -> list[Path]:
    """The program and the libraries it needs, as the OS's settings name them."""
    return targets.platform_settings(target).engine_files(engine.program, bin_dir)


def collect(
    engine: Engine,
    target: targets.Target,
    bin_dir: Path,
    variant: str,
    manifest: dict[str, object],
) -> None:
    out = out_dir(engine)
    dest = out / variant
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for f in shipped_files(engine, target, bin_dir):
        shutil.copy2(f, dest / f.name, follow_symlinks=False)
    licence = ROOT / "licenses" / "third-party" / engine.licence
    shutil.copy2(licence, dest / licence.name)

    entry = {
        "variant": variant,
        engine.release_key: manifest[engine.release_key],
        "commit": manifest["commit"],
        "patches": manifest["patches"],
        "files": [
            {"name": f.name, "sha256": sha256(f)}
            for f in sorted(dest.iterdir())
            if f.is_file() and not f.is_symlink()
        ],
    }
    if variant == "vulkan":
        entry["vulkan_sdk"] = manifest["vulkan_sdk"]
    (out / f"manifest-{variant}.json").write_text(json.dumps(entry, indent=2) + "\n", "utf-8")
    print(f"{variant}: {len(entry['files'])} files in {dest.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a patched engine from its pinned source.")
    parser.add_argument("engine", choices=sorted(ENGINES))
    parser.add_argument("variants", nargs="*", help="default: every variant of the target")
    parser.add_argument(
        "--target", help="target id from build/targets.json (default: this machine)"
    )
    args = parser.parse_args()

    engine = ENGINES[args.engine]
    target = targets.by_id(args.target) if args.target else targets.host_target()
    if target.py != sys.platform:
        raise SystemExit(f"{target.id} is built on {target.py}, not here ({sys.platform})")
    variants = args.variants or list(target.engines.variants)
    unknown = [v for v in variants if v not in target.engines.variants]
    if unknown:
        raise SystemExit(
            f"{target.id} has no {', '.join(unknown)} variant; "
            f"it has {', '.join(target.engines.variants)}"
        )

    manifest = json.loads((HERE / engine.name / "manifest.json").read_text("utf-8"))
    src = checkout(engine, manifest)
    for variant in variants:
        collect(engine, target, build(engine, target, src, variant), variant, manifest)
    out = out_dir(engine)
    out.mkdir(parents=True, exist_ok=True)
    (out / "release.txt").write_text(f"{manifest[engine.release_key]} {manifest['commit']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
