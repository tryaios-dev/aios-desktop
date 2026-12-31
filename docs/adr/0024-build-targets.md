# ADR 0024 — Build targets: one repository for every operating system

**Status:** proposed · **Date:** 2026-12-07 · **Amends:** [ADR 0013](0013-platform-layer.md)

**Context.** AIOS ships for Windows, and each other OS was expected to live in its own
repository. ADR 0013 already moved all OS-specific runtime code behind three platform layers
(Python, Electron main, UI wording) with guard tests, so the feature code, the contracts, the
database and its migrations are the same on every OS. A repository per OS would copy all of it:

- every security fix (keystore, handshake, gateway, evidence writer) would land and be reviewed
  once per repository;
- the frozen contracts (Evidence Wire Format, Project and Recovery Packages, Process and IPC)
  would drift, so an export made on one OS could stop opening on another;
- each repository would need the same Alembic history for `chats.db`.

The build has no such structure yet: `sys.platform` checks in two engine build scripts, a fixed OS
in the SBOM tool, one packaging file for Windows and Linux together, and separate CI and release
jobs for each. The engine accelerator is also fixed to `cpu | vulkan` in the local API, and the fit
rule assumes a graphics card with its own memory.

The Linux port (ADR 0019) is written and waits for its security review. macOS on Apple silicon is
next, and is what this ADR prepares for.

**Decision.**
- **One repository builds every OS.** Platform-specific code lives only in the platform layers
  (ADR 0013) and in `build/platforms/<os>/`. Nothing else names an OS.
- **A build target is an OS plus an architecture.** `build/targets.json` lists them and is the
  single source of truth for build scripts, the SBOM, packaging, update feeds and the CI matrix.
  Every build tool takes `--target <id>` and defaults to the host. The first targets are:

  | Target | Platform id | Engine variants | Status |
  | --- | --- | --- | --- |
  | `win-x64` | `windows` | `cpu`, `vulkan` | shipped |
  | `macos-arm64` | `macos` | `cpu`, `metal` | not shipped |
  | `linux-x64` | `linux` | `cpu`, `vulkan` | not shipped |

  A test checks that `shipped` in `targets.json`, in the Python `Platform` and in the Electron
  `DesktopPlatform` agree.
- **Build inputs are keyed by target, not by `sys.platform`:** the SQLCipher pin, the engine
  variants, the electron-builder configuration and the update feed name.
- **Build tree layout:**

  ```text
  build/
    targets.json, targets.schema.json, targets.py   target registry and loader
    package.py                                      one packaging entrypoint per target
    engines/build.py                                llama-server and whisper-server, one script
    engines/{llama,whisper}/                        manifest.json, patches/, README.md
    backend/                                        PyInstaller specs
    sqlcipher/pin.json                              keyed by target
    icons/
    platforms/{windows,macos,linux}/                electron-builder part, installer, signing
  ```

- **Engine accelerator.** `metal` is added next to `cpu` and `vulkan` wherever the engine build is
  named: the API schemas, `openapi.json`, fit calibration, voice and the UI. This is an additive
  change and is made before `contracts/local-api` is frozen. Each platform names its GPU build
  (`Platform.gpu_build`); the engine manager stops assuming `vulkan`.
- **Unified memory.** Where the platform says every graphics device shares the system memory
  (`Platform.gpu_shares_memory`, Apple silicon), the fit rule treats card and system memory as one
  budget. It is a fact about the OS and chip, so it is not stored in `chats.db` (no migration).
- **CI** runs one reusable workflow per target (engines, engine tests, backend build and smoke
  test, packaging). Lint, unit and end-to-end jobs run on every target's OS. A target joins the
  required checks when it ships.
- **Test builds.** The package of an OS that does not ship refuses to start. A target may opt out
  (`test_build` in `build/targets.json`): its package then starts, and says it is a test build at
  every start. macOS does, so testers can use it; Linux does not, until its security review (B14).
  The code decides this too, not only the package: Electron main and the backend accept the mark
  only where their platform allows test builds (`allowsTestBuilds`, `allows_test_builds`).
  A target that does not ship is never signed or released.
- **Windows does not change.** The installer holds the same files as before; five scripts moved
  into `platforms/windows/`. The engines are built with the same flags. The API gains the value
  `metal` and the field `unified_memory`.

