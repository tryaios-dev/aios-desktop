"""Processor and memory of every AIOS process (Ready for testing, M2). The same on every system.

    uv run python tools/bench/process_sample.py --label at-rest --seconds 600 [--interval 1]
        [--root-pid 1234] [--out runs/at-rest.json]

Finds the AIOS processes (Electron and its helpers, the backend, the evidence writer, the
engine and the dictation server) and samples each one with psutil every --interval seconds.
Writes one JSON file per run: the machine, the processes found, and for each role the mean and
peak processor use (percent of one core) and the first, last and peak resident memory. Reads
only process figures: no command line, path, window title or file content is written.

Without --root-pid it looks for processes by name. With it, the process and all its children are
sampled (pass Electron main's PID, or the backend's when it runs alone).
"""

import argparse
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

# A process name without its extension -> the role it plays. Electron's helpers are found as the
# children of the main process, and the engine and dictation server as the backend's.
ROOT_NAMES = {"aios": "electron", "electron": "electron", "backend": "backend"}
ROLE_BY_NAME = {
    "backend": "backend",
    "evidence-writer": "evidence-writer",
    "llama-server": "engine",
    "whisper-server": "dictation",
}
MB = 1024 * 1024


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0].lower() if "." in name else name.lower()


def role_of(proc: psutil.Process) -> str:
    """A short role name. Electron's helpers are told apart by their --type switch only."""
    try:
        stem = _stem(proc.name())
        if stem in ROLE_BY_NAME:
            return ROLE_BY_NAME[stem]
        if stem in ("python", "python3", "uv"):  # a development run, from the sources
            args = " ".join(proc.cmdline())
            if "aios_evidence_writer" in args:
                return "evidence-writer"
            return "backend" if _runs_backend(proc) else "python"
        if stem in ("aios", "electron"):
            for arg in proc.cmdline():
                if arg.startswith("--type="):
                    return f"electron-{arg[7:]}"
            return "electron-main"
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    return "other"


def _runs_backend(proc: psutil.Process) -> bool:
    """A development backend or evidence writer (``python -m aios_backend``, ``aios-backend``)."""
    try:
        args = proc.cmdline()
        return any(
            a in ("aios_backend", "aios_evidence_writer") or "aios-backend" in a for a in args
        )
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def _with_children(proc: psutil.Process) -> list[psutil.Process]:
    try:
        return [proc, *proc.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return []


def find(root_pid: int | None) -> list[psutil.Process]:
    if root_pid is not None:
        return _with_children(psutil.Process(root_pid))
    found: dict[int, psutil.Process] = {}
    for proc in psutil.process_iter(["name"]):
        stem = _stem(proc.info["name"] or "")
        if stem in ROOT_NAMES or stem in ROLE_BY_NAME or _runs_backend(proc):
            for p in _with_children(proc):
                found[p.pid] = p
    # Never this script, nor what started it.
    me = psutil.Process()
    for p in [me, *me.parents()]:
        found.pop(p.pid, None)
    return list(found.values())


REDISCOVER_S = 5.0  # processes that start later (the engine starts on demand) join the count


def sample(
    procs: list[psutil.Process],
    seconds: float,
    interval: float,
    rediscover: Callable[[], list[psutil.Process]] | None = None,
) -> dict[str, object]:
    roles: dict[int, str] = {}
    tracked: list[psutil.Process] = []

    def track(found: list[psutil.Process]) -> None:
        for p in found:
            if p.pid in roles:
                continue
            roles[p.pid] = role_of(p)
            tracked.append(p)
            try:
                p.cpu_percent(None)  # the first call only starts the count
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    track(procs)
    cpu: dict[str, list[float]] = {}
    rss: dict[str, list[float]] = {}
    own: dict[str, list[float]] = {}
    totals_cpu: list[float] = []
    totals_rss: list[float] = []
    began = time.monotonic()
    end = began + seconds
    next_look = began + REDISCOVER_S
    while time.monotonic() < end:
        time.sleep(interval)
        if rediscover is not None and time.monotonic() >= next_look:
            track(rediscover())
            next_look = time.monotonic() + REDISCOVER_S
        tick_cpu: dict[str, float] = {}
        tick_rss: dict[str, float] = {}
        tick_own: dict[str, float] = {}
        for p in tracked:
            try:
                c = p.cpu_percent(None)
                info = p.memory_info()
                m = info.rss / MB
                o = _private(info) / MB
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            role = roles[p.pid]
            tick_cpu[role] = tick_cpu.get(role, 0.0) + c
            tick_rss[role] = tick_rss.get(role, 0.0) + m
            tick_own[role] = tick_own.get(role, 0.0) + o
        for role in tick_cpu:
            cpu.setdefault(role, []).append(tick_cpu[role])
            rss.setdefault(role, []).append(tick_rss[role])
            own.setdefault(role, []).append(tick_own[role])
        totals_cpu.append(sum(tick_cpu.values()))
        totals_rss.append(sum(tick_rss.values()))
    by_role = {
        role: {
            "processes": sum(1 for r in roles.values() if r == role),
            "cpu_mean_pct": round(statistics.fmean(cpu[role]), 2),
            "cpu_peak_pct": round(max(cpu[role]), 1),
            "rss_first_mb": round(rss[role][0], 1),
            "rss_last_mb": round(rss[role][-1], 1),
            "rss_peak_mb": round(max(rss[role]), 1),
            "private_last_mb": round(own[role][-1], 1),
            "private_peak_mb": round(max(own[role]), 1),
        }
        for role in sorted(cpu)
    }
    total = (
        {
            "cpu_mean_pct": round(statistics.fmean(totals_cpu), 2),
            "cpu_peak_pct": round(max(totals_cpu), 1),
            "rss_first_mb": round(totals_rss[0], 1),
            "rss_last_mb": round(totals_rss[-1], 1),
            "rss_peak_mb": round(max(totals_rss), 1),
        }
        if totals_cpu
        else {}
    )
    # One point per sample: processor (percent of one core) and memory (MB) of all AIOS processes.
    timeline = [[round(c, 1), round(m)] for c, m in zip(totals_cpu, totals_rss, strict=True)]
    return {"samples": len(totals_cpu), "total": total, "by_role": by_role, "timeline": timeline}


def _private(info: Any) -> float:
    """Memory the process holds for itself, in bytes. The working set (rss) can be trimmed by the
    system while the memory is still held, so a falling rss alone does not mean memory came back.
    psutil reports ``private`` on some systems; elsewhere rss less the shared pages is used."""
    private = getattr(info, "private", None)
    if private is not None:
        return float(private)
    return float(info.rss - getattr(info, "shared", 0))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--label", required=True, help="what was happening, e.g. at-rest, model-loaded")
    p.add_argument("--seconds", type=float, default=600.0)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--root-pid", type=int)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    procs = find(args.root_pid)
    if not procs:
        print("No AIOS process found. Start AIOS first, or pass --root-pid.", file=sys.stderr)
        return 1
    result = {
        "tool": "process_sample/1",
        "label": args.label,
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
        "seconds": args.seconds,
        "interval": args.interval,
        "machine": {
            "os": platform.platform(),
            "cpu": platform.processor() or platform.machine(),
            "cores": psutil.cpu_count(logical=True),
            "memory_gb": round(psutil.virtual_memory().total / (1024**3), 1),
        },
        **sample(procs, args.seconds, args.interval, lambda: find(args.root_pid)),
    }
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, "utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
