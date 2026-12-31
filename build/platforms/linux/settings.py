"""Linux build settings (ADR 0024, ADR 0019 Linux port): what the shared build tools need to know
about Linux.

Loaded by path through ``targets.platform_settings(target)`` (``build/`` is not a package).
The engines ship in the .deb (B12), built on the pinned ubuntu-24.04 runner: a C/C++ compiler,
cmake, ninja-build and git; the vulkan variant also needs the pinned Vulkan SDK (VULKAN_SDK set).
Linux does not ship yet (B14): there is no shipped-backend smoke test for it (tools/smoke_backend.py).
"""

import os
from pathlib import Path

#: Appended to program names: none.
EXE_SUFFIX = ""

#: The Desktop Connector for phone access (ADR 0023) is not packaged for Linux yet.
PHONE_CONNECTOR = False


def engine_cmake_flags(src: Path, variant: str) -> list[str]:
    """CMake flags for an engine (llama.cpp, whisper.cpp) on Linux. The same run-time CPU
    selection as Windows. Libraries carry no version suffix (no symlinks to package) and are
    found next to the program ($ORIGIN, wherever it is installed; CMake's default build rpath is
    the absolute build folder, which does not exist after install); the backend also sets
    LD_LIBRARY_PATH to the engine's folder."""
    flags = [
        "-DGGML_BACKEND_DL=ON",
        "-DGGML_CPU_ALL_VARIANTS=ON",
        "-DCMAKE_PLATFORM_NO_VERSIONED_SONAME=ON",
        "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
        "-DCMAKE_INSTALL_RPATH=$ORIGIN",
    ]
    if variant == "vulkan":
        flags += _vulkan_loader()
    return flags


def engine_files(program: str, bin_dir: Path) -> list[Path]:
    """The files that ship from an engine's build folder: unversioned libraries only."""
    return [bin_dir / program, *bin_dir.glob("*.so")]


def _vulkan_loader() -> list[str]:
    """The pinned Linux SDK keeps its loader in lib/VulkanLoader/lib/, where CMake's FindVulkan
    does not look. The program links against the soname libvulkan.so.1, which Ubuntu's libvulkan1
    package provides at run time (a dependency of the .deb)."""
    sdk = os.environ.get("VULKAN_SDK")
    if not sdk:
        return []
    for lib in (
        Path(sdk) / "lib" / "libvulkan.so",
        Path(sdk) / "lib/VulkanLoader/lib/libvulkan.so",
    ):
        if lib.exists():
            return [f"-DVulkan_LIBRARY={lib}"]
    return []
