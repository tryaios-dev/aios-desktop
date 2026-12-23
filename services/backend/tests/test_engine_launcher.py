"""Engine launcher against the Process and IPC Contract v1 (IPC-30 to IPC-32, IPC-50)."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from aios_backend.engine import launcher
from aios_backend.engine.job import kill_on_close_job
from aios_backend.engine.launcher import EXE, FIXED_FLAGS, PROMPT_CACHE_MIB, find_model, minimal_env


def test_ipc_31_fixed_flags_are_exactly_the_contract_set() -> None:
    assert FIXED_FLAGS == (
        "--host",
        "127.0.0.1",
        "--api-key-stdin",
        "--offline",
        "--no-webui",
        "--no-slots",
        "--no-ui-mcp-proxy",
    )
    forbidden = {
        "--api-key",
        "--api-key-file",
        "--tools",
        "--agent",
        "--connect",
        "--path",
        "--props",
    }
    assert not forbidden & set(FIXED_FLAGS)


def test_the_engine_runs_one_slot_with_a_capped_prompt_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pinned, not left to llama.cpp's defaults (4 slots, an 8 GiB saved-prompt cache). AIOS
    writes one answer at a time, so one slot holds the conversation; a title or summary in
    between saves it to the prompt cache, and the next message takes it back from there instead
    of reading the conversation again. The cache holds a full 16k conversation of every model
    that runs fast enough on the processor (Light: 672 MiB at f16) and of the largest catalogue
    model on a card (544 MiB at q8_0), and never 8 GiB on an 8 GB computer."""
    exe = tmp_path / EXE
    exe.write_bytes(b"")
    started: list[list[str]] = []

    def popen(args: list[str], **_kwargs: object) -> None:
        started.append(args)
        raise OSError("not started in this test")

    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    with pytest.raises(OSError):
        launcher.start(tmp_path, tmp_path / "m.gguf", tmp_path / "tmp", job=None)  # type: ignore[arg-type]
    args = started[0]
    assert args[args.index("-np") + 1] == "1"
    assert args[args.index("--cache-ram") + 1] == str(PROMPT_CACHE_MIB) == "1024"
    assert args[args.index("-c") + 1] == "16384"


@pytest.mark.parametrize(
    ("build", "step", "cache", "steps"),
    [("cpu", 512, "f16", None), ("cpu", 4096, "f16", None), ("vulkan", 4096, "q8_0", "4096")],
)
def test_the_cache_type_and_step_size_follow_the_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    build: str,
    step: int,
    cache: str,
    steps: str | None,
) -> None:
    """On the processor an f16 cache reads a long conversation about 2.7 times faster than q8_0;
    on a card the type does not change the speed and q8_0 takes half the memory. Only the GPU
    build reads in bigger steps (-b/-ub); the CPU build keeps llama.cpp's default."""
    exe = tmp_path / EXE
    exe.write_bytes(b"")
    started: list[list[str]] = []

    def popen(args: list[str], **_kwargs: object) -> None:
        started.append(args)
        raise OSError("not started in this test")

    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    with pytest.raises(OSError):
        launcher.start(tmp_path, tmp_path / "m.gguf", tmp_path / "tmp", None, build, step)  # type: ignore[arg-type]
    args = started[0]
    assert args[args.index("-ctk") + 1] == args[args.index("-ctv") + 1] == cache
    assert args[args.index("-fa") + 1] == "on"
    if steps is None:
        assert "-b" not in args and "-ub" not in args
    else:
        assert args[args.index("-b") + 1] == args[args.index("-ub") + 1] == steps


def test_ipc_32_environment_is_built_from_scratch(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("LLAMA_ARG_TOOLS", "all")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    env = minimal_env(tmp_path / "engine", tmp_path / "tmp")
    # Linux (requirements section 03) and macOS: a private home. Only Linux names the engine's
    # folder for its libraries; on macOS the programs find them by their own rpath.
    private_home = {"PATH", "HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "TMPDIR"}
    expected = {
        "win32": {"SystemRoot", "PATH", "TEMP", "TMP"},
        "darwin": private_home,
    }.get(sys.platform, private_home | {"LD_LIBRARY_PATH"})
    assert set(env) == expected
    assert str(tmp_path / "engine") in env["PATH"]


def test_find_model_picks_the_first_gguf(tmp_path: Path) -> None:
    assert find_model(tmp_path / "missing") is None
    assert find_model(tmp_path) is None
    (tmp_path / "b.gguf").write_bytes(b"")
    (tmp_path / "a.gguf").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("x")
    assert find_model(tmp_path) == tmp_path / "a.gguf"


# Windows: the Job Object. Linux: the platform's job (ADR 0019, B6).
@pytest.mark.skipif(sys.platform not in ("win32", "linux"), reason="no kill-on-close job here")
def test_ipc_50_closing_the_job_kills_its_processes() -> None:
    job = kill_on_close_job()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        job.assign(child)
        job.close()
        deadline = time.monotonic() + 10
        while child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        assert child.poll() is not None, "child survived the job handle being closed"
    finally:
        if child.poll() is None:
            child.kill()
