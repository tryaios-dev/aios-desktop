# Developing on macOS

macOS on Apple silicon is a build target (`macos-arm64` in `build/targets.json`) that is being
ported ([ADR 0024](../adr/0024-build-targets.md)) and does not ship yet. It needs **macOS 15
(Sequoia) or later** on an Apple silicon Mac (ADR 0024, D7); Intel Macs are not supported. Development and the tests
run here: CI runs the Python, TypeScript and end-to-end suites on a macOS runner
(`.github/workflows/macos.yml`: on `main`, nightly, and on pull requests labelled `ci:macos`, since
GitHub's macOS runners are scarce). The desktop app runs on the macOS platform layer, and
`pnpm package:mac` makes a test-build DMG (section 4).

These steps were followed in a macOS virtual machine (2026-12-22): the tools, the DMG, and the app
itself. They have not been tried on a physical Mac yet. If a step differs on your machine, correct
it here.

Commands that are the same on every OS are in the [README](../../README.md#everyday-commands).

## 1. Install the tools (once per machine)

| Tool | Version | Why this version |
| --- | --- | --- |
| Xcode command line tools | current | git, the C/C++ compiler (`xcode-select --install`) |
| Node.js | **22** (pinned in `.nvmrc`) | Node 23+ breaks Electron's install; `pnpm` refuses other versions |
| pnpm | 9.12.0 | Comes from corepack (pinned in `package.json`) |
| uv | 0.12.22 or newer (`required-version` in `pyproject.toml`) | Installs Python 3.12 and the Python packages |
| ninja, cmake | any recent | Only to build llama-server or whisper-server yourself |

```bash
xcode-select --install

# Node 22 through fnm (lets you keep other Node versions side by side)
brew install fnm
# add `eval "$(fnm env --use-on-cd)"` to ~/.zshrc, open a new terminal, then:
fnm install 22
fnm use 22
node -v                      # must print v22.x

# pnpm 9.12 through corepack
corepack enable
corepack prepare pnpm@9.12.0 --activate

# uv (Python manager)
brew install uv
uv python install 3.12

brew install ninja cmake     # only for engine builds
```

uv older than 0.12.22 refuses to run in this repository. Upgrade it with `uv self update`, or with
`brew upgrade uv` if you installed it through Homebrew.

## 2. Get the code and install dependencies

```bash
git clone https://github.com/tryaios-dev/aios-desktop.git
cd aios-desktop

uv sync --frozen --all-packages --all-extras    # Python 3.12 + packages exactly from uv.lock
pnpm install --frozen-lockfile                  # Node packages exactly from pnpm-lock.yaml (includes Electron)
pnpm check:all                                  # must end green (includes pnpm test:e2e)
```

`uv sync` installs `sqlcipher3` 0.6.4, the same SQLCipher build (4.19.0 community) as on every
other target (`build/sqlcipher/pin.json`).

## 3. Run and verify

The same three commands as on the other systems, each in its own terminal: `pnpm dev:backend`
(prints `READY`), `pnpm dev:ui` (http://localhost:5173, simulated data) and `pnpm dev:desktop`
(the desktop window on its own backend).

The backend uses the macOS platform layer (`aios_common/platforms/macos/`): data in
`~/Library/Application Support/AIOS` (private to you: mode 0700, and the backend creates its files
with umask 077), keys in the login Keychain, hardware read with sysctl, and
Metal as the GPU build. Electron main and the UI have their macOS layers too: the backend runs in
its own process group, Electron keeps its own files in `.../AIOS/electron`, the app has a Mac
menu (with Edit, so copy and paste work), the microphone goes through the macOS permission
prompt, and the screens use macOS wording (Keychain, FileVault, ⌘K). macOS is not shipped yet:
a packaged app starts because it is a test build (section 4), and without that mark the app and
the backend's desktop profile refuse to start. Development and test profiles run. The browser preview shows the macOS wording with `?platform=macos`.

## 4. A test build of the app

macOS does not ship yet, so a packaged app is a **test build**: it says so at every start and
must not be used with real data. It has no Developer ID signature while AIOS is developed (ADR
0024, D2), only an ad-hoc one (`build/platforms/macos/adhoc-sign.mjs`, checked in CI), so it does
not update itself. macOS will not open it on a version older than 15.

On a Mac with the tools above:

```bash
pnpm package:mac     # engines (cpu, metal), backend, UI, then apps/desktop/release/AIOS-<version>-arm64.dmg and .zip
```

CI builds the same as the `aios-macos-arm64-unsigned` artefact of the `macos-arm64 package` job.

To open it: open the disk image and drag AIOS to Applications. The first time, macOS says it
could not verify the app: open System Settings > Privacy & Security and choose Open Anyway. Or
clear the download quarantine instead:

```bash
xattr -dr com.apple.quarantine /Applications/AIOS.app
```

"AIOS is damaged" means the app's signature is broken. CI checks the signature of every build,
so this should not happen with a build from CI.

The evidence verifier ships inside the app: `/Applications/AIOS.app/Contents/Resources/verifier/aios-verify.sh export.zip`.

### Keychain password prompts

A test build asks for your login password when it reads its keys from the Keychain. Expect a
prompt from `backend` and one from `evidence-writer`, for each key they use. Choose **Always
Allow** on each: that build then reads its keys without asking again.

Why: every Keychain item lists the programs that may read it, and macOS names a program by its
code signature. A test build has no Developer ID signature (ADR 0024, D2), so macOS can only
remember the exact build. Two programs read the same keys: the backend creates them, and the
evidence writer, a separate program (SR-04), reads its signing key too. Every new build is a
new program to macOS, so the prompts come back after each update.

The fix is Developer ID signing (D2): items are then created for every AIOS program signed by
the same team, and no prompt appears, also after updates. Until then the prompts are expected.
To start again from nothing, delete `~/Library/Application Support/AIOS` and the `AIOS` items in
Keychain Access. Electron's own folder is inside the data folder (`electron/`), so nothing else
of AIOS's is left. macOS itself may keep small files named after `com.tryaios.aios` in
`~/Library/Preferences` and `~/Library/Saved Application State` (window positions); they hold no
AIOS data.

## What is not there yet

- Signing and notarisation, and with them auto-update and a Keychain without password prompts:
  not while AIOS is developed (ADR 0024, D2).
- Engines that die with the backend when it is killed outright (ADR 0024, D1).
- Engine settings measured on Metal: the cache type comes from Vulkan, and the step size stays at the
  default (ADR 0024, D8).
- Removing data on uninstall and the offline model package next to the installer (ADR 0024, D4).
