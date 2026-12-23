"""build/engines/build.py: the CMake flags, variants and pins, checked without building.

The Windows flag lists are spelled out in full: they are what the shipped llama-server and
whisper-server were built with before the two engine scripts were merged (ADR 0023), and a
change to them changes the shipped binaries.
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENGINES_DIR = ROOT / "build" / "engines"
SRC = Path("SRC")


@pytest.fixture(scope="module")
def engines() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aios_engine_build", ENGINES_DIR / "build.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while being defined
    spec.loader.exec_module(module)
    return module


WINDOWS_TAIL = [
    f"-DCMAKE_TOOLCHAIN_FILE={SRC / 'cmake' / 'x64-windows-llvm.cmake'}",
    "-DGGML_BACKEND_DL=ON",
    "-DGGML_CPU_ALL_VARIANTS=ON",
    "-DCMAKE_C_FLAGS=-Wno-error=incompatible-pointer-types",
    "-DCMAKE_CXX_FLAGS=-D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH",
]
# Linux and macOS: libraries are found next to the program (rpath), not in the build folder.
# Linux (the .deb, B12): run-time CPU selection as on Windows, unversioned libraries found next
# to the program.
LINUX_TAIL = [
    "-DGGML_BACKEND_DL=ON",
    "-DGGML_CPU_ALL_VARIANTS=ON",
    "-DCMAKE_PLATFORM_NO_VERSIONED_SONAME=ON",
    "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
    "-DCMAKE_INSTALL_RPATH=$ORIGIN",
]
MACOS_TAIL = [
    "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
    "-DCMAKE_INSTALL_RPATH=@loader_path",
    "-DCMAKE_OSX_DEPLOYMENT_TARGET=15.0",
]
LLAMA = [
    "-DCMAKE_BUILD_TYPE=Release",
    "-DGGML_NATIVE=OFF",
    "-DGGML_OPENMP=OFF",
    "-DLLAMA_BUILD_UI=OFF",
    "-DLLAMA_USE_PREBUILT_UI=OFF",
    "-DLLAMA_OPENSSL=OFF",
    "-DLLAMA_BUILD_TESTS=OFF",
    "-DLLAMA_BUILD_EXAMPLES=OFF",
]
WHISPER = [
    "-DCMAKE_BUILD_TYPE=Release",
    "-DGGML_NATIVE=OFF",
    "-DGGML_OPENMP=OFF",
    "-DWHISPER_BUILD_TESTS=OFF",
    "-DWHISPER_BUILD_EXAMPLES=ON",
    "-DWHISPER_BUILD_SERVER=ON",
    "-DWHISPER_SDL2=OFF",
    "-DWHISPER_CURL=OFF",
    "-DWHISPER_COMMON_FFMPEG=OFF",
]


@pytest.mark.parametrize(
    ("engine", "target", "variant", "expected"),
    [
        ("llama", "win-x64", "cpu", LLAMA + WINDOWS_TAIL),
        ("llama", "win-x64", "vulkan", [*LLAMA, *WINDOWS_TAIL, "-DGGML_VULKAN=ON"]),
        ("whisper", "win-x64", "cpu", WHISPER + WINDOWS_TAIL),
        ("whisper", "win-x64", "vulkan", [*WHISPER, *WINDOWS_TAIL, "-DGGML_VULKAN=ON"]),
        ("llama", "linux-x64", "cpu", LLAMA + LINUX_TAIL),
        ("whisper", "linux-x64", "cpu", WHISPER + LINUX_TAIL),
        ("llama", "macos-arm64", "cpu", [*LLAMA, *MACOS_TAIL, "-DGGML_METAL=OFF"]),
        (
            "llama",
            "macos-arm64",
            "metal",
            [*LLAMA, *MACOS_TAIL, "-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON"],
        ),
        (
            "whisper",
            "macos-arm64",
            "metal",
            [*WHISPER, *MACOS_TAIL, "-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON"],
        ),
    ],
)
def test_cmake_flags_are_unchanged(
    engines: ModuleType, engine: str, target: str, variant: str, expected: list[str]
) -> None:
    flags = engines.cmake_flags(
        engines.ENGINES[engine], engines.targets.by_id(target), SRC, variant
    )
    assert flags == expected


def test_the_linux_vulkan_build_finds_the_pinned_sdks_loader(
    engines: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pinned Linux SDK keeps its loader where CMake's FindVulkan does not look, so the build
    names it (B12); without an SDK the flag is left out and CMake looks for itself."""
    target = engines.targets.by_id("linux-x64")
    monkeypatch.delenv("VULKAN_SDK", raising=False)
    without = engines.cmake_flags(engines.ENGINES["llama"], target, SRC, "vulkan")
    assert without == [*LLAMA, *LINUX_TAIL, "-DGGML_VULKAN=ON"]
    loader = tmp_path / "lib" / "VulkanLoader" / "lib" / "libvulkan.so"
    loader.parent.mkdir(parents=True)
    loader.write_bytes(b"")
    monkeypatch.setenv("VULKAN_SDK", str(tmp_path))
    flags = engines.cmake_flags(engines.ENGINES["llama"], target, SRC, "vulkan")
    assert flags == [*LLAMA, *LINUX_TAIL, f"-DVulkan_LIBRARY={loader}", "-DGGML_VULKAN=ON"]


def test_a_variant_without_build_support_is_refused(engines: ModuleType) -> None:
    with pytest.raises(SystemExit, match="cuda"):
        engines.cmake_flags(
            engines.ENGINES["llama"], engines.targets.by_id("linux-x64"), SRC, "cuda"
        )


def test_macos_ships_its_dylibs(engines: ModuleType, tmp_path: Path) -> None:
    for name in ("llama-server", "libllama.dylib", "libggml.0.dylib", "llama.h"):
        (tmp_path / name).write_bytes(b"")
    files = engines.shipped_files(
        engines.ENGINES["llama"], engines.targets.by_id("macos-arm64"), tmp_path
    )
    assert sorted(f.name for f in files) == ["libggml.0.dylib", "libllama.dylib", "llama-server"]


@pytest.mark.parametrize("name", ["llama", "whisper"])
def test_each_engine_has_its_pins_patches_and_licence(engines: ModuleType, name: str) -> None:
    engine = engines.ENGINES[name]
    manifest = json.loads((ENGINES_DIR / name / "manifest.json").read_text("utf-8"))
    assert manifest[engine.release_key] and len(manifest["commit"]) == 40
    for patch in manifest["patches"]:
        data = (ENGINES_DIR / name / "patches" / patch["name"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == patch["sha256"], patch["name"]
    assert (ROOT / "licenses" / "third-party" / engine.licence).is_file()


def test_build_refuses_another_machines_target(
    engines: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "win-x64" if sys.platform != "win32" else "linux-x64"
    monkeypatch.setattr(sys, "argv", ["build.py", "llama", "--target", other])
    with pytest.raises(SystemExit, match="not here"):
        engines.main()
