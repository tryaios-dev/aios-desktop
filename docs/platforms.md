# Platforms: Windows, and Linux after its security review

AIOS ships for **Windows 10 and 11**. The **Linux port** (Ubuntu Desktop 24.04 and 26.04 LTS,
x86_64, one `.deb`; AIOS for Linux Requirements v1.0 and ADR 0019) is written in all three layers
but stays `shipped = False` until the security review approves it (B14): until then the installed
app refuses to start on Linux. A **Flatpak** of the same files covers other Linux desktops (ADR 0022),
behind its own `shipped = False`. All code that depends on the operating system sits behind one
platform layer per language, so a port adds one file per layer and leaves the rest of the code
unchanged. Tests fail if OS-specific code appears outside these layers.

## The three layers

| Layer | Where | Implementations | What it decides |
| --- | --- | --- | --- |
| Python (backend) | `packages/py/aios-common/src/aios_common/platforms/` | `windows.py`, `linux.py`, `flatpak.py` (what the sandbox changes in `linux.py`) | Data folder (and making it private), the key store the app must use, reading the hardware, the installed models folder, how children are started and tied to the backend (program suffix, minimal environment, kill-on-close job or parent-death signal, orphan detection) |
| Electron main | `apps/desktop/src/main/platform/` | `windows.ts`, `linux.ts`, `flatpak.ts` | How the backend starts (program, environment, process group), stopping its process tree, whether the app checks for updates, the key store message |
| UI wording | `apps/ui/src/lib/platform.ts` | the `windows`, `linux` and `linux-flatpak` entries | Every OS word the screens show: key store name, folders, disk encryption, installer, how to update. Chosen from the platform id the bridge passes (`window.aios.platform`) |

All three use the same platform ids: `windows`, `linux`, `linux-flatpak`; `macos` later.

