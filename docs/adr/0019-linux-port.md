# ADR 0019 — AIOS for Ubuntu: the Linux platform and its .deb

**Status:** proposed, awaiting the security review (B13) · **Date:** 2026-12-08

**Context.** The Linux requirements (AIOS for Linux Requirements v1.0) ask for the first Linux
build: the same app and the same rules as on Windows, installed from one package on Ubuntu Desktop
24.04 and 26.04 LTS, x86_64. ADR 0013 put everything OS-specific behind three platform layers, so
the port is one implementation per layer, the engine and package builds, and the Linux wording of
the process contract. Nothing in the rules is new: they are the Windows rules stated for Linux.

**Decision.**

- **Platform layers.** `aios_common/platforms/linux.py`, `apps/desktop/src/main/platform/linux.ts`
  and the `linux` entry of `PLATFORM_TEXT`, all with the id `linux`. CI on Ubuntu now runs with the
  linux platform, not the `generic` fallback (T14). The UI takes its wording from the platform id
  Electron main passes to the preload (`--aios-platform=<id>`, `window.aios.platform`).
- **Folders (B2, R4).** Data in `$XDG_DATA_HOME/aios`, else `~/.local/share/aios`, created with
  mode 0700 and forced back to 0700 at every start; the backend runs with umask 077, which its
  children inherit. The operator file is `/etc/aios/operator.json`. Models live in the data folder
  (`models/`, offline package in `models/offline/`), because `/opt/AIOS` is not the user's to write
  (B10); Windows keeps its folder beside the program.
- **Key store (B3, R2, R3).** keyring's Secret Service backend
  (`keyring.backends.SecretService.Keyring`), reached over the session bus: the only variable that
  carries the bus address is `DBUS_SESSION_BUS_ADDRESS`, passed to the backend and to the evidence
  writer, never to an engine. At start the backend checks the key store once by looking up an entry
  that does not exist: a locked login keyring shows Ubuntu's unlock prompt there. Any other backend,
  a keyring that stays locked or no Secret Service at all ends the backend with exit code 5 before
  settings load, so nothing is written. Electron shows "AIOS keeps its keys in your login keyring…"
  with Retry. There is no fallback store. The same check runs on Windows; it reads nothing new there.
  Electron main does not log this failure, and makes the log folder (0700) only with its first line,
  so AIOS's data folder does not appear either. Chromium's own profile folder is separate and does.
- **Environments (B5, B8, R7).** Electron main gives the backend `HOME`, `XDG_DATA_HOME` (when
  set), `DBUS_SESSION_BUS_ADDRESS`, and `HTTPS_PROXY` / `NO_PROXY` (when set, from either spelling).
  Each engine gets `PATH` and `LD_LIBRARY_PATH` (its own folder) and `HOME`, `XDG_CONFIG_HOME`,
  `XDG_CACHE_HOME`, `TMPDIR` (its private temporary folder). The evidence writer gets the same list
  plus the session bus address. No `LLAMA_*`, proxy or person's home ever reaches an engine.
