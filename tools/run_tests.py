"""Run each Python test suite in its own folder (own conftest), spread over every core
(pytest-xdist). Extra args go to pytest; ``-n 0`` runs one test at a time."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = [
    # engine: skipped without a build
    (ROOT, ["packages/py", "tests/security", "tests/build", "tests/engine"]),
    (ROOT / "services" / "backend", []),
    (ROOT / "services" / "evidence-writer", []),
    (ROOT / "services" / "connector", []),
]

code = 0
for cwd, args in SUITES:
    command = [sys.executable, "-m", "pytest", "-n", "auto", *args, *sys.argv[1:]]
    code |= subprocess.call(command, cwd=cwd)
sys.exit(code)
