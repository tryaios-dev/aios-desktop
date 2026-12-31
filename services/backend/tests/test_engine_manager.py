"""Process manager (D-05): on-demand start, GPU/CPU choice and fallback, crash watch, idle
unload, shutdown. Contract rules IPC-30, IPC-33, IPC-50 to IPC-52; acceptance AC-09.

The engine here is a stand-in process (Python sleeping) so these run everywhere in seconds.
The real llama-server is covered by test_engine_answers.py and test_engine_lifetime.py.
"""

import asyncio
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from aios_backend.components import Components, ComponentState
from aios_backend.engine import Engine, EngineBusy, EngineError, EngineManager, NoModel, launcher
from aios_backend.engine.job import ChildJob
from aios_backend.engine.launcher import EXE, Device, parse_device_list, parse_devices
from aios_backend.engine.manager import Build
from aios_common.platforms import MacOSPlatform, WindowsPlatform


class FakeEngines:
    """start_fn/probe_fn stand-ins. ``fail`` lists builds whose start fails; the GPU build also
    fails to start at a step size above ``gpu_step_limit``."""

    def __init__(
        self,
        gpus: list[str] | None = None,
        fail: set[str] | None = None,
        gpu_step_limit: int | None = None,
    ) -> None:
        self.gpus = gpus or []
        self.fail = fail or set()
        self.gpu_step_limit = gpu_step_limit
        self.started: list[str] = []
        self.steps: list[int] = []
        self.probes = 0
        self.engines: list[Engine] = []

    def start(
        self, engine_dir: Path, model: Path, temp: Path, job: ChildJob, build: str, step: int
    ) -> Engine:
        assert engine_dir.name == build
        self.started.append(build)
        self.steps.append(step)
        too_big = build != "cpu" and self.gpu_step_limit is not None
        if build in self.fail or (too_big and step > (self.gpu_step_limit or 0)):
            raise EngineError("engine_exit_on_start")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        job.assign(proc)
        engine = Engine(proc, 0, "key", model, build)
        self.engines.append(engine)
        return engine

    def probe(self, engine_dir: Path, temp: Path) -> list[str]:
        self.probes += 1
        return self.gpus

    def cleanup(self) -> None:
        for e in self.engines:
            if e.alive():
                e.process.kill()
                e.process.wait()


def setup(
    tmp_path: Path,
    fakes: FakeEngines,
    *,
    model: bool = True,
    vulkan: bool = False,
    **kw: Any,
) -> tuple[EngineManager, Components]:
    root = tmp_path / "llama"
    for build in ("cpu", "vulkan") if vulkan else ("cpu",):
        (root / build).mkdir(parents=True)
        (root / build / EXE).write_bytes(b"")
    models = tmp_path / "models"
    models.mkdir()
    if model:
        (models / "Qwen3-4B-Q4_K_M.gguf").write_bytes(b"")
    c = Components()
    kw.setdefault("watch_interval_s", 0.05)
    # The manager's logic, the same on every OS: "vulkan" stands for the platform's GPU build.
    kw.setdefault("gpu_build", Build.VULKAN)
    m = EngineManager(
        root, models, tmp_path / "engine-tmp", c, start_fn=fakes.start, probe_fn=fakes.probe, **kw
    )
    return m, c


def run(fakes: FakeEngines, m: EngineManager, body: Callable[[], Awaitable[None]]) -> None:
    async def main() -> None:
        await m.startup()
        try:
            await body()
        finally:
            await m.shutdown()

    try:
        asyncio.run(main())
    finally:
        fakes.cleanup()


async def until(cond: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.02)


def test_ipc_30_engine_starts_only_when_needed(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)

    async def body() -> None:
        await asyncio.sleep(0.2)
        assert fakes.started == [] and c.engine is ComponentState.NOT_STARTED
        async with m.use():
            assert c.engine is ComponentState.OK
            assert c.engine_build == "cpu"
            assert c.engine_model == "Qwen3-4B-Q4_K_M.gguf"
        await m.ensure()
        assert fakes.started == ["cpu"]  # already running: not started twice

    run(fakes, m, body)


def test_no_model_leaves_the_engine_stopped(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes, model=False)

    async def body() -> None:
        with pytest.raises(NoModel):
            await m.ensure()
        assert fakes.started == [] and c.engine is ComponentState.NOT_STARTED

    run(fakes, m, body)


def test_gpu_build_is_used_when_a_gpu_is_found(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True)

    async def body() -> None:
        await m.ensure()
        assert c.engine_build == "vulkan" and not c.engine_cpu_fallback

    run(fakes, m, body)


