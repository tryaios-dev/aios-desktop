# build/

Everything needed to turn the repository into an installable AIOS, for each build target
([ADR 0023](../docs/adr/0023-build-targets.md)). Output goes to `build/out/` (not committed).

| Path | What it is |
| --- | --- |
| `targets.json`, `targets.schema.json` | The build targets (OS plus architecture). `uv run python build/targets.py --list` |
| `targets.py`, `targets.mjs` | Read the targets, for Python tools and for Node (packaging config, update feed) |
| `package.py` | Packages one target: engines, backend, UI, installer, SBOM. `pnpm package` (this machine), `pnpm package:win` |
| `engines/build.py` | Builds llama-server or whisper-server from its pinned source: `uv run python build/engines/build.py llama [cpu] [vulkan]` |
| `engines/llama/`, `engines/whisper/` | Each engine's pinned source (`manifest.json`), patches and README |
| `backend/` | PyInstaller specs for the backend and the evidence writer (`pnpm build:backend`) |
| `sqlcipher/pin.json` | The SQLCipher build for each target |
| `icons/` | App icons and the script that makes them |
| `platforms/<os>/settings.py` | What the shared build tools need to know about an OS: engine CMake flags and shipped files, program suffix, and what the backend smoke test needs there (`targets.platform_settings`) |
| `platforms/windows/` | Windows only: its part of the packaging config (`electron-builder.mjs`), NSIS installer additions (`installer/`) and Authenticode signing (`signing/`) |
| `platforms/macos/` | macOS only: its part of the packaging config, the ad-hoc signature, entitlements and the verifier script |
| `platforms/linux/` | Linux only: its part of the packaging config, the `.deb`'s scripts, AppArmor profile and verifier script ([README](platforms/linux/README.md)) |

Platform-specific build files live only under `platforms/<os>/`; the shared tools never check the
OS (`tests/build/test_build_platforms.py`).
`apps/desktop/electron-builder.config.mjs` holds what every target ships and merges in
`platforms/<os>/electron-builder.mjs`. Every tool that depends on the
target takes `--target <id>` and defaults to this machine's target.
