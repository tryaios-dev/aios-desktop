"""Process manager for llama-server (MVP 5.1, 11.1; Master FR-38; contract IPC-30 to IPC-52).

* Starts the engine only when a local conversation needs it (``use()``), on the platform's GPU
  build (Vulkan, or Metal on macOS) when it finds a GPU, otherwise on the CPU build.
* "Safe mode (CPU)" (D-06, saved in chats.db by ``apps/settings``): while it is on the GPU
  binary is never started, not even to probe for a GPU. Turning it on stops a running GPU
  engine as soon as no answer is using it.
* If the GPU build fails to start or crashes, it switches to the CPU build for the rest of the
  session, restarts at once and reports ``engine_cpu_fallback`` on ``/health`` (MVP 4.3). A
  caller whose request died with the GPU engine (``lost_gpu()``) retries it once, so the user
  still gets that answer from the CPU build. A model started with a step size bigger than the
  default (``fit.step_size``) is first tried once more on the GPU build at the default step:
  the bigger step's buffers are the likeliest reason it did not fit on the card. That model
  keeps the default step for the rest of the session.
* A watcher checks every second that the engine is still running and unloads it after an
  idle period; the next request starts it again.
* Every engine runs in the backend's kill-on-close Job Object (IPC-50); orphans from a crash
  are ended at start-up (IPC-52).
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from enum import StrEnum
from pathlib import Path

from aios_backend.components import Components, ComponentState
from aios_backend.engine.job import ChildJob, kill_on_close_job
from aios_backend.engine.launcher import (
    DEFAULT_STEP,
    EXE,
    Device,
    Engine,
    EngineError,
    find_model,
    list_gpus,
    probe_devices,
    start,
)
from aios_backend.engine.orphans import kill_orphans
from aios_common import platforms
from aios_common.logging import get_logger, log_event

IDLE_UNLOAD_S = 300.0  # 5 minutes without a request
WATCH_INTERVAL_S = 1.0
# How long a request for another model waits for the answer in progress (D-05).
SWITCH_WAIT_S = 120.0
SWITCH_POLL_S = 0.05

log = get_logger("engine")


class Build(StrEnum):
    CPU = "cpu"
    VULKAN = "vulkan"
    METAL = "metal"


class NoModel(Exception):
    """No model in the models folder."""


class EngineBusy(Exception):
    """Another model is loaded and still answering; it was not cut off (D-05)."""


StartFn = Callable[[Path, Path, Path, ChildJob, str, int], Engine]
ProbeFn = Callable[[Path, Path], list[str]]
DevicesFn = Callable[[Path, Path], list[Device]]


class EngineManager:
    def __init__(
        self,
        engine_root: Path,
        models_dir: Path,
        temp_dir: Path,
        components: Components,
        *,
        idle_unload_s: float = IDLE_UNLOAD_S,
        safe_mode: bool = False,
        watch_interval_s: float = WATCH_INTERVAL_S,
        start_fn: StartFn = start,
        probe_fn: ProbeFn = list_gpus,
        devices_fn: DevicesFn = probe_devices,
        model_fn: Callable[[], Path | None] | None = None,
        gpu_build: Build | None = None,
        step_fn: Callable[[Path], int] | None = None,
    ) -> None:
        self._root = engine_root  # holds cpu/ and the GPU build's folder (vulkan/ or metal/)
        # The build that runs on the graphics card on this OS (platform layer).
        self.gpu_build = gpu_build or Build(platforms.current().gpu_build)
        self._models_dir = models_dir
        self._temp_dir = temp_dir
        self._c = components
        self._idle_unload_s = idle_unload_s
        self._safe_mode = safe_mode
        self._watch_interval_s = watch_interval_s
        self._start_fn = start_fn
        self._probe_fn = probe_fn
        self._devices_fn = devices_fn
        # Which model file to load when none is asked for: the default installed model
        # (aios_backend.local), else the first .gguf in the models folder.
        self._model_fn = model_fn or (lambda: find_model(self._models_dir))
        # The GPU build's step size for a model file (fit.step_size, through aios_backend.local).
        self._step_fn = step_fn or (lambda _model: DEFAULT_STEP)

        self._engine: Engine | None = None
        self._lock = asyncio.Lock()
        self._job = kill_on_close_job()
        self._leases = 0
        self._last_used = 0.0
        self._has_gpu: bool | None = None  # probed once, on the first start
        self._cpu_fallback = False
        self._engine_step = DEFAULT_STEP  # the running engine's step size (-b/-ub)
        self._default_step: set[Path] = set()  # models that failed at a bigger step
        self._watcher: asyncio.Task[None] | None = None

    # ---- lifetime -------------------------------------------------------------------------

    async def startup(self) -> None:
        await asyncio.to_thread(kill_orphans, self._root)
        self._watcher = asyncio.create_task(self._watch())

    async def shutdown(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watcher
            self._watcher = None
        engine, self._engine = self._engine, None
        if engine is not None:
            await asyncio.to_thread(engine.stop)
        self._set(ComponentState.NOT_STARTED)
        self._job.close()

    @property
    def job(self) -> ChildJob:
        """The backend's kill-on-close job (IPC-50); the evidence writer joins it too."""
        return self._job

    @property
    def safe_mode(self) -> bool:
        return self._safe_mode

    @property
    def gpu_found(self) -> bool:
        """A GPU was found and its build has not failed this session (the voice engine follows
        the chat engine's choice; it does not probe on its own)."""
        return bool(self._has_gpu) and not self._cpu_fallback

    async def devices(self) -> list[Device] | None:
        """The GPU build's devices and their free memory, for choosing a model. [] when the
        engine would run on the CPU build (safe mode, no GPU build, an earlier GPU failure).
        None while a GPU engine is running: its model holds memory, so free memory now would
        be wrong, and the caller keeps what it measured before."""
        async with self._lock:
            if self._safe_mode or self._cpu_fallback:
                return []
            if self._engine is not None and self._engine.build == self.gpu_build:
                return None
            gpu_dir = self._root / self.gpu_build
            if not (gpu_dir / EXE).is_file():
                return []
            return await asyncio.to_thread(self._devices_fn, gpu_dir, self._temp_dir)

    async def set_safe_mode(self, on: bool) -> None:
        async with self._lock:
            if on != self._safe_mode:
                log_event(log, "engine_safe_mode", status="on" if on else "off")
            self._safe_mode = on
            await self._leave_gpu_if_safe_mode()

    # ---- use ------------------------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def use(self, model: Path | None = None) -> AsyncIterator[Engine]:
        """The running engine, started if needed. Not unloaded while in use."""
        engine = await self.acquire(model)
        try:
            yield engine
        finally:
            self.release()

    async def acquire(self, model: Path | None = None, wait_s: float = SWITCH_WAIT_S) -> Engine:
        """Like ``use``, for callers in a worker thread: pair every call with ``release``."""
        engine = await self.ensure(model, wait_s=wait_s)
        self._leases += 1
        return engine

    async def lease_if_loaded(self, model: Path) -> Engine | None:
        """The running engine with a lease (pair with ``release``) if it has ``model`` loaded;
        otherwise None. Never starts, stops or waits for an engine (G-04 token counts)."""
        if self._lock.locked():  # starting or stopping: no engine to use right now
            return None
        engine = self._engine
        if engine is None or not engine.alive() or not _same_file(engine.model, model):
            return None
        self._leases += 1
        return engine

    def release(self) -> None:
        self._leases -= 1
        self._last_used = time.monotonic()

    async def ensure(self, model: Path | None = None, wait_s: float = SWITCH_WAIT_S) -> Engine:
        """Start the engine if it is not running, with ``model`` (default: the default model).
        One model is loaded at a time (MVP 2.2): asking for another one restarts the engine.
        An answer in progress is never cut off and the caller never gets the other model
        (D-05): it waits up to ``wait_s`` for that answer to end, then raises ``EngineBusy``.
        Also raises ``NoModel`` or ``EngineError``."""
        deadline = time.monotonic() + wait_s
        while True:
            async with self._lock:
                self._last_used = time.monotonic()
                self._reap()
                wanted = model or self._model_fn()
                engine = self._engine
                other = engine is not None and wanted is not None and engine.model != wanted
                if engine is not None and other and self._leases:
                    if time.monotonic() >= deadline:
                        log_event(log, "engine_switch_busy", component=engine.build)
                        raise EngineBusy
                elif engine is not None and other:
                    self._engine = None
                    await asyncio.to_thread(engine.stop)
                    self._set(ComponentState.NOT_STARTED)
                    return await self._start(wanted)
                elif engine is not None:
                    return engine
                else:
                    return await self._start(wanted)
            await asyncio.sleep(SWITCH_POLL_S)  # the other model's answer is still running

    async def unload(self, model: Path) -> None:
        """Stop the engine if it has ``model`` loaded, so the file can be deleted (I-04).
        Raises ``EngineBusy`` while an answer uses it: that answer is never cut off."""
        async with self._lock:
            self._reap()
            engine = self._engine
            if engine is None or not _same_file(engine.model, model):
                return
            if self._leases:
                raise EngineBusy
            self._engine = None
            await asyncio.to_thread(engine.stop)
            self._set(ComponentState.NOT_STARTED)
            log_event(log, "engine_unloaded_for_delete", component=engine.build)

    async def lost_gpu(self, engine: Engine, wait_s: float = 3.0) -> bool:
        """True if ``engine`` is the GPU build and has exited (a request to it just failed).
        The caller may then retry once: the next ``use()`` runs on the GPU build at the default
        step size if the model had a bigger one, otherwise on the CPU build."""
        if engine.build != self.gpu_build:
            return False
        deadline = time.monotonic() + wait_s
        while engine.alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return not engine.alive()

    # ---- internals (called with the lock held) --------------------------------------------

    async def _start(self, model: Path | None = None) -> Engine:
        model = model or self._model_fn()
        if model is None or not model.is_file():
            raise NoModel
        build = await self._pick_build()
        self._set(ComponentState.STARTING, build, model)
        step = DEFAULT_STEP
        if build is self.gpu_build and _key(model) not in self._default_step:
            step = await asyncio.to_thread(self._step_fn, model)
        try:
            engine = await asyncio.to_thread(
                self._start_fn,
                self._root / build,
                model,
                self._temp_dir,
                self._job,
                build.value,
                step,
            )
        except EngineError as exc:
            if build is Build.CPU:
                self._set(ComponentState.FAILED)
                raise
            if not self._smaller_step(model, step, str(exc)):
                self._fall_back(str(exc))
            return await self._start(model)
        self._engine = engine
        self._engine_step = step
        self._last_used = time.monotonic()
        self._set(ComponentState.OK, build, model)
        return engine

    async def _pick_build(self) -> Build:
        if self._safe_mode or self._cpu_fallback:
            return Build.CPU
        if self._has_gpu is None:
            gpu_dir = self._root / self.gpu_build
            self._has_gpu = (gpu_dir / EXE).is_file() and bool(
                await asyncio.to_thread(self._probe_fn, gpu_dir, self._temp_dir)
            )
        return self.gpu_build if self._has_gpu else Build.CPU

    def _reap(self) -> Build | None:
        """If the engine exited on its own, forget it. Returns the build that crashed."""
        engine = self._engine
        if engine is None or engine.alive():
            return None
        self._engine = None
        log_event(
            log,
            "engine_exited",
            component=engine.build,
            error_code=str(engine.process.returncode),
        )
        crashed = Build(engine.build)
        if crashed is self.gpu_build and not self._smaller_step(
            engine.model, self._engine_step, "engine_crashed"
        ):
            self._fall_back("engine_crashed")
        self._set(ComponentState.FAILED)
        return crashed

    async def _leave_gpu_if_safe_mode(self) -> None:
        engine = self._engine
        if not self._safe_mode or engine is None or engine.build != self.gpu_build or self._leases:
            return
        self._engine = None
        await asyncio.to_thread(engine.stop)
        self._set(ComponentState.NOT_STARTED)

    def _smaller_step(self, model: Path, step: int, reason: str) -> bool:
        """The GPU build failed with ``model`` at ``step``. True if it is tried once more at the
        default step (the step was bigger); the CPU build is the next fallback after that."""
        if step <= DEFAULT_STEP:
            return False
        self._default_step.add(_key(model))
        log_event(log, "engine_gpu_default_step", error_code=reason, count=step)
        return True

    def _fall_back(self, reason: str) -> None:
        self._cpu_fallback = True
        self._c.engine_cpu_fallback = True
        log_event(log, "engine_gpu_fallback", error_code=reason)

    def _set(
        self, state: ComponentState, build: Build | None = None, model: Path | None = None
    ) -> None:
        self._c.engine = state
        self._c.engine_build = build.value if build else None
        self._c.engine_model = model.name if model else None
        if state is not ComponentState.NOT_STARTED:
            self._c.engine_idle_unloaded = False

    # ---- watcher --------------------------------------------------------------------------

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(self._watch_interval_s)
            if self._lock.locked():  # a start or stop is in progress
                continue
            try:
                async with self._lock:
                    await self._check()
            except Exception as exc:  # the watcher must survive anything
                log_event(log, "engine_watch_error", error_code=type(exc).__name__)

    async def _check(self) -> None:
        if self._reap() is self.gpu_build:
            # MVP 4.3: a GPU crash restarts the engine at once: on the CPU build, or first on
            # the GPU build at the default step size (``_smaller_step``).
            with contextlib.suppress(NoModel, EngineError):
                await self._start()
            return
        await self._leave_gpu_if_safe_mode()  # safe mode turned on during an answer
        engine = self._engine
        if engine is None or self._leases:
            return
        if time.monotonic() - self._last_used >= self._idle_unload_s:
            self._engine = None
            await asyncio.to_thread(engine.stop)
            self._set(ComponentState.NOT_STARTED)
            self._c.engine_idle_unloaded = True
            log_event(log, "engine_idle_unloaded", component=engine.build)


def _key(model: Path) -> Path:
    try:
        return model.resolve()
    except OSError:
        return model


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b