def test_the_gpu_build_reads_in_the_step_size_chosen_for_the_model(tmp_path: Path) -> None:
    """fit.step_size decides per model and computer (through aios_backend.local); the CPU build
    gains nothing from bigger steps and keeps the default, even after a GPU failure."""
    fakes = FakeEngines(gpus=["Vulkan0"], fail={"vulkan"})
    asked: list[Path] = []

    def step_fn(model: Path) -> int:
        asked.append(model)
        return 4096

    m, _c = setup(tmp_path, fakes, vulkan=True, step_fn=step_fn)

    async def body() -> None:
        await m.ensure()

    run(fakes, m, body)
    assert fakes.started == ["vulkan", "vulkan", "cpu"]  # the default step is tried first
    assert fakes.steps == [4096, 512, 512]
    assert [p.name for p in asked] == ["Qwen3-4B-Q4_K_M.gguf"]  # asked for the GPU build only


def test_a_gpu_start_that_fails_at_a_bigger_step_is_tried_at_the_default_step(
    tmp_path: Path,
) -> None:
    """Review: the bigger step's buffers are the likeliest reason a model did not fit on the
    card. It is tried once more on the card at 512 before the processor, and keeps 512 for the
    session (an idle unload and restart does not try the bigger step again)."""
    fakes = FakeEngines(gpus=["Vulkan0"], gpu_step_limit=512)
    m, c = setup(tmp_path, fakes, vulkan=True, step_fn=lambda _model: 4096)

    async def body() -> None:
        engine = await m.ensure()
        assert engine.build == "vulkan" and not c.engine_cpu_fallback
        await m.unload(engine.model)  # stopped, as when unloaded while idle
        again = await m.ensure()
        assert again.build == "vulkan" and not c.engine_cpu_fallback

    run(fakes, m, body)
    assert list(zip(fakes.started, fakes.steps, strict=True)) == [
        ("vulkan", 4096),
        ("vulkan", 512),
        ("vulkan", 512),
    ]


def test_a_gpu_crash_at_a_bigger_step_restarts_on_the_card_at_the_default_step(
    tmp_path: Path,
) -> None:
    """A bigger step can also run out of card memory on the first long prompt, after the
    start. The engine restarts on the card at 512; a crash at 512 goes to the processor."""
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True, step_fn=lambda _model: 4096)

    async def body() -> None:
        gpu = await m.ensure()
        gpu.process.kill()
        await until(lambda: len(fakes.started) == 2 and c.engine is ComponentState.OK)
        assert c.engine_build == "vulkan" and not c.engine_cpu_fallback
        assert await m.lost_gpu(gpu)  # the caller retries once, on the card at 512
        (await m.ensure()).process.kill()
        await until(lambda: c.engine_build == "cpu" and c.engine is ComponentState.OK)
        assert c.engine_cpu_fallback

    run(fakes, m, body)
    assert list(zip(fakes.started, fakes.steps, strict=True)) == [
        ("vulkan", 4096),
        ("vulkan", 512),
        ("cpu", 512),
    ]


@pytest.mark.parametrize(("gpus", "vulkan_build"), [([], True), (["Vulkan0"], False)])
def test_cpu_build_without_a_gpu_or_without_the_gpu_build(
    tmp_path: Path, gpus: list[str], vulkan_build: bool
) -> None:
    fakes = FakeEngines(gpus=gpus)
    m, c = setup(tmp_path, fakes, vulkan=vulkan_build)

    async def body() -> None:
        await m.ensure()
        assert c.engine_build == "cpu" and not c.engine_cpu_fallback

    run(fakes, m, body)
    assert fakes.probes == (1 if vulkan_build else 0)  # no GPU build: nothing to probe


def test_safe_mode_forces_the_cpu_build(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True, safe_mode=True)

    async def body() -> None:
        await m.ensure()
        assert c.engine_build == "cpu" and fakes.probes == 0

    run(fakes, m, body)