**Postponed decisions.** Each one has a gate it must be settled before.

| # | Decision | Until then | Gate |
| --- | --- | --- | --- |
| D1 | IPC-50 on macOS and Linux: children die with a hard-killed backend (Windows uses a Job Object) | **Linux: resolved by the Linux port (ADR 0019, 2026-12-21):** every child is started through `setpriv --pdeathsig KILL`. **macOS: postponed (2026-12-08).** Graceful stop works; orphans are ended at the next start (IPC-52); the spec marks it pending | `shipped` on macOS |
| D2 | Apple Developer ID signing and notarisation | **No Developer ID for now (2026-12-08):** macOS builds are test builds while AIOS is developed, signed ad hoc only (no Apple account needed; it keeps macOS from calling a downloaded build damaged); no auto-update on macOS; the Keychain asks for the password after each new build | Any macOS build outside the team |
| D3 | Linux package formats (AppImage, deb, rpm) | **Resolved by the Linux port (ADR 0019, 2026-12-21):** one `.deb` for Ubuntu 24.04 and 26.04, built on `ubuntu-24.04` and installed on both in CI (`build/platforms/linux/`) | Linux packaging |
| D4 | AC-22 (remove data on uninstall) and the offline model package next to the installer, on DMG and Linux | **Postponed (2026-12-08).** Not offered there; documented gap | `shipped` on macOS or Linux; spec owner |
| D5 | Linux without a Secret Service | **Resolved by the Linux port (ADR 0019, 2026-12-21):** no keyring, no start; AIOS says why and writes nothing (R3, exit code 5) | Linux security review |
| D6 | SQLCipher on macOS: wheel or built from source | **Resolved 2026-12-08:** the same `sqlcipher3` 0.6.4 wheel (SQLCipher 4.19.0 community) on every target; ADR 0015 amended | macOS development set-up |
| D7 | Minimum macOS version | **Resolved 2026-12-08: macOS 15 (Sequoia) on Apple silicon**, below | macOS packaging |
| D8 | Metal's cache type and step size | q8_0 (`-ctk`/`-ctv`), taken over from Vulkan and not measured on Metal; steps (`-b`/`-ub`) stay at 512, because the bigger ones save a copy to the card that shared memory does not make. To settle it: `llama-bench` on an Apple silicon Mac, f16 against q8_0 and steps of 512, 2048 and 4096, with `-p 4096 -n 128` | `shipped` on macOS |

**D7, minimum macOS version: macOS 15 (Sequoia), Apple silicon only.**
- Hardware does not set the floor. Every Apple silicon Mac (M1, 2020, and later) can install current
  macOS for free, and how well AIOS runs depends on the chip and its memory, which the model fit
  rule already judges (8 GB minimum, unified memory). The same Mac runs AIOS no better on 13 than
  on 15.
- Security does. Apple patches roughly the current macOS and the two before it: in December 2026
  that is 27, 26 and 15; Sonoma (14) is at or past the end of its security updates. An app that
  keeps its database key in the Keychain should not start on an unpatched OS.
- Reach: about 84% of observed Macs already run 15 or 26 (Homebrew analytics, September 2026:
  Tahoe 61%, Sequoia 22%, Sonoma 8%, Ventura 2%); the rest can upgrade.
- Effort: CI tests exactly the minimum (`macos-15` runner), and the engines target it
  (`CMAKE_OSX_DEPLOYMENT_TARGET`). Electron 33 needs macOS 11 and llama.cpp's Metal backend 13.3,
  so 15 is above both.
- Revisit about once a year, when Apple stops patching the oldest supported version.

**Consequences.**
- Adding an OS means one file per platform layer, one entry in `targets.json` and one folder in
  `build/platforms/`. `docs/platforms.md` is rewritten as that checklist.
- File moves under `build/` change paths in CI, `package.json`, CODEOWNERS and the docs. Each
  move lands in one pull request together with every reference to it.
- CI check names change, so `tools/github/main-ruleset.json` is updated in the same pull request.
- GitHub's macOS runners are scarce, so macOS has a CI workflow of its own (`macos.yml`): on `main`,
  nightly, and on pull requests labelled `ci:macos`. It is not a required check until macOS ships.
- ADR 0013 still holds for the runtime. Its build bullet ("build inputs are keyed by platform") is
  replaced by this ADR.
