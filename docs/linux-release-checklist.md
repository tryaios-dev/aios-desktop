# Linux release checklist (Ubuntu .deb and Flatpak)

What the maintainers do, in order, to release AIOS for Ubuntu 24.04 and 26.04 (AIOS for Linux
Requirements v1.0, the "requirements" below). The code is written: the Linux platform layers, the
`.deb`, CI and the release job (ADR 0019). The installed package does **not** start on Linux yet:
`shipped = False` until the security review (B14). Nothing below is done by CI on its own.

**Status on 2026-12-10:** CI green on every job, including the Linux engines (CPU and Vulkan), the
package and its install check on clean `ubuntu:24.04` and `ubuntu:26.04` (fork run on `8695abb`).
The T lines on real machines have not started. A green CI run alone does not accept the Linux build.

The order matters: decisions → repository set-up → security review → test machines → switch on →
release. No Linux package leaves the team before the security review.

## 1. Decisions (management)

| # | Decision | Needed for | Where it ends up |
| --- | --- | --- | --- |
| 1.1 | **Who holds the GPG signing key** (P5: "Management names the key holder") | Signing every `.deb` | The key holder creates the key (step 2.2) |
| 1.2 | **Legal entity name and a contact address** for the package's Maintainer and Vendor fields. Same entity as Windows' `publisherName` (A-01, `docs/signing/A-01-validation.md`) | The `.deb` metadata, shown by `apt show aios` | `apps/desktop/electron-builder.yml`, step 3.1 |
| 1.3 | **Where the package is downloaded from**, and the page that publishes the public key and its fingerprint (P5, P6) | The tester guide and the update text in Settings | Steps 3.2, 3.3 |
| 1.4 | **Whether the Linux package jobs block every merge** (`package-linux`, `deb-install` on 24.04 and 26.04). Recommended: yes, so a broken package cannot merge during the review. The cost is CI time on every PR | The ruleset, step 2.1 | `tools/github/main-ruleset.json` |
| 1.5 | **Whether the requirements PDF goes into the repository.** ADR 0019 and `docs/platforms.md` cite it by name, and a reviewer needs it | The review | `docs/` |

## 2. Repository set-up (a repository admin)

### 2.1 Required checks in the `protect-main` ruleset

Required checks match by exact name, and a required name that is never reported blocks every PR
("Expected — Waiting for status to be reported"). The Linux work renames one check, and the CI
change that names the supported Ubuntu releases renames three. Both are in the Linux PR.

| Remove | Add | Why |
| --- | --- | --- |
| `backend-linux-build` | — | `package-linux` builds and smoke-tests the backend, so the job is gone |
| `llama-linux` | `llama-linux (cpu)`, `llama-linux (vulkan)` | The job is now a CPU/Vulkan matrix (both ship in the `.deb`). **Without this the Linux PR cannot merge.** |
| — | `whisper-linux (cpu)`, `whisper-linux (vulkan)`, `whisper-windows (cpu)`, `whisper-windows (vulkan)` | The package jobs need them. If one fails, those jobs are skipped, and GitHub counts a skipped check as passed |
| `py-unit (ubuntu-latest)` | `py-unit (ubuntu-24.04)`, `py-unit (ubuntu-26.04)` | The supported releases are named, so the tests do not move to 28.04 when `ubuntu-latest` does |
| `ts-unit (ubuntu-latest)` | `ts-unit (ubuntu-24.04)`, `ts-unit (ubuntu-26.04)` | Same |
| `e2e (ubuntu-latest)` | `e2e (ubuntu-24.04)`, `e2e (ubuntu-26.04)` | Same |
| — | `package-linux`, `deb-install (ubuntu:24.04)`, `deb-install (ubuntu:26.04)` | Decision 1.4: a broken package or install cannot merge |

