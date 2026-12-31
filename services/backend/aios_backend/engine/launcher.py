"""Start and stop llama-server as the Process and IPC Contract v1 requires (IPC-30 to IPC-33).

The key is derive(T, engine), written as one line to the engine's stdin (``--api-key-stdin``,
D-03). The environment is built from scratch so no LLAMA_* variable or config.ini can change
the engine's options. Engine output is discarded: it is never logged (SR-07).

The process manager (``manager.py``) decides when to call ``start()`` and with which build.
"""

import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from aios_backend.engine.job import ChildJob
from aios_common import platforms
from aios_common.handshake import derive
from aios_common.logging import get_logger, log_event

ENGINE_PURPOSE = "aios/ipc/v1/engine"
EXE = "llama-server" + platforms.current().exe_suffix
# IPC-31: the only flags besides model, port and sizing.
FIXED_FLAGS = (
    "--host",
    "127.0.0.1",
    "--api-key-stdin",
    "--offline",
    "--no-webui",
    "--no-slots",
    "--no-ui-mcp-proxy",
)
# Local Model Catalogue v3 sizes every model for a fixed 16k-token context. The cache type is per
# build (measured at b12111): on the processor a q8_0 cache is unpacked for every token read,
# so reading a long conversation is about 2.7 times slower than with f16 (Light on 4 cores: 8.7
# against 24.7 tokens a second with 12k tokens in the conversation). On a graphics card the
# type makes no difference to speed and q8_0 takes about half the memory. ``fit.py`` counts
# the bigger f16 cache for a model that runs on the processor. Metal has not been measured: its
# q8_0 is taken over from Vulkan until it is (before macOS ships, ADR 0024, D8).
CONTEXT_TOKENS = 16384
CACHE_TYPE = {"cpu": "f16", "vulkan": "q8_0", "metal": "q8_0"}
# Set here rather than left to llama.cpp's defaults (measured at b12111: 4 slots and an 8 GiB
# saved-prompt cache). AIOS writes one answer at a time, so one slot holds the conversation. A
# title or summary in between saves the conversation to the prompt cache in memory, and the next
# message takes it back from there instead of reading it again. 1 GiB holds a full 16k
# conversation of every model that runs fast enough on the processor (Light: 672 MiB at f16)
# and of the largest catalogue model on a card (544 MiB at q8_0); 8 GiB could take the memory
# of an 8 GB computer.
PROMPT_CACHE_MIB = 1024
# Tokens the GPU build reads in one step (``-b``/``-ub``). Bigger steps read a model that is
# partly in system memory much faster (Sage on an 8 GB card: 235 tokens a second at 512, 823 at
# 4096) but take more card memory, which can push a model off the card. ``fit.step_size`` picks
# 512, 2048 or 4096 per model and computer, and always 512 on Metal, where bigger steps have not
# been measured. The CPU build gains nothing from them and keeps the default.
DEFAULT_STEP = 512


def size_flags(build: str, step: int = DEFAULT_STEP) -> tuple[str, ...]:
    """IPC-31 sizing flags for ``build`` (cpu | vulkan | metal) and the GPU build's step size."""
    cache = CACHE_TYPE.get(build, "q8_0")
    steps = ("-b", str(step), "-ub", str(step)) if build != "cpu" else ()
    return (
        "-ctk", cache, "-ctv", cache, "-fa", "on",
        "-np", "1", "--cache-ram", str(PROMPT_CACHE_MIB),
        *steps,
    )  # fmt: skip


START_TIMEOUT_S = 180.0  # loading a 2.5 GB model from a slow disk
PROBE_TIMEOUT_S = 30.0

log = get_logger("engine")


class EngineError(Exception):
    """Start-up failed. ``str(exc)`` is a short code, never engine output."""


def find_model(models_dir: Path) -> Path | None:
    """The first .gguf in the models folder (D-04: copied there by hand)."""
    models = sorted(models_dir.glob("*.gguf")) if models_dir.is_dir() else []
    return models[0] if models else None


def minimal_env(engine_dir: Path, temp_dir: Path) -> dict[str, str]:
    """IPC-32: built from scratch. No APPDATA, PROGRAMDATA or LLAMA_* variables."""
    return platforms.current().child_env(engine_dir, temp_dir)


@dataclass(frozen=True)
class Device:
    """A device the GPU build can offload to, as ``--list-devices`` reports it."""

    name: str  # e.g. "Vulkan0"
    total_mib: int
    free_mib: int
    # Built-in graphics that share system memory (Vulkan "uma: 1", every Metal device);
    # None if not reported.
    integrated: bool | None = None


