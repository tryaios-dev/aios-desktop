# Developing on Linux

Linux is a build target (`linux-x64` in `build/targets.json`) that does not ship yet: it waits for
its security review ([ADR 0019](../adr/0019-linux-port.md)). Development and every test run here
(CI runs on Ubuntu 24.04 and 26.04), on the Linux platform layer. `pnpm package:linux` makes a
`.deb` for Ubuntu 24.04 and 26.04, x86-64. The installed app refuses to start until that review.
Testers: [pilot-guide/linux.md](../pilot-guide/linux.md).

Commands that are the same on every OS are in the [README](../../README.md#everyday-commands).

## 1. Install the tools (once per machine)

| Tool | Version | Why this version |
| --- | --- | --- |
| Git | any | |
| Node.js | **22** (pinned in `.nvmrc`) | Node 23+ breaks Electron's install; `pnpm` refuses other versions |
| pnpm | 9.12.0 | Comes from corepack (pinned in `package.json`) |
| uv | 0.12.22 or newer (`required-version` in `pyproject.toml`) | Installs Python 3.12 and the Python packages |
| ninja, a C/C++ compiler | any recent | Only to build llama-server or whisper-server yourself |

```bash
sudo apt-get install -y git curl build-essential ninja-build cmake

# Node 22 through fnm (lets you keep other Node versions side by side)
curl -fsSL https://fnm.vercel.app/install | bash
# open a new terminal, then:
fnm install 22
fnm use 22
node -v                      # must print v22.x

# pnpm 9.12 through corepack
corepack enable
corepack prepare pnpm@9.12.0 --activate
pnpm -v                      # 9.12.0

# uv (Python manager)
curl -LsSf https://astral.sh/uv/install.sh | sh
# open a new terminal, then:
uv python install 3.12
```

uv older than 0.12.22 refuses to run in this repository. Upgrade it with `uv self update`.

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

Three terminals, all in the repository folder: the same commands as on Windows.

| Terminal | Command | Expected |
| --- | --- | --- |
| 1 - backend | `pnpm dev:backend` | `READY {"api_port": 8765, ...}`; `curl http://127.0.0.1:8765/health` answers `"backend":"ok"` |
| 2 - UI in the browser | `pnpm dev:ui` | http://localhost:5173 shows the first-run wizard on simulated data |
| 3 - the desktop app | `pnpm dev:desktop` | A window with the first-run wizard, on a backend Electron starts itself (needs a desktop session) |

The UI in the browser shows another OS's wording with `?platform=<id>`.

Where the Linux platform layer keeps things:

| What | Where |
| --- | --- |
| Data (desktop profile) | `$XDG_DATA_HOME/aios`, normally `~/.local/share/aios` |
| Operator settings | `/etc/aios` |
| Keys | The login keyring (Secret Service); without one the app does not start |
| Dev database (`pnpm dev:backend`) | `services/backend/.dev/chats.db` (fixed dev key, throw-away data) |

The installed app and the backend's desktop profile refuse an OS that does not ship. Development
and test profiles run.

## 4. Engines and the backend program

```bash
pnpm build:llama cpu          # build/out/llama/cpu/llama-server
pnpm build:whisper cpu        # build/out/whisper/cpu/whisper-server
pnpm build:backend            # build/out/backend/ and build/out/evidence-writer/ (PyInstaller)
uv run python tools/smoke_backend.py
```

The smoke test checks that the evidence writer starts and enforces its token, and that the
backend program starts and then refuses this OS with the platform error, as it must until Linux
ships.

`pnpm package:linux` builds both engines (cpu, vulkan), the backend and the UI, then
`apps/desktop/release/aios_<version>_amd64.deb`. What is in the package and why:
[build/platforms/linux/README.md](../../build/platforms/linux/README.md). CI installs it on clean
Ubuntu 24.04 and 26.04 (`deb-install`).

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `pnpm dev:ui` exits at once | Port 5173 is taken. Find it with `ss -ltnp \| grep 5173` |
| `pnpm dev:desktop` shows no window | It needs a desktop session (a display); over SSH or in a container use `pnpm test:e2e` instead |
| Health shows `"database":"locked"` | A `chats.db` exists in the data folder but its key is not in the key store. Delete the data folder (test machines only) |