How: Settings → Rules → Rulesets → `protect-main` → *Require status checks to pass*, or
`powershell -File tools/github/apply-main-ruleset.ps1` as an admin. The script **replaces the whole
ruleset** with `tools/github/main-ruleset.json`: compare the live ruleset with the file before
using it. When: just before merging the PR that renames the checks. Other open PRs pick up the new
names when they merge `main`, which the ruleset already requires.

### 2.2 The GPG signing key (key holder from 1.1)

1. On a trusted machine: `gpg --full-generate-key`. Use ed25519 or RSA 4096, the legal entity's
   name and address from 1.2, and a strong passphrase.
2. Make a revocation certificate (`gpg --gen-revoke <fingerprint>`) and keep it offline with a
   backup of the secret key.
3. Repository secrets (Settings → Secrets and variables → Actions):
   - `AIOS_GPG_PRIVATE_KEY`: the output of `gpg --armor --export-secret-keys <fingerprint>`
   - `AIOS_GPG_PASSPHRASE`: its passphrase

   Without them `release-linux` stops at its first step ("Fail early without the signing key"),
   so an unsigned package cannot be released by accident.
4. Publish the public key (`gpg --armor --export <fingerprint>`) and its full fingerprint on the
   page from 1.3.

### 2.3 The Linux release switch

`release.yml` skips `release-linux` unless the repository **variable** `AIOS_LINUX_RELEASE` is
`true` (Settings → Secrets and variables → Actions → *Variables*), so Windows releases stay green
while Linux is not set up.

Turn it on once 2.2 and 3.1 are done, to build the release candidate for the test machines
(section 5). Until sign-off (section 8), remove it again before tagging a Windows release, so no
test package lands in that release.

The Windows signing secrets (Azure Artifact Signing, A-01) are unchanged and listed at the top of
`.github/workflows/release.yml`.

## 3. Changes in the code before the release

Small PRs. Each goes through the normal review; files under `.github/`, `build/` and
`apps/desktop/electron-builder.yml` need the security reviewer (CODEOWNERS).

| # | Change | File |
| --- | --- | --- |
| 3.1 | Replace the placeholders: `maintainer: "PLACEHOLDER - legal entity name <placeholder@example.invalid>"` and `vendor: "PLACEHOLDER - legal entity name"` (decision 1.2). The Linux release job refuses to build while they are placeholders. Windows' `publisherName` placeholder in the same file is A-01's | `apps/desktop/electron-builder.yml`, `linux:` section |
| 3.2 | Say where the key and the package are: the URL and the full key fingerprint, in place of "published on the AIOS website" | `docs/pilot-guide/linux.md`, section 2 |
| 3.3 | The update text names "the AIOS download page": add its address, or keep the wording if design prefers | `apps/ui/src/lib/platform.ts`, `LINUX.manualUpdate` |
| 3.4 | Design review of the Ubuntu wording (marked "Final wording with design"). On Ubuntu, Network security reads connections and listening ports only; the firewall and shared folders show as "AIOS for Ubuntu does not read this yet" | `apps/ui/src/lib/platform.ts`, `LINUX` |
| 3.5 | Optional: the backend bundles the Windows-only `network-check.ps1` on Linux too. It is harmless and never run | `build/pyinstaller/backend.spec` |

## 4. Security review (B13)

The security reviewer approves **ADR 0019** (`docs/adr/0019-linux-port.md`, section *For the
security reviewer*) and the Linux rules added to IPC-32, IPC-50, IPC-52 and IPC-53 in
`contracts/process-ipc/v1/spec.md`. Points that need an explicit decision:

- **AppArmor profile.** The package installs `/etc/apparmor.d/aios`: unconfined, allowing only user
  namespaces, for `/opt/AIOS/aios` only. Without it the Chromium sandbox cannot start on Ubuntu
  24.04 and later. This is the approach Ubuntu uses for Chrome. `chrome-sandbox` is also set to root
  4755 as a fallback.
