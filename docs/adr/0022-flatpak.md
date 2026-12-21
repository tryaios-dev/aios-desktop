# ADR 0022 — AIOS as a Flatpak, beside the .deb

**Status:** proposed, awaiting its security review · **Date:** 2026-12-21

**Context.** ADR 0019 ships Linux as one `.deb` for Ubuntu 24.04 and 26.04. People on Fedora, Debian,
Arch, openSUSE and other desktops cannot install it. A Flatpak runs on all of them from one file,
and puts AIOS in a sandbox the `.deb` does not have.

**Decision.** Both packages, from the same files. The Flatpak is a second electron-builder target;
the engines, backend, evidence writer and verifier are the ones built for the `.deb`. The `.deb`
does not change.

- **Package.** One bundle, `aios_<version>_x86_64.flatpak`, id `com.tryaios.aios`, branch `stable`.
  Runtime `org.freedesktop.Platform` 26.08, which comes from Flathub and gets its security fixes
  there, OpenSSL included (the reason ADR 0019 leaves OpenSSL out of the package). The programs
  are built on Ubuntu 24.04 (glibc 2.39); the runtime has 2.44. Not published on Flathub itself.
- **Platform layers.** Each layer has a variant of `linux` with the id `linux-flatpak`, chosen when
  `/.flatpak-info` exists: `platforms/flatpak.py`, `platform/flatpak.ts` and the `FLATPAK` entry of
  `PLATFORM_TEXT`. It holds only what the sandbox changes, listed here; everything else is ADR 0019.
- **Permissions.** Exactly these, checked by `tests/security/test_linux_package.py`:

  | Permission | For |
  | --- | --- |
  | `--socket=x11`, `--share=ipc` | the window, as in the `.deb` |
  | `--device=dri` | the graphics card (Vulkan) |
  | `--socket=pulseaudio` | the microphone |
  | `--share=network` | downloads, linked AI models, and loopback between AIOS's own programs |
  | `--talk-name=org.freedesktop.secrets` | the login keyring |
  | `--filesystem=host-etc:ro` | `/etc/aios/operator.json` |

  No home folder: files are opened and saved through the system's own dialogs (portals), which
  give AIOS only what the person picked.
- **Chromium sandbox (R9).** On, through zypak from `org.electronjs.Electron2.BaseApp`: Chromium's
  processes get their own Flatpak sandbox. No AppArmor profile and no setuid helper are needed.
- **Children end with the backend (IPC-50).** The runtime has no `setpriv`. Its Python makes the same
  `prctl(PR_SET_PDEATHSIG, SIGKILL)` call and then becomes the program (same PID); if the call fails,
  the program does not start. The one long-lived starter thread is the same. The sandbox has its own
  process numbers, so when AIOS ends, the kernel also ends everything left in it.
- **OpenSSL configuration.** The backend starts with `OPENSSL_CONF=/dev/null`. The runtime's
  configuration loads a PKCS#11 engine that AIOS does not use, into the process that holds the keys.
  A backend built with uv's own Python (a local build) crashes on it at start; the one CI builds with
  Ubuntu's Python does not. HTTPS is the same with and without the setting: TLS 1.2 and 1.3 only,
  with the runtime's certificates. All of this was checked in the sandbox.
- **Keys (R2).** Stored under the name `AIOS (Flatpak)`, not `AIOS`. The Flatpak has its own data
  folder, so one person can have both packages, each with its own database. With a shared name,
  restoring a backup in one would replace the keys of the other and lock its database for good.
- **Organisation's rules (G-06).** Read from the computer's `/etc/aios/operator.json`, which the sandbox
  shows under `/run/host/etc`. Without this permission the Flatpak would ignore the company
  server and the locked masking choices without a word.
- **Network security skill.** The sandbox hides which program a connection belongs to. AIOS reports
  the connections and listening ports as "could not check" (R6) and never as "nothing to report".
- **Updates.** As in the `.deb`: none in the app (P6). A newer bundle is installed over the old one.
- **Shipped last.** Its own `shipped = False` in both code layers, so approving the `.deb` does not
  release the Flatpak.

**For the security reviewer.**
- `--filesystem=host-etc:ro` shows AIOS all of `/etc` that the person can read, as the `.deb` sees it.
  Flatpak does not allow a permission for `/etc/aios` alone. The alternative is a Flatpak that
  ignores the operator file, which is worse for an organisation that relies on it.
- `--talk-name=org.freedesktop.secrets` reaches every entry in the person's login keyring, like the
  `.deb` (ADR 0019) and like every Flatpak that uses it. Another program with that permission can
  read AIOS's keys.
- `--socket=x11` lets AIOS see the input of other X11 windows. The `.deb` has the same reach. Wayland
  only would remove it, and needs the window tested on Wayland first.
- The runtime is not pinned to a commit: Flathub moves the 26.08 branch with its fixes. The bundle is
  signed by us, the runtime by Flathub.

**Consequences.**
- A `.deb` user who moves to the Flatpak does not find the old data there; the way over is a backup
  and restore with the recovery key.
- A file or folder picked in a dialog shows as `/run/user/<uid>/doc/…`, the portal's name for it.
- `flatpak uninstall --delete-data` deletes the data folder. Without that option it stays (P7).
- Runtime 26.08 gets fixes for about two years; moving to the next is one line in
  `electron-builder.yml`.
- Not in this decision: publishing on Flathub (it builds from source and has its own review), ARM.
