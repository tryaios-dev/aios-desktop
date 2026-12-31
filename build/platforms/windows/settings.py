"""Windows build settings (ADR 0024): what the shared build tools need to know about Windows.

Loaded by path through ``targets.platform_settings(target)`` (``build/`` is not a package), by
build/engines/build.py, tools/smoke_backend.py and the CI outputs of build/targets.py.
"""

import os
import subprocess
from pathlib import Path

#: Appended to program names (``llama-server.exe``).
EXE_SUFFIX = ".exe"

#: The Desktop Connector for phone access (ADR 0023) is packaged: ``pnpm build:connector``
#: (build/iroh, build/backend/connector.spec). Windows only in this version.
PHONE_CONNECTOR = True

# Clang as upstream's Windows release (MSVC builds of the CPU kernels are slower). Backend DLLs
# plus every x64 CPU variant, picked at runtime: one build for any CPU.
ENGINE_FLAGS = (
    "-DGGML_BACKEND_DL=ON",
    "-DGGML_CPU_ALL_VARIANTS=ON",
    # Clang 22 (Visual Studio 2026) makes incompatible-pointer-types an error; the pinned ggml
    # source passes block pointers where a char pointer is declared (quants.c), which older Clang
    # only warns about. Same code is generated either way.
    "-DCMAKE_C_FLAGS=-Wno-error=incompatible-pointer-types",
    # Some runner images have a Visual Studio C++ library newer than the LLVM on PATH accepts
    # (STL1000: "expected Clang 22 or newer"). Microsoft's documented switch skips that version
    # check only; the same Clang built and passed before the image update.
    "-DCMAKE_CXX_FLAGS=-D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH",
)


def engine_cmake_flags(src: Path, variant: str) -> list[str]:
    """CMake flags for an engine (llama.cpp, whisper.cpp) on Windows, any variant."""
    return [f"-DCMAKE_TOOLCHAIN_FILE={src / 'cmake' / 'x64-windows-llvm.cmake'}", *ENGINE_FLAGS]


def engine_files(program: str, bin_dir: Path) -> list[Path]:
    """The files that ship from an engine's build folder."""
    files = [bin_dir / f"{program}{EXE_SUFFIX}", *bin_dir.glob("*.dll")]
    # App-local Visual C++ runtime, so a clean Windows install needs no redistributable (the
    # ready-made upstream whisper build failed there with 0xC0000135, ADR 0016 spike).
    redist = Path(os.environ.get("VCToolsRedistDir", "")) / "x64"
    crt = sorted(redist.glob("Microsoft.VC*.CRT"))
    if not crt:
        raise SystemExit("Visual C++ runtime not found: run from a VS x64 developer shell")
    return files + sorted(crt[0].glob("*.dll"))


# ---------------------------------------------------------------- backend smoke test (shipped)
def backend_env(data_dir: str) -> dict[str, str]:
    """The environment the packaged Electron app gives the backend
    (apps/desktop/src/main/platform/windows.ts)."""
    return {"SystemRoot": os.environ["SystemRoot"], "LOCALAPPDATA": data_dir}


def _powershell(command: str) -> str:
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True
    ).stdout.strip()


def listening_addresses(port: int) -> str:
    """The local addresses of the listener on ``port``, one per line."""
    # The listener is the unconnected socket on the port; some Windows builds report its state as
    # blank instead of Listen, so filter by remote port instead.
    return _powershell(
        f"(Get-NetTCPConnection -LocalPort {port} | Where-Object {{ $_.RemotePort -eq 0 }})"
        ".LocalAddress | Sort-Object -Unique"
    )


def writer_listening_addresses() -> str:
    """The local addresses of every socket the evidence writer listens on, one per line."""
    # Every unconnected socket the writer owns must be on 127.0.0.1, whatever state Windows
    # reports (its listener can show a blank state). Ports of an established loopback pair are
    # asyncio's internal socket pair, not listeners; Windows also lists their bound half as
    # 0.0.0.0.
    return _powershell(
        "Get-Process -Name evidence-writer | ForEach-Object { "
        "$c = Get-NetTCPConnection -OwningProcess $_.Id -ErrorAction SilentlyContinue; "
        "$pair = $c | Where-Object { $_.State -eq 'Established' } | ForEach-Object LocalPort; "
        "$c | Where-Object { $_.RemotePort -eq 0 -and $pair -notcontains $_.LocalPort } "
        "| ForEach-Object LocalAddress } | Sort-Object -Unique"
    )


def command_line(pid: int) -> str:
    """The command line of process ``pid``."""
    return _powershell(f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine")