- **Keys in Secret Service.** Once the login keyring is unlocked, any program running as the same
  user can read any stored secret; Secret Service does not separate apps. This is comparable to
  Windows Credential Manager (per user, not per app).
- **No keyring, no AIOS.** Without a keyring AIOS stops before writing anything (R3, exit code 5).
  A fallback that asks for an AIOS password was discussed and **not** built; it would change
  invariant 3 and R3.
- **OpenSSL from the system.** HTTPS and hashing use Ubuntu's `libssl3`, patched through apt; the
  package carries no OpenSSL of its own. SQLCipher and `cryptography` still bundle theirs: a fix
  in OpenSSL that concerns them means a new AIOS release with the bumped wheels, on both OSes.
- **Children die with the backend** through `setpriv --pdeathsig KILL`, all started from one
  long-lived thread. Orphans are recognised by their adopter: init, or the user's systemd.

When approved: set ADR 0019's status to *accepted*, and the traceability row in the process
contract to the approval date.

**The Flatpak has its own review:** ADR 0022, section *For the security reviewer* (its permissions, the
read-only `/etc`, X11) and the Flatpak line of IPC-50. It can wait: the `.deb` can ship without it.

## 5. Test machines (T1 to T14)

Kept apart from the CI runners: clean Ubuntu Desktop **24.04 and 26.04**, a standard user, a
snapshot to return to. **Four computers:**
- 8 GB of RAM, no graphics card
- 16 GB, NVIDIA with its own driver
- one AMD card
- one Intel built-in

**Plus:** one account with automatic login (its keyring starts locked), and one system with no
keyring service.

The release candidate for these tests is a build with `shipped = True` (section 6) from the release
job, signed and checked like a real release. Test builds are never shared outside the team.

| Line | What passes | Also covered in CI |
| --- | --- | --- |
| T1 Install | Checksum and signature verify; one `apt` command installs on clean 24.04 and 26.04; AIOS starts from the launcher | Install in clean containers (`deb-install`) |
| T2 Sandbox | The running app has the Chromium sandbox on; no process carries `--no-sandbox` | Package contents only |
| T3 First run and tier | Setup completes; each computer gets its tier (MVP 10.2); the 8 GB one is not told it is below the minimum | — |
| T4 Chat and voice | A local answer streams and can be stopped; first words in about 10 s on 8 GB; dictation works | Engines with a small test model |
| T5 Graphics | Vulkan runs on NVIDIA, AMD and Intel; a forced failure falls back to CPU and says so | Vulkan build compiles and runs on its CPU fallback |
| T6 Keys | Keys in the login keyring and in no file; without a keyring AIOS shows the message and writes nothing | Unit tests with a stand-in keyring |
| T7 Encrypted store | `chats.db` unreadable with plain SQLite; cipher version matches the pin; restore drill passes on a clean account | Cipher version test |
| T8 Between systems | A Project Package and a backup with its recovery key move Windows → Linux and back | — |
| T9 Loopback and token | All four programs listen on 127.0.0.1 only and need the token; no secret in `/proc/<pid>/cmdline` or `environ` | Partly (handshake tests) |
| T10 Clean environment | Each child's `/proc/<pid>/environ` is exactly the list in the requirements' section 03 | Unit test of the list |
| T11 No orphans | After `kill -9` of the backend, and of the app, no writer or engine remains; a hand-made orphan is ended at the next start | Kill tests with a real engine |
| T12 Permissions and network | A second account cannot read the data folder; a capture of a full run shows only allowed addresses and no update feed | Folder mode test |
| T13 Update and removal | A newer package keeps every conversation and the evidence chain; removal leaves the data folder | Removal in containers |
| T14 Windows and the guards | Windows jobs stay green; Windows keeps its models folder; guard tests pass; CI runs with the linux platform | Yes |

The Linux build is accepted when **every** T line passes on the test machines.