def probe_devices(engine_dir: Path, temp_dir: Path) -> list[Device]:
    """Devices this build can offload to (``--list-devices``), with their free memory and
    whether each is built-in graphics.

    The CPU build lists none. Any failure counts as no GPU, so the CPU build is used. The
    output holds only device names and memory sizes and is not logged.
    """
    exe = engine_dir / EXE
    if not exe.is_file():
        return []
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        proc = platforms.current().start_child(
            # --verbose: the engine prints whether each device is built-in graphics ("uma")
            # only at debug level (b12111); without it every device looks unknown. It must come
            # first: the engine lists the devices and exits as soon as it reads --list-devices.
            [str(exe), "--verbose", "--list-devices"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=minimal_env(engine_dir, temp_dir),
            cwd=temp_dir,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return []
    try:
        stdout, stderr = proc.communicate(timeout=PROBE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return []
    if proc.returncode != 0:
        return []
    return parse_devices(
        stdout.decode("utf-8", "replace"),
        stderr.decode("utf-8", "replace"),
        platforms.current().gpu_shares_memory,
    )


def list_gpus(engine_dir: Path, temp_dir: Path) -> list[str]:
    """Names of the devices this build can offload to, e.g. ``["Vulkan0"]``."""
    return [d.name for d in probe_devices(engine_dir, temp_dir)]


_DEVICE = re.compile(r"^\s*(\w+):\s.*\((\d+) MiB, (\d+) MiB free\)\s*$")
_VULKAN_INFO = re.compile(r"ggml_vulkan: (\d+) = .*\|\s*uma: ([01])\b")


def parse_devices(
    listing: str, log_text: str = "", shares_memory: bool | None = None
) -> list[Device]:
    """``  Vulkan0: NVIDIA GeForce ... (8192 MiB, 7000 MiB free)`` lines, plus whether each is
    built-in graphics from the Vulkan start-up lines (``ggml_vulkan: 0 = ... | uma: 1 | ...``).
    ``shares_memory``: what the platform says of every device (``Platform.gpu_shares_memory``);
    when it is None, the start-up lines decide per device."""
    uma = {
        f"Vulkan{m.group(1)}": m.group(2) == "1"
        for m in map(_VULKAN_INFO.search, (listing + "\n" + log_text).splitlines())
        if m
    }
    devices = []
    for line in listing.splitlines():
        m = _DEVICE.match(line)
        if m:
            name = m.group(1)
            integrated = shares_memory if shares_memory is not None else uma.get(name)
            devices.append(Device(name, int(m.group(2)), int(m.group(3)), integrated))
    return devices


def parse_device_list(text: str) -> list[str]:
    """``  Vulkan0: NVIDIA GeForce ... (8192 MiB, 7000 MiB free)`` -> ``Vulkan0``."""
    return [d.name for d in parse_devices(text)]


def _free_port() -> int:
    # llama-server cannot report an OS-assigned port, so the port is picked here. Another
    # process could take it before llama-server binds; then start() fails and is retried.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class Engine:
    process: "subprocess.Popen[bytes]"
    port: int
    key: str
    model: Path
    build: str = "cpu"

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        return self.process.poll() is None

    def stop(self) -> None:
        if self.alive():
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()


def _health(port: int) -> int | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:  # noqa: S310
            return int(resp.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except OSError:
        return None


def start(
    engine_dir: Path,
    model: Path,
    temp_dir: Path,
    job: ChildJob,
    build: str = "cpu",
    step: int = DEFAULT_STEP,
) -> Engine:
    """Start the engine and wait until it answers. ``-ngl`` is left at llama.cpp's default
    (``auto`` with ``--fit on``): on a GPU build it offloads as many layers as fit in VRAM.
    ``step``: tokens read in one step on the GPU build (``fit.step_size``)."""
    exe = engine_dir / EXE
    if not exe.is_file():
        raise EngineError("engine_missing")
    temp_dir.mkdir(parents=True, exist_ok=True)
    key = derive(ENGINE_PURPOSE)
    for attempt in range(3):
        port = _free_port()
        began = time.monotonic()
        proc = platforms.current().start_child(
            [
                str(exe),
                "-m",
                str(model),
                "--port",
                str(port),
                "-c",
                str(CONTEXT_TOKENS),
                *size_flags(build, step),
                *FIXED_FLAGS,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=minimal_env(engine_dir, temp_dir),
            cwd=temp_dir,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        job.assign(proc)
        assert proc.stdin is not None
        proc.stdin.write(key.encode("ascii") + b"\n")
        proc.stdin.close()

        engine = Engine(proc, port, key, model, build)
        while time.monotonic() - began < START_TIMEOUT_S:
            if not engine.alive():
                break  # e.g. port taken in between: try another one
            if _health(port) == 200:
                log_event(
                    log,
                    "engine_started",
                    port=port,
                    component=build,
                    count=step if build != "cpu" else None,  # the step size, for support
                    duration_ms=round((time.monotonic() - began) * 1000),
                )
                return engine
            time.sleep(0.25)
        else:
            engine.stop()
            raise EngineError("engine_start_timeout")
        log_event(log, "engine_exited_on_start", error_code=str(proc.returncode), status=attempt)
    raise EngineError("engine_exit_on_start")