def test_ac_09_gpu_build_that_fails_to_start_falls_back_to_cpu(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"], fail={"vulkan"})
    m, c = setup(tmp_path, fakes, vulkan=True)

    async def body() -> None:
        await m.ensure()
        assert fakes.started == ["vulkan", "cpu"]
        assert c.engine is ComponentState.OK and c.engine_build == "cpu"
        assert c.engine_cpu_fallback

    run(fakes, m, body)


def test_ac_09_gpu_crash_restarts_on_cpu_at_once(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True)

    async def body() -> None:
        gpu = await m.ensure()
        gpu.process.kill()  # forced GPU failure
        await until(lambda: c.engine_build == "cpu" and c.engine is ComponentState.OK)
        assert fakes.started == ["vulkan", "cpu"] and c.engine_cpu_fallback
        # The fallback holds for the session: the next start is CPU again.
        assert (await m.ensure()).build == "cpu"

    run(fakes, m, body)


def test_cpu_crash_is_reported_and_the_next_request_restarts(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)

    async def body() -> None:
        first = await m.ensure()
        first.process.kill()
        await until(lambda: c.engine is ComponentState.FAILED)
        assert fakes.started == ["cpu"]  # no restart until something needs it
        second = await m.ensure()
        assert second is not first and second.alive() and c.engine is ComponentState.OK

    run(fakes, m, body)


def test_failed_cpu_start_is_reported(tmp_path: Path) -> None:
    fakes = FakeEngines(fail={"cpu"})
    m, c = setup(tmp_path, fakes)

    async def body() -> None:
        with pytest.raises(EngineError):
            await m.ensure()
        assert c.engine is ComponentState.FAILED

    run(fakes, m, body)


def test_idle_engine_is_unloaded_and_the_next_request_restarts_it(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes, idle_unload_s=0.3)

    async def body() -> None:
        async with m.use() as first:
            pass
        # The watcher marks the engine unloaded once stop() returns, a moment after the process
        # ends; wait for the mark, not the process, or a busy machine sees the moment between.
        await until(lambda: c.engine_idle_unloaded)
        assert not first.alive() and c.engine is ComponentState.NOT_STARTED
        assert c.engine_build is None and c.engine_model is None
        async with m.use() as second:
            assert second.alive() and c.engine is ComponentState.OK
            assert not c.engine_idle_unloaded

    run(fakes, m, body)


def test_engine_in_use_is_not_unloaded(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes, idle_unload_s=0.1)

    async def body() -> None:
        async with m.use() as engine:
            await asyncio.sleep(0.5)  # a long answer
            assert engine.alive() and c.engine is ComponentState.OK

    run(fakes, m, body)


def test_shutdown_stops_the_engine(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)
    engines: list[Engine] = []

    async def body() -> None:
        engines.append(await m.ensure())

    run(fakes, m, body)
    assert not engines[0].alive() and c.engine is ComponentState.NOT_STARTED


def test_device_list_parsing() -> None:
    text = (
        "Available devices:\n"
        "  Vulkan0: NVIDIA GeForce RTX 3070 Ti Laptop GPU (8192 MiB, 7800 MiB free)\n"
        "  Vulkan1: Intel(R) UHD Graphics (4096 MiB, 4000 MiB free)\n"
    )
    assert parse_device_list(text) == ["Vulkan0", "Vulkan1"]
    assert parse_device_list("Available devices:\n  (none)\n") == []
    assert parse_device_list("") == []


def test_devices_report_free_memory_and_built_in_graphics() -> None:
    listing = (
        "Available devices:\n"
        "  Vulkan0: NVIDIA GeForce RTX 3070 Ti Laptop GPU (8192 MiB, 7800 MiB free)\n"
        "  Vulkan1: AMD Radeon(TM) Graphics (8192 MiB, 8000 MiB free)\n"
    )
    log = (
        "ggml_vulkan: Found 2 Vulkan devices:\n"
        "ggml_vulkan: 0 = NVIDIA GeForce RTX 3070 Ti Laptop GPU (NVIDIA) | uma: 0 | fp16: 1 |"
        " bf16: 0 | warp size: 32 | shared memory: 49152 | int dot: 1 | matrix cores: KHR_coopmat\n"
        "ggml_vulkan: 1 = AMD Radeon(TM) Graphics (AMD proprietary driver) | uma: 1 | fp16: 1\n"
    )
    assert parse_devices(listing, log) == [
        Device("Vulkan0", 8192, 7800, integrated=False),
        Device("Vulkan1", 8192, 8000, integrated=True),
    ]
    assert parse_devices(listing)[0].integrated is None  # not reported: unknown


def test_devices_from_the_engine_b12111_verbose_log() -> None:
    """b12111 prints "uma" only at debug level, with a time and level in front of each line."""
    listing = (
        "Available devices:\n"
        "  Vulkan0: Intel(R) Iris(R) Xe Graphics (ADL GT2) (23831 MiB, 21326 MiB free)\n"
        "  Vulkan1: NVIDIA GeForce RTX 3070 Ti Laptop GPU (8192 MiB, 7824 MiB free)\n"
    )
    log = (
        "0.00.076.917 D ggml_vulkan: Found 2 Vulkan devices:\n"
        "0.00.077.045 D ggml_vulkan: 0 = Intel(R) Iris(R) Xe Graphics (ADL GT2) (Intel open-source"
        " Mesa driver) | uma: 1 | fp16: 1 | bf16: 0 | fp4: 0 | warp size: 32 | shared memory: 49152"
        " | int dot: 1 | matrix cores: none\n"
        "0.00.077.157 D ggml_vulkan: 1 = NVIDIA GeForce RTX 3070 Ti Laptop GPU (NVIDIA) | uma: 0 |"
        " fp16: 1 | bf16: 1 | fp4: 0 | warp size: 32 | shared memory: 49152 | int dot: 1 |"
        " matrix cores: NV_coopmat2\n"
    )
    assert parse_devices(listing, log) == [
        Device("Vulkan0", 23831, 21326, integrated=True),
        Device("Vulkan1", 8192, 7824, integrated=False),
    ]


def test_the_device_probe_asks_for_the_verbose_lines_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--list-devices lists and exits at once, so --verbose must come before it."""
    (tmp_path / EXE).write_bytes(b"")
    seen: list[list[str]] = []

    def start_child(_self: object, args: list[str], **kw: object) -> subprocess.Popen[bytes]:
        seen.append(args)
        raise OSError  # the command line is all this test needs; a failed start means no GPU

    monkeypatch.setattr(type(launcher.platforms.current()), "start_child", start_child)
    assert launcher.probe_devices(tmp_path, tmp_path / "temp") == []
    assert seen[0][1:] == ["--verbose", "--list-devices"]


def test_d06_turning_safe_mode_on_stops_an_idle_gpu_engine(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True)

    async def body() -> None:
        gpu = await m.ensure()
        assert gpu.build == "vulkan"
        await m.set_safe_mode(True)
        assert not gpu.alive() and c.engine is ComponentState.NOT_STARTED
        assert (await m.ensure()).build == "cpu"
        assert fakes.started == ["vulkan", "cpu"]

    run(fakes, m, body)


def test_d06_safe_mode_waits_for_the_answer_in_progress(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, c = setup(tmp_path, fakes, vulkan=True)

    async def body() -> None:
        async with m.use() as gpu:
            await m.set_safe_mode(True)
            await asyncio.sleep(0.2)
            assert gpu.alive()  # not cut off mid-answer
        # The process ends a moment before the manager records it.
        await until(lambda: not gpu.alive() and c.engine is ComponentState.NOT_STARTED)

    run(fakes, m, body)


def test_d06_lost_gpu_is_true_only_for_a_dead_gpu_engine(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    m, _ = setup(tmp_path, fakes, vulkan=True, watch_interval_s=60)

    async def body() -> None:
        gpu = await m.ensure()
        assert not await m.lost_gpu(gpu, wait_s=0.1)  # still running: a plain error
        gpu.process.kill()
        assert await m.lost_gpu(gpu)
        cpu = await m.ensure()  # the retry
        assert cpu.build == "cpu"
        cpu.process.kill()
        assert not await m.lost_gpu(cpu)  # a CPU crash is not retried

    run(fakes, m, body)


def _two_models(tmp_path: Path) -> tuple[Path, Path]:
    a = tmp_path / "models" / "Qwen3-4B-Q4_K_M.gguf"
    b = tmp_path / "models" / "Other-Q4_K_M.gguf"
    b.write_bytes(b"")
    return a, b


def test_d05_another_model_is_loaded_when_the_engine_is_idle(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)
    a, b = _two_models(tmp_path)

    async def body() -> None:
        first = await m.ensure(a)
        second = await m.ensure(b)
        assert second.model == b and c.engine_model == b.name
        assert not first.alive()  # one model at a time (MVP 2.2)

    run(fakes, m, body)


def test_d05_another_model_waits_for_the_answer_in_progress(tmp_path: Path) -> None:
    """Model B asked for while model A answers: never model A, and A's answer is not cut off."""
    fakes = FakeEngines()
    m, _ = setup(tmp_path, fakes)
    a, b = _two_models(tmp_path)

    async def body() -> None:
        first = await m.acquire(a)
        switch = asyncio.create_task(m.ensure(b, wait_s=5.0))
        await asyncio.sleep(0.3)
        assert not switch.done() and first.alive()  # A keeps answering
        m.release()
        second = await switch
        assert second.model == b and not first.alive()

    run(fakes, m, body)


def test_d05_another_model_is_busy_if_the_answer_does_not_end(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)
    a, b = _two_models(tmp_path)

    async def body() -> None:
        first = await m.acquire(a)
        try:
            with pytest.raises(EngineBusy):
                await m.ensure(b, wait_s=0.2)
            assert first.alive() and c.engine_model == a.name
            assert (await m.ensure(a, wait_s=0)) is first  # the same model is fine
        finally:
            m.release()

    run(fakes, m, body)


def test_i04_unload_stops_the_engine_only_for_its_own_model(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, c = setup(tmp_path, fakes)
    a, b = _two_models(tmp_path)

    async def body() -> None:
        engine = await m.ensure(a)
        await m.unload(b)  # another file: the engine keeps running
        assert engine.alive() and c.engine is ComponentState.OK
        await m.unload(a)
        assert not engine.alive() and c.engine is ComponentState.NOT_STARTED

    run(fakes, m, body)


def test_i04_unload_refuses_while_an_answer_uses_the_model(tmp_path: Path) -> None:
    fakes = FakeEngines()
    m, _ = setup(tmp_path, fakes)
    a, _ = _two_models(tmp_path)

    async def body() -> None:
        async with m.use(a) as engine:
            with pytest.raises(EngineBusy):
                await m.unload(a)
            assert engine.alive()
        await m.unload(a)
        assert not engine.alive()

    run(fakes, m, body)


def test_free_graphics_memory_is_read_only_when_it_means_something(tmp_path: Path) -> None:
    fakes = FakeEngines(gpus=["Vulkan0"])
    card = Device("Vulkan0", 8192, 7800, integrated=False)
    m, _ = setup(tmp_path, fakes, vulkan=True, devices_fn=lambda d, t: [card])
    seen: list[object] = []

    async def body() -> None:
        seen.append(await m.devices())  # nothing loaded: the card's free memory
        async with m.use():  # a GPU engine holds memory: no reading
            seen.append(await m.devices())
        await m.set_safe_mode(True)  # the GPU build is never started
        seen.append(await m.devices())

    run(fakes, m, body)
    assert seen == [[card], None, []]


def test_metal_is_the_gpu_build_where_the_platform_names_it(tmp_path: Path) -> None:
    # macOS (ADR 0024): the GPU build is metal/, not vulkan/; everything else is the same.
    fakes = FakeEngines(gpus=["MTL0"], fail={"metal"})
    m, c = setup(tmp_path, fakes, gpu_build=Build.METAL)
    (tmp_path / "llama" / "metal").mkdir()
    (tmp_path / "llama" / "metal" / EXE).write_bytes(b"")

    async def body() -> None:
        await m.ensure()
        assert fakes.started == ["metal", "cpu"]  # the Metal build failed to start
        assert c.engine_build == "cpu" and c.engine_cpu_fallback

    run(fakes, m, body)


def test_metal_reads_in_the_step_size_chosen_for_the_model_too(tmp_path: Path) -> None:
    """The step size is for the platform's GPU build, whatever it is called; one that does not
    fit is tried again at the default step, still on Metal."""
    fakes = FakeEngines(gpus=["MTL0"], gpu_step_limit=2048)
    m, c = setup(tmp_path, fakes, gpu_build=Build.METAL, step_fn=lambda _model: 4096)
    (tmp_path / "llama" / "metal").mkdir()
    (tmp_path / "llama" / "metal" / EXE).write_bytes(b"")

    async def body() -> None:
        await m.ensure()
        assert list(zip(fakes.started, fakes.steps, strict=True)) == [
            ("metal", 4096),
            ("metal", 512),
        ]
        assert c.engine_build == "metal" and not c.engine_cpu_fallback

    run(fakes, m, body)


def test_the_gpu_build_comes_from_the_platform_layer(tmp_path: Path) -> None:
    from aios_common import platforms

    m, _ = setup(tmp_path, FakeEngines(), gpu_build=None)
    assert m.gpu_build == platforms.current().gpu_build


def test_devices_share_the_system_memory_where_the_platform_says_so() -> None:
    # macOS (ADR 0024): the chip's graphics use the system memory, so its free memory must not
    # be counted on top of the computer's. The platform layer says so, not the device's name.
    listing = "Available devices:\n  MTL0: Apple M2 Pro (21845 MiB, 21844 MiB free)\n"
    assert parse_devices(listing, shares_memory=True) == [Device("MTL0", 21845, 21844, True)]
    assert parse_devices(listing) == [Device("MTL0", 21845, 21844, None)]  # unknown elsewhere
    assert MacOSPlatform.gpu_shares_memory is True and WindowsPlatform.gpu_shares_memory is None