**The Flatpak** repeats T1 to T13 on Fedora Workstation (GNOME) and one KDE Plasma desktop, with these
differences:
- **T1:** the two commands in the tester guide, section 9.
- **T2:** no process carries `--no-sandbox`; the Chromium processes run in their own sandbox (zypak).
- **T6:** the keys are under **AIOS (Flatpak)**. With the `.deb` installed too, a restore in one leaves the
  other opening its own data.
- **T8:** also `.deb` → Flatpak on the same computer.
- **T11:** also: closing AIOS leaves no process in `flatpak ps`.
- **T12:** AIOS cannot read a file in the home folder that was not picked in a dialog.
- **Also:** opening, saving, adding a folder to My secure knowledge and backing up to a USB drive all work
  through the system's dialogs; `/etc/aios/operator.json` is followed.

## 6. Switching Linux on (B14, after section 4)

One PR, after the review approves. It touches:

| File | Change |
| --- | --- |
| `packages/py/aios-common/src/aios_common/platforms/linux.py` | `shipped = True` |
| `apps/desktop/src/main/platform/linux.ts` | `shipped: true` |
| `apps/desktop/src/main/platform/index.ts` | `UNSUPPORTED_MESSAGE` names Ubuntu 24.04 and 26.04 as well as Windows 10 and 11 |
| `packages/py/aios-common/tests/test_platforms.py` | Linux is now a shipped platform (the "only Windows ships" assertions) |
| `apps/desktop/tests/unit/platform.test.ts` | `platformFor("linux")` expects `shipped: true` |
| `tools/smoke_linux_build.py` | The backend no longer refuses the platform: on a runner without a keyring it now stops with the keyring message (exit code 5) |
| `README.md`, `CLAUDE.md`, `docs/platforms.md`, ADR 0019 | Drop "not shipped until its security review" |

The Flatpak has the same two switches in `platforms/flatpak.py` and `platform/flatpak.ts`, turned on after its own
review. Until then `release-linux` still builds the bundle, and the installed app refuses to start:
leave it out of the published release.

## 7. The release

1. Check that `AIOS_LINUX_RELEASE` is `true` (2.3), then tag the version:
   `git tag vX.Y.Z && git push origin vX.Y.Z`. `release.yml` creates one draft release, then runs
   the Windows and Linux jobs, which add their files to it.
2. `release-linux` builds the engines, backend and packages on `ubuntu-24.04`. It attaches these
   files to the draft GitHub release:
   - `aios_X.Y.Z_amd64.deb`
   - `.deb.sha256`
   - `.deb.asc`
   - `aios_X.Y.Z_x86_64.flatpak`, with its `.sha256` and `.asc`
   - `aios-linux-sbom.cdx.json`
3. Check the draft on a clean machine:
   - `sha256sum -c aios_X.Y.Z_amd64.deb.sha256`
   - `gpg --verify aios_X.Y.Z_amd64.deb.asc aios_X.Y.Z_amd64.deb`, against the published key
   - Install it with `sudo apt install ./aios_X.Y.Z_amd64.deb`
4. Publish the release and put the files on the download page (1.3).

There is no update feed on Linux (P6). People install newer versions by hand, as Settings and the
tester guide explain.

## 8. Sign-off

The requirements end with three approvals: **Management**, **Development lead**, **Security
review**. Record them with the date, here or where the A-01 validation is filed.

| Role | Name | Date |
| --- | --- | --- |
| Management | | |
| Development lead | | |
| Security review | | |

## Later, not needed for this release

- **When GitHub retires the `ubuntu-24.04` runner:** build inside an `ubuntu:24.04` container on a
  newer runner, as `deb-install` already does. That keeps the package starting on 24.04 (P4).
- **A new Ubuntu LTS:** add it only when the requirements do. It goes in the three test jobs, in
  `deb-install`'s images and in the ruleset.
- **Publishing on Flathub** (software centres, automatic updates): Flathub builds from source and
  reviews the app itself, so it needs its own recipe.
