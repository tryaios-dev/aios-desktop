# Platforms: one repository, every operating system

AIOS ships for **Windows 10 and 11**. The **Linux port** (Ubuntu Desktop 24.04 and 26.04 LTS,
x86_64, one `.deb`; AIOS for Linux Requirements v1.0 and [ADR 0019](adr/0019-linux-port.md)) is
written in every layer and waits for its security review (B14). **macOS** (Apple silicon) is being
ported from the same repository ([ADR 0024](adr/0024-build-targets.md)). Everything that depends
on the operating system lives in two kinds of place, and tests fail if it appears anywhere else:

- **Platform layers**, one per language, for the code that runs (ADR 0013).
- **Build targets** and `build/platforms/<os>/`, for how the app is built, packaged and signed.

## Build targets

A build target is an operating system plus an architecture. `build/targets.json` lists them; it is
the single source for the build tools, packaging, the update feed and CI.

| Target | Platform id | Engine variants | Package | Status |
| --- | --- | --- | --- | --- |
| `win-x64` | `windows` | `cpu`, `vulkan` | NSIS installer | shipped |
| `macos-arm64` | `macos` | `cpu`, `metal` | DMG | not shipped |
| `linux-x64` | `linux` | `cpu`, `vulkan` | `.deb` | not shipped (B14) |

`uv run python build/targets.py --list` shows them. Every tool that depends on the target takes
`--target <id>` and defaults to this machine's: `build/engines/build.py`, `build/package.py`,
`tools/release/sbom.py`, `tools/smoke_backend.py`, and the packaging config through `AIOS_TARGET`.
Only this machine's target can be built (no cross-builds).

The package of a target that does not ship yet refuses to start, and is never signed or released
(`package.yml`). With `"test_build": true` it starts as a **test build** instead: it carries
`build/platforms/test-build.txt` and says so at every start. The Python and Electron layers must
allow it as well (`allows_test_builds`, `allowsTestBuilds`), so the file alone changes nothing. macOS
does this; Linux does not, until its security review. CI runs `engines.yml` and `package.yml` once per target
from `ci.yml`. How the folders fit together: [build/README.md](../build/README.md).

## The three platform layers

| Layer | Where | One per OS | Shared | What it decides |
| --- | --- | --- | --- | --- |
| Python (backend) | `packages/py/aios-common/src/aios_common/platforms/` | `windows/`, `macos/`, `linux/` | `posix.py` (macOS and the fallback); also `nvml.py`, `smbios.py` | Data, operator and models folders (and making them private), the key store the app must use, the hardware, the GPU engine build, how children start and die with the backend (program suffix, minimal environment, kill-on-close job or parent-death signal, orphans) |
| Electron main | `apps/desktop/src/main/platform/` | `windows.ts`, `macos.ts`, `linux.ts` | `posix.ts` | How the backend starts (program, environment, process group) and how its process tree stops; whether the app checks for updates; the key store message; Electron's own folder, the menu and the microphone prompt; the platform id the UI gets |
| UI wording | `apps/ui/src/lib/platform/` | `windows.ts`, `macos.ts`, `linux.ts` | | Every OS word the screens show: key store, folders, disk encryption, installer, how to update, shortcuts, verifier command; the GPU build |

All three use the platform ids of `build/targets.json`: `windows`, `macos`, `linux`.

Each code layer also has a **development fallback** called `generic`, used on an OS with no
port. It lets the dev and test profiles, the CLI, `pnpm dev:desktop` and all tests run there. CI
on Ubuntu runs with the `linux` platform. A platform that is not shipped never runs as the
installed app, unless its package is a test build:

- The Python desktop profile raises `UnsupportedPlatform` on it.
- The installed Electron app shows "This version of AIOS does not run on this operating system"
  and quits, before it writes anything (B14).
- The UI keeps the Windows wording for an OS without its own.

**The rule for everyone else:** never check the OS yourself. Ask the layer:

