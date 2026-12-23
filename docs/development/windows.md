# Developing on Windows

Windows is the OS AIOS ships for. These steps set up a Windows 11 machine, run the three parts
of the app and build the installer. Commands that are the same on every OS are in the
[README](../../README.md#everyday-commands).

## 1. Install the tools (once per machine)

Windows 11, PowerShell. No admin rights needed except where winget asks.

| Tool | Version | Why this version |
| --- | --- | --- |
| Git | any | |
| Node.js | **22** (pinned in `.nvmrc`) | Node 23+ breaks Electron's install; `pnpm` refuses other versions |
| pnpm | 9.12.0 | Comes from corepack (pinned in `package.json`) |
| uv | 0.12.22 or newer (`required-version` in `pyproject.toml`) | Installs Python 3.12 and the Python packages |

```powershell
# Git
winget install --id Git.Git -e

# Node 22 through fnm (lets you keep other Node versions side by side)
winget install --id Schniz.fnm -e
# open a NEW PowerShell window, then:
fnm env --use-on-cd --shell powershell | Out-String | Invoke-Expression
if (!(Test-Path $PROFILE)) { New-Item -ItemType File -Path $PROFILE -Force | Out-Null }
Add-Content $PROFILE 'fnm env --use-on-cd --shell powershell | Out-String | Invoke-Expression'
fnm install 22
fnm use 22
node -v                      # must print v22.x

# pnpm 9.12 through corepack
corepack enable
corepack prepare pnpm@9.12.0 --activate
pnpm -v                      # 9.12.0

# uv (Python manager)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# open a NEW PowerShell window, then:
uv --version
uv python install 3.12
```

uv older than 0.12.22 refuses to run in this repository. Upgrade it with `uv self update`, or with
`winget upgrade --id astral-sh.uv -e` if you installed it through WinGet.

No fnm? Install Node **22** LTS from https://nodejs.org instead. Check with `node -v`.

## 2. Get the code and install dependencies

```powershell
git clone https://github.com/tryaios-dev/aios-desktop.git
cd aios-desktop

uv sync --frozen --all-packages --all-extras    # Python 3.12 + packages exactly from uv.lock
pnpm install --frozen-lockfile                  # Node packages exactly from pnpm-lock.yaml (includes Electron)
pnpm check:all                                  # must end green (includes pnpm test:e2e)
```

`pnpm check:all` runs the same checks as CI: lock-file check, ruff lint and format, import rules,
mypy, `openapi.json` up to date, the contract vector checks (`tools/contracts/gen_*.py --check`),
Python tests (backend, evidence writer and shared, including a check that every file CI runs is
committed), TypeScript typecheck, eslint, vitest (desktop, UI, verifier), and the end-to-end test
(UI → preload → main → a real backend). Expected ending: every end-to-end test passing. Run it before every push; if it is green, CI's lint, test and e2e jobs should be
too.

## 3. Run and verify

Use three PowerShell windows, all in the `aios-desktop` folder.

### Window 1 - backend (FastAPI)

```powershell
pnpm dev:backend
```

Expected: it prints `READY {"api_port": 8765}`. Then open in a browser:

| URL | Expected |
| --- | --- |
| http://127.0.0.1:8765/health | `{"backend":"ok","database":"ok","version":"0.1.0"}` |
| http://127.0.0.1:8765/docs | Swagger page listing the API |

Or from PowerShell: `Invoke-RestMethod http://127.0.0.1:8765/health`

The dev backend opens `/health` and `/docs` without a token so a browser can reach them. Every
other path needs the token printed in the window. The shipped `backend.exe` needs the token for
everything and has no `/docs`.

### Window 2 - UI in the browser (React + Vite)

```powershell
pnpm dev:ui
```

Open http://localhost:5173. Expected: the first-run wizard, *Private AI on this computer.*
Click through setup to reach the workspace; every page (chat, evidence, project settings,
models, settings, search) then works on simulated data. The workspace is kept in browser storage, so
to run setup again, clear site data in DevTools. The UI is not
allowed to call the network, and `window.aios` (its only way to the backend) exists only inside
Electron. Use this mode for layout work; edits reload instantly.

### Window 3 - the desktop app (Electron)

```powershell
pnpm dev:desktop
```

Expected: a window opens with the same first-run wizard as Window 2. Electron starts its own
backend with a fresh token, so Window 1 is not needed for this. It builds the UI once at start,
so run it again after UI changes. Close the window to stop both.

The desktop app uses the real per-user locations: database in
`%LOCALAPPDATA%\AIOS\data\chats.db`, key in Windows Credential Manager
(`AIOS` / `db-key`, created on first start).

## 4. Build the installer (optional)

```powershell
pnpm package:win
```

Produces `build\out\backend\backend.exe` and `apps\desktop\release\AIOS Setup 0.1.0.exe`
(unsigned locally; the release job in CI signs it). To try the packaged app without installing:
run `apps\desktop\release\win-unpacked\AIOS.exe`.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ERR_PNPM_UNSUPPORTED_ENGINE` | Wrong Node version. `fnm use 22`, check `node -v` |
| "Electron is not installed correctly" | It was installed with Node 23+. Switch to Node 22, delete every `node_modules` folder, `pnpm install` |
| `pnpm dev:ui` exits at once | Port 5173 is taken (an old Vite). Close it, or find it with `netstat -ano \| findstr :5173` |
| `pnpm dev:backend`: address in use | Port 8765 is taken. Close the old backend or run `uv run aios-backend serve --port 8770` |
| Electron says `import "electron"` failed | Something set `ELECTRON_RUN_AS_NODE` (VS Code does). `pnpm dev:desktop` clears it; when starting Electron another way, clear it yourself |
| `pnpm package:win`: "cannot execute" while extracting winCodeSign | Windows blocks symlinks. Turn on Settings > System > For developers > Developer Mode, or run the terminal as administrator once |
| Health shows `"database":"locked"` | A `chats.db` exists but its key is not in Credential Manager. Restore the key, or (test machines only) delete `%LOCALAPPDATA%\AIOS\data\chats.db` |
