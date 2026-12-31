"""Package AIOS for one build target (ADR 0024): engines, backend, UI, installer, SBOM.

    uv run python build/package.py [--target win-x64] [--skip-engines]
    pnpm package            # this machine's target
    pnpm package:win        # = --target win-x64

Steps, in order:
1. every engine variant of the target (build/engines/build.py), unless --skip-engines (CI
   downloads the engines it built in earlier jobs into build/out/ first);
2. the backend and the evidence writer (pnpm build:backend: PyInstaller, build/backend/), and
   the Desktop Connector where the OS settings say so (pnpm build:connector, ADR 0023);
3. the TypeScript packages (turbo run build);
4. the installer (electron-builder, apps/desktop/electron-builder.config.mjs, with AIOS_TARGET);
5. the SBOM (tools/release/sbom.py --target).

Only this machine's target can be packaged. Signing is not done here: the release workflow
signs between these steps.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "build"))
import targets  # noqa: E402  # build/targets.py, loaded by path

ENGINES = ("llama", "whisper")


def run(*cmd: str, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    # pnpm is a .cmd script on Windows, which needs its full path to start without a shell.
    program = shutil.which(cmd[0]) or cmd[0]
    subprocess.run([program, *cmd[1:]], cwd=ROOT, check=True, env=env)


def steps(target: targets.Target, skip_engines: bool) -> list[tuple[list[str], dict[str, str]]]:
    """The commands that package ``target``, with any extra environment for each."""
    python = sys.executable
    commands: list[tuple[list[str], dict[str, str]]] = []
    if not skip_engines:
        for engine in ENGINES:
            build = ["build/engines/build.py", engine, *target.engines.variants]
            commands.append(([python, *build, "--target", target.id], {}))
    commands.append((["pnpm", "build:backend"], {}))  # PyInstaller, build/backend/*.spec
    if targets.platform_settings(target).PHONE_CONNECTOR:  # phone access (ADR 0023)
        commands.append((["pnpm", "build:connector"], {}))
    commands.append((["pnpm", "build"], {}))
    commands.append((["pnpm", "--filter", "@aios/desktop", "package"], {"AIOS_TARGET": target.id}))
    commands.append(([python, "tools/release/sbom.py", "--target", target.id], {}))
    return commands


def main() -> int:
    parser = argparse.ArgumentParser(description="Package AIOS for one build target.")
    parser.add_argument(
        "--target", help="target id from build/targets.json (default: this machine)"
    )
    parser.add_argument(
        "--skip-engines", action="store_true", help="use the engines already in build/out/"
    )
    args = parser.parse_args()
    target = targets.by_id(args.target) if args.target else targets.host_target()
    if target.py != sys.platform:
        raise SystemExit(f"{target.id} is packaged on {target.py}, not here ({sys.platform})")
    if not target.shipped:
        print(f"note: {target.id} is not a shipped target; the result is for testing only")
    for cmd, extra in steps(target, args.skip_engines):
        run(*cmd, env={**os.environ, **extra} if extra else None)
    print(f"packaged {target.id}: apps/desktop/release/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