Each code layer also has a **development fallback** called `generic`, used on an OS with no
port (a developer's Mac). It lets the dev and test profiles, the CLI, `pnpm dev:desktop` and all
tests run there. CI on Ubuntu runs with the `linux` platform. A platform that is not shipped (the
fallback, and Linux before B14) never runs as the installed app:

- The Python desktop profile raises `UnsupportedPlatform` on it.
- The installed Electron app shows "This version of AIOS does not run on this operating system"
  and quits.

**The rule for everyone else:** never check the OS yourself. Ask the layer:

- Python: `aios_common.platforms.current()`
- Electron main: `currentPlatform()`
- UI: `platform` from `@/lib/platform`

## What the guards check

| Test | Fails when |
| --- | --- |
| `packages/py/aios-common/tests/test_platforms.py` | `winreg`, `windll`, `sys.platform`, `os.name`, `LOCALAPPDATA` or `XDG_` appear in backend or shared code outside `platforms/`; the Windows or Linux key store check is missing; the Linux rules B2 to B7 and B10 (folders, key store, hardware, environment, parent-death signal, orphans, models folder) |
| `apps/desktop/tests/unit/platform.test.ts` | `process.platform`, `.exe`, `SystemRoot`, `LOCALAPPDATA`, `taskkill`, `XDG_`, `DBUS_`, `setpriv`, `SIGKILL`, `process.kill(-`, `/opt/`, `/etc/` or a venv `bin/python` appear in `src/` outside `src/main/platform/` |
| `apps/ui/tests/platformWording.test.ts` | Windows or Linux wording (Credential Manager, `%LOCALAPPDATA%`, BitLocker, Setup.exe, "Windows user", login keyring, `~/.local/share`, LUKS, `.deb`, "Ubuntu 24.04", and so on) appears in `src/` outside `lib/platform.ts` (the browser simulation's sample data is allowed) |
| `tests/security/test_linux_package.py` | the `.deb` loses a rule: sandbox flags, AppArmor profile beyond `userns`, removal touching the data folder, a missing dependency, the verifier script; the Flatpak gains or loses a sandbox permission |

## What is the same on every OS

These need no change for a port:

- The API, the bridge contract, the database and its migrations.
- The Project Package, Recovery Package and Evidence Wire Format contracts.
- The screens.
- The model catalogue and the tier rule (`apps/models/hardware.py: recommended_tier`).

File paths are built with `pathlib` and `node:path`, never with hard-coded separators.

## Ubuntu (Linux) at a glance

| What | Where |
| --- | --- |
| Data | `$XDG_DATA_HOME/aios`, else `~/.local/share/aios` (mode 0700, umask 077) |
| Models | `models/` in the data folder (Windows: beside the program) |
| Operator file | `/etc/aios/operator.json` |
| Keys | the login keyring through Secret Service; no keyring, no start (exit code 5) |
| Children | started through `setpriv --pdeathsig KILL` from one long-lived thread |
| Program | `/opt/AIOS/aios`, backend in `/opt/AIOS/resources/backend/backend` |
| Package | `pnpm package:linux` -> `apps/desktop/release/aios_<version>_amd64.deb`, built on ubuntu-24.04 |
| Updates | none in the app; a newer `.deb` installed by hand |
| Tester guide | [pilot-guide/linux.md](pilot-guide/linux.md) |

The Flatpak (ADR 0022) is the same, except:

| What | Where |
| --- | --- |
| Data and models | `~/.var/app/com.tryaios.aios/data/aios` (Flatpak sets `XDG_DATA_HOME`) |
| Operator file | the computer's `/etc/aios/operator.json`, seen as `/run/host/etc/aios/operator.json` |
| Keys | the login keyring, under `AIOS (Flatpak)` so they never mix with a `.deb` beside it |
| Children | started through the runtime's Python, which sets the same parent-death signal |
| Network security | connections and listening ports show as "could not check" |
| Program | `/app/lib/com.tryaios.aios/aios`, inside the sandbox |
| Package | `pnpm package:flatpak` -> `apps/desktop/release/aios_<version>_x86_64.flatpak`; needs `flatpak`, `flatpak-builder` and Flathub |

## Adding another OS (checklist)

1. **Python:** add `platforms/<os>.py` implementing `Platform` (`linux.py` is the most recent example):
   - `data_dir`, `operator_dir`, `make_private_dir` and `secure_process` (folder and file permissions);
   - `hardware`;
   - `keyring_backend`: for example `keyring.backends.macOS.Keyring` (Linux: Secret Service);
   - `installed_models_dir`: where the installed app keeps models;
   - child processes: `exe_suffix`, `child_env` (minimal environment, IPC-32; `key_store=True` for the
     evidence writer), `start_child` and `kill_on_close_job` (children die with the backend, IPC-50;
     Windows uses a Job Object, Linux a parent-death signal), and `is_orphan_parent` (IPC-52).

   Register it in `_BY_SYS_PLATFORM` and `_BY_ID` in `platforms/__init__.py`. Keep `shipped = False` until step 7.
2. **Electron main:** add `src/main/platform/<os>.ts` implementing `DesktopPlatform`:
   - the packaged backend program, its minimal environment and whether it gets its own process group;
   - the dev Python path;
   - how to stop the process tree;
   - `updates` (whether the app checks its update feed) and the key store message.

   Register it in `BY_NODE_PLATFORM`.
3. **UI:** add an entry to `PLATFORM_TEXT` in `apps/ui/src/lib/platform.ts`. It is chosen at start-up from the id Electron main passes (`window.aios.platform`).
4. **Build:**
   - `build/llama/build.py` and `build/whisper/build.py`: the OS's compiler flags (both engines are built from the pinned source and patches on every OS).
   - `build/sqlcipher/pin.json`: the SQLCipher build for that OS, with `ships: true`.
   - `tools/release/sbom.py`: its target (`--target`, default the OS it runs on).
   - `build/pyinstaller/backend.spec`: the binary name.
   - `apps/desktop/electron-builder.yml`: a section for the OS, with its own `extraResources`.
   - Root `package.json`: a `package:<os>` script.
   - Signing and notarisation for that OS.
5. **CI:** run the `py-unit`, `ts-unit` and `e2e` jobs on that OS's runner. Add the engine builds, a packaging job and an install check, and a job in `release.yml`.
6. **Security review:** the key store, file permissions on the data folder, and the threat-model limits shown in Settings > About. Have them reviewed (CODEOWNERS covers all three layers).
7. Set `shipped = True` in both code layers. Update `UNSUPPORTED_MESSAGE` (`src/main/platform/index.ts`) and this page.