- **Children end with the backend (B6, R8).** Linux has no Job Object. Every child is started
  through `/usr/bin/setpriv --pdeathsig KILL --`, which sets `PR_SET_PDEATHSIG` and then replaces
  itself with the program (same PID), so the kernel sends SIGKILL when the backend ends, however it
  ends. The signal follows the *thread* that started the child, so all children start from one
  executor thread that lives as long as the backend. `preexec_fn` is not used: it is not safe in a
  process with threads. An orderly shutdown still stops each child first (the job's `close()`).
  `setpriv` is part of util-linux, which the package depends on.
- **Left-over engines (B7, R8).** An orphan is adopted by PID 1 or, in a desktop session, by the
  user's `systemd` (a child subreaper). The start-up clean-up treats an engine as left over when its
  parent is gone, is PID 1, or is a process named `systemd`/`init` running as the same user.
- **Electron main (B8).** The installed backend is `resources/backend/backend`, started in its own
  process group (`detached`); stopping it sends SIGKILL to the group, as `taskkill /T /F` does on
  Windows. There is no update check on Linux and the update feed is never contacted (P6, R10):
  Settings says how to install a newer `.deb` by hand. The backend still fetches the price list for
  cloud AI models from the same host, as on Windows; Settings › Privacy says so.
- **Encrypted store (B11, R11).** `sqlcipher3==0.6.4` with SQLCipher 4.19.0 community on Linux too:
  its manylinux_2_28 x86_64 wheel, the same release Windows ships (ADR 0015 updated).
- **Engines (B12, R11).** llama-server and whisper-server, CPU and Vulkan, built from the pinned
  source and patches with the run-time CPU selection Windows uses (`GGML_BACKEND_DL`,
  `GGML_CPU_ALL_VARIANTS`), against the same pinned Vulkan SDK. Libraries carry no version suffix
  and are found next to the program (`$ORIGIN`).
- **Package (P1 to P4, P7, P9).** One `.deb` named `aios` from electron-builder, installed into
  `/opt/AIOS`, with a launcher entry and `aios` on `PATH`. It declares every dependency, the Vulkan
  loader and util-linux included, using the 24.04 package names with the old names as alternatives
  (`libgtk-3-0t64 | libgtk-3-0`), so one `apt` command works on 24.04 and 26.04. It is built only on
  the pinned `ubuntu-24.04` runner, so its programs need nothing newer than 24.04's glibc
  (`libc6 (>= 2.39)`). CI installs it in clean `ubuntu:24.04` and `ubuntu:26.04` containers and
  checks that every bundled program finds its libraries, then removes it and checks the data
  folder is untouched.
- **Sandbox (P3, R9).** Ubuntu 24.04 and later restrict unprivileged user namespaces with AppArmor,
  which Chromium's sandbox needs. electron-builder 25's install script does not handle that, so the
  package has its own: it installs an AppArmor profile for `/opt/AIOS/aios` only, which is
  `unconfined` and adds `userns` (the form Ubuntu uses for other Chromium programs), and it also sets
  `chrome-sandbox` to root 4755 for systems where user namespaces are not available at all. No
  `--no-sandbox`, no system-wide setting is changed, and removal takes the profile away again.
- **OpenSSL from the system.** The backend and the evidence writer leave `libssl.so.3` and
  `libcrypto.so.3` out of their bundles, and the `.deb` depends on `libssl3t64 | libssl3`. Python's
  HTTPS and hashing then use the OpenSSL that Ubuntu patches through apt (3.0 on 24.04, 3.5 on
  26.04). Reasons: AIOS has no update check on Linux (P6), so a bundled copy would get security
  fixes only when the person installs a newer `.deb`; the backend uses it for all its internet
  traffic (web search, cloud models, downloads); and the package already relies on system
  libraries such as `libnss3`. The modules need only OpenSSL's 3.0.0 symbols, so a build on 24.04
  loads both releases' OpenSSL; CI checks that the package carries no OpenSSL of its own and that
  the modules load the system's. Windows has no system OpenSSL and keeps its own. SQLCipher and
  `cryptography` still carry their own crypto inside their wheels (database encryption, Recovery
  Package, evidence signing) on both OSes, so their versions are bumped when OpenSSL publishes a
  fix that concerns them.
- **Signature (P5).** Each release publishes the `.deb`, a `.sha256` file and a detached
  ASCII-armoured GPG signature from `release.yml`; the key comes from repository secrets and the job
  fails without it. The Linux key needs no certificate authority.
- **Shipped last (B14).** Both code layers keep `shipped = False` on Linux until the security
  reviewer approves this ADR and the Linux rules in the process contract. Until then the installed
  app refuses to start on Linux, and no Linux package leaves the team.

**For the security reviewer.**
- The AppArmor profile grants user namespaces to one program path. It is what lets the Chromium
  sandbox start; check that it is acceptable for the pilot and that the profile has no other rule.
- The setuid `chrome-sandbox` fallback is root-owned and only used where user namespaces are off.
- `DBUS_SESSION_BUS_ADDRESS` lets the backend and the writer reach every Secret Service item of
  the user, as Credential Manager does on Windows. Engines never get it.
- The orphan rule matches `systemd`/`init` by name and user; an engine adopted by another subreaper
  (seen under WSL) is not cleaned up at start. On Ubuntu Desktop the adopter is the user's systemd.

**Consequences.**
- HTTPS behaves like the rest of the system on each release (OpenSSL 3.0 on 24.04, 3.5 on
  26.04), so a server that only one of them accepts would show up as a difference between the two.
- Windows behaves as before: its folder rules, environment, Job Object and models folder are
  unchanged; the new platform hooks default to the old behaviour.
- A third OS follows the same checklist (`docs/platforms.md`).
- Other distributions get a Flatpak beside the `.deb` ([ADR 0022](0022-flatpak.md)).
- Not in this release: ARM, verified in-app updates on
  Linux, the Linux reader for the Network security skill, and OS isolation of workers (Phase 1b).
