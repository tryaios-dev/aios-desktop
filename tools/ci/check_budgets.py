"""Size guards (Ready for testing, M6 and A12): CI fails when either grows by more than 10%.

    uv run python tools/ci/check_budgets.py ui [--dist apps/ui/dist]   # after the UI build
    uv run python tools/ci/check_budgets.py backend                    # backend start-up modules
    ... --update   # write today's figure as the new budget (after a change that lowers it)

The window's script: the bytes of the script the window loads at start (the entry named in
index.html) and of all its scripts together. The backend: how many modules are loaded once
``aios_backend.__main__`` and ``aios_backend.serving`` (which ``main()`` imports) are imported,
which is what every start of backend.exe pays.
Budgets live in tools/ci/budgets.json. A figure under its budget passes; raise a budget only
with the reason in the pull request.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUDGETS = Path(__file__).with_name("budgets.json")
ALLOWED_GROWTH = 1.10
_ENTRY = re.compile(r'<script[^>]+src="\.?/?(assets/[^"]+\.js)"')


def ui_figures(dist: Path) -> dict[str, int]:
    html = (dist / "index.html").read_text("utf-8")
    entries = _ENTRY.findall(html)
    if not entries:
        raise SystemExit(f"no entry script named in {dist / 'index.html'}")
    entry = sum((dist / e).stat().st_size for e in entries)
    total = sum(p.stat().st_size for p in (dist / "assets").glob("*.js"))
    return {"ui_entry_script_bytes": entry, "ui_all_scripts_bytes": total}


def backend_figures() -> dict[str, int]:
    code = "import sys, aios_backend.__main__, aios_backend.serving; print(len(sys.modules))"
    out = subprocess.run(  # noqa: S603 - this interpreter, fixed code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    return {"backend_startup_modules": int(out.stdout.strip().splitlines()[-1])}


def check(figures: dict[str, int], update: bool) -> int:
    budgets: dict[str, int] = json.loads(BUDGETS.read_text("utf-8")) if BUDGETS.exists() else {}
    failed = changed = False
    for name, value in figures.items():
        budget = budgets.get(name)
        if update or budget is None:
            budgets[name] = value
            changed = True
            print(f"{name}: {value} (budget set)")
            continue
        limit = int(budget * ALLOWED_GROWTH)
        state = "ok" if value <= limit else "OVER"
        print(f"{name}: {value} (budget {budget}, fails above {limit}) {state}")
        failed |= value > limit
    if changed:
        BUDGETS.write_text(json.dumps(budgets, indent=2, sort_keys=True) + "\n", "utf-8")
    if failed:
        print("Grew by more than 10%: make it smaller, or explain the growth and run --update.")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("what", choices=["ui", "backend"])
    p.add_argument("--dist", type=Path, default=ROOT / "apps" / "ui" / "dist")
    p.add_argument("--update", action="store_true")
    args = p.parse_args()
    figures = ui_figures(args.dist) if args.what == "ui" else backend_figures()
    return check(figures, args.update)


if __name__ == "__main__":
    sys.exit(main())