- Python: `aios_common.platforms.current()`
- Electron main: `currentPlatform()`
- UI: `platform` from `@/lib/platform` (chosen before any screen module loads, from the id
  Electron main passes as `window.aios.platform`)

## What the guards check

| Test | Fails when |
| --- | --- |
| `packages/py/aios-common/tests/test_platforms.py` | `winreg`, `windll`, `sys.platform`, `os.name`, `LOCALAPPDATA`, `XDG_`, `darwin`, `Library/Application Support`, `/etc/aios` or `sysctl` appear in backend or shared code outside `platforms/`; a key store check is missing; the Linux rules B2 to B7 and B10 (folders, key store, hardware, environment, parent-death signal, orphans, models folder) |
| `apps/desktop/tests/unit/platform.test.ts` | `process.platform`, `.exe`, `SystemRoot`, `LOCALAPPDATA`, `taskkill`, `darwin`, `Contents/`, `/Library/`, `XDG_`, `DBUS_`, `setpriv`, `SIGKILL`, `process.kill(-`, `/opt/`, `/etc/` or a venv `bin/python` appear in `src/` outside `src/main/platform/` |
| `apps/ui/tests/platformWording.test.ts` | Windows, macOS or Linux wording (Credential Manager, `%LOCALAPPDATA%`, BitLocker, Keychain, FileVault, login keyring, `~/.local/share`, LUKS, `.deb`, Task Manager, System Monitor, the Command key sign, and so on) or shortcut labels appear in `src/` outside `lib/platform/` (the browser simulation's sample data is allowed) |
| `tests/build/test_targets.py`, `apps/desktop/tests/unit/targets.test.ts` | `build/targets.json` breaks its schema, or a target's `shipped` or GPU build disagrees with the Python or Electron layer, or a shipped target has no shipping SQLCipher pin |
| `tests/build/test_ci.py` | A shipped target is not built and packaged in CI, or a required check names a job that does not exist |
| `tests/security/test_linux_package.py` | the `.deb` loses a rule: sandbox flags, AppArmor profile beyond `userns`, removal touching the data folder, a missing dependency, the verifier script |

## What is the same on every OS

These need no change for a port:

- The API, the bridge contract, the database and its migrations.
- The Project Package, Recovery Package and Evidence Wire Format contracts.
- The screens.
- The model catalogue and the tier rule (`apps/models/hardware.py: recommended_tier`).

File paths are built with `pathlib` and `node:path`, never with hard-coded separators. The
model fit rule (`apps/models/fit.py`) is the same everywhere, with one input the platform sets:
on Apple silicon the graphics processor shares the system memory (`Platform.gpu_shares_memory`), so
card and system memory are one budget there.

## Ubuntu (Linux) at a glance

| What | Where |
| --- | --- |
| Data | `$XDG_DATA_HOME/aios`, else `~/.local/share/aios` (mode 0700, umask 077) |
| Models | `models/` in the data folder (Windows: beside the program) |
| Operator file | `/etc/aios/operator.json` |
| Keys | the login keyring through Secret Service; no keyring, no start (exit code 5) |
| Children | started through `setpriv --pdeathsig KILL` from one long-lived thread |
| Program | `/opt/AIOS/aios`, backend in `/opt/AIOS/resources/backend/backend` |
| Package | `pnpm package:linux` -> `apps/desktop/release/aios_<version>_amd64.deb`, built on ubuntu-24.04 (`build/platforms/linux/`) |
| Updates | none in the app; a newer `.deb` installed by hand |
| Tester guide | [pilot-guide/linux.md](pilot-guide/linux.md) |

macOS: [docs/development/macos.md](development/macos.md).

## Adding another OS (checklist)

1. **Build target:** add an entry per architecture (`<os>-<arch>`) to `build/targets.json`, with
   `shipped: false`, and `test_build: true` if testers may start it before it ships (then also
   `allows_test_builds` and `allowsTestBuilds` in steps 2 and 3).
2. **Python:** add `platforms/<os>/` implementing `Platform` (on `PosixPlatform` for a POSIX
   system; `linux/` and `macos/` are the most recent examples):
   - `data_dir`, `operator_dir`, `make_private_dir` and `secure_process` (folder and file
     permissions), and `installed_models_dir` (default: the data folder);
   - `hardware`, and `gpu_shares_memory` where the graphics processor shares the system memory;
   - `keyring_backend`: for example `keyring.backends.macOS.Keyring` (Linux: Secret Service);
   - `gpu_build`: the engine build for the graphics card, as in `build/targets.json`;
   - child processes: `exe_suffix`, `child_env` (minimal environment, IPC-32; `key_store=True`
     for the evidence writer), `start_child` and `kill_on_close_job` (children die with the
     backend, IPC-50; Windows uses a Job Object, Linux a parent-death signal), and
     `is_orphan_parent` (IPC-52);
   - `network_reader` (Network security, ADR 0018): the base reads connections and listening ports;
     the firewall and shared folders are "Could not check" until the OS reads them too
     (Windows: `platforms/windows/network.py`);
   - `network_logs` (Network security v2, administrator mode, ADR 0020 and 0021): the base reads no
     log, so the skill offers no administrator mode there (Windows: `platforms/windows/network_logs.py`).

   Register it in `_BY_SYS_PLATFORM` and `_BY_ID` in `platforms/__init__.py`.
3. **Electron main:** add `src/main/platform/<os>.ts` implementing `DesktopPlatform`:
   - the packaged backend program, its minimal environment and whether it gets its own process group;
   - the dev Python path;
   - how to stop the process tree (POSIX: spawn `detached`; `stopProcessGroup` in `posix.ts`
     stops it gently);
   - `updates` (whether the app checks its update feed) and the key store message;
   - Electron's own folder, the application menu and the microphone prompt.

   Register it in `BY_NODE_PLATFORM`.
4. **UI:** add `apps/ui/src/lib/platform/<os>.ts` (the OS's `PlatformText`, with `manualUpdate`
   where the app does not update itself) and register it in `PLATFORM_TEXT`. The browser preview
   shows it with `?platform=<id>`.
5. **Build:**
   - `build/platforms/<os>/settings.py`: the OS's engine CMake flags and shipped files, its
     program suffix and, for a test build, where the packaged app's resources are
     (`PACKAGED_RESOURCES`) and a throw-away key store (`smoke_session`), so CI starts it and has it
     sign its activity log (`tools/smoke_backend.py --packaged`). The shared tools load it
     and never check the OS; a new GPU variant goes in `build/engines/build.py`;
   - `build/sqlcipher/pin.json` (with `services/backend/pyproject.toml` and `uv.lock`): the
     SQLCipher build for each target; `ships: true` and its `cipher_version` before it ships;
   - `build/platforms/<os>/electron-builder.mjs`: installer, icons, the OS's own resources and
     package scripts, merged by `apps/desktop/electron-builder.config.mjs`;
   - root `package.json`: a `package:<os>` script.
6. **CI:** add the target's `engines` and `package` jobs to `ci.yml`, an install check where the
   package can be installed in a container (`deb-install`), and its runner to the `py-unit`,
   `ts-unit` and `e2e` matrices (named releases, never `*-latest`). Where its runners are scarce,
   give it a workflow of its own instead, as `macos.yml` does: one job for those suites, and on
   pull requests only with a label (`ci:macos`). Add the OS to the `cross-os` jobs too, so a backup
   and a Project Package made there open on every other OS and the reverse
   (`tests/test_cross_os.py`). Signing and publishing go in `release.yml`, through `package.yml`.
7. **Security review:** the key store, file permissions on the data folder, and the threat-model
   limits shown in Settings > About (CODEOWNERS covers all three layers and `build/`).
8. **Ship:** set `shipped = True` in both code layers and in `build/targets.json` (tests check
   they agree; `test_build` goes to `false`), add the target's checks to `tools/github/main-ruleset.json`, and update
   `UNSUPPORTED_MESSAGE` (`src/main/platform/index.ts`) and this page.

Setting up a development machine: [docs/development/](development/) (Windows, Linux, macOS).
