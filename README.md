# AIOS - private AI on your own Windows computer

AIOS is a desktop AI assistant that keeps your work on your computer. Your projects,
conversations and documents are stored in an encrypted database, and answers come from an AI model
that runs locally. Nothing leaves the computer unless you choose it, and every choice is
recorded in a signed activity log that an auditor can check on their own.

Technically, AIOS is an Electron + React desktop app with a local FastAPI backend and an encrypted
SQLite database (SQLCipher). The UI never talks to the network. It reaches the backend only
through Electron.

```text
React UI (apps/ui)  --window.aios-->  Electron main (apps/desktop)  --HTTP + token-->  FastAPI backend (services/backend)  -->  chats.db (SQLCipher)
                                                                                         |--> llama-server (local AI model), whisper-server (speech)
                                                                                         '--> evidence writer (services/evidence-writer)  -->  evidence.db
```

**Contents:** [Features](#features) · [Architecture](#architecture) ·
[Getting started](#getting-started-for-developers) · [Using the app](#using-the-app-first-run-walkthrough) ·
[Everyday commands](#everyday-commands) · [Troubleshooting](#troubleshooting) ·
[Repository layout](#repository-layout)

---

## Features

All of these run on the real backend in the desktop app. In a plain browser (`pnpm dev:ui`) the
same screens run on simulated sample data. See [Run and verify](#3-run-and-verify).

### Private by default

| Feature | What it does |
| --- | --- |
| **Encrypted store** | Everything (projects, conversations, documents, pictures) lives in `chats.db`, encrypted with SQLCipher (256-bit). The key is kept in Windows Credential Manager and never in a file. |
| **Recovery key** | Shown once during setup. It is the only way to open a backup on another computer. AIOS never stores it, unless you explicitly choose **Save as a file**. You can create a new one at any time in Settings. |
| **Backup and restore** | **Back up now** writes an encrypted copy to a folder you choose (another drive, USB stick or network share). **Restore** opens a backup with its recovery key, on this computer or a new one, all or nothing. |
| **Network allowlist** | AIOS only connects to a fixed list of hosts (model downloads, updates, price list, and the cloud services you link). Settings › Privacy and connections lists every host. Chromium's own background traffic is switched off. |
| **Content-free logs** | Logs contain IDs, durations and error codes. They never contain messages, prompts, documents or keys. **Create a diagnostic file** zips the logs, and nothing else, for support. |

### Working with the AI

| Feature | What it does |
| --- | --- |
| **Workspaces and projects** | Group work into workspaces and projects. Each project has a sensitivity label (Public, Internal, Confidential). Lowering the label makes a reviewed copy instead of changing the original. Projects can be renamed, archived, deleted, exported to a Project Package file and imported on another computer. |
| **Conversations and chat** | Chat with a local AI model. Answers stream as they are written, **Stop** keeps the words so far, and **Ask again** regenerates the last answer. Long conversations are summarised in the background, so the model sees a summary of older messages plus the newest messages in full. Answers can include formatted text and charts. An answer interrupted by a crash is kept and marked as not finished. |
| **AI models (model manager)** | AIOS reads this computer's hardware and suggests a model size (small, medium or large). Download from the catalogue (pause, resume and cancel are supported) or import a `.gguf` file you already have. A file is only installed if its size and SHA-256 match a catalogue entry. A short benchmark shows how fast this computer answers. |
| **Local engine** | `llama-server` runs the model only while a local conversation needs it. It uses the GPU (Vulkan) when there is one and falls back to the CPU if the GPU build fails. **Safe mode (CPU)** never touches the GPU. The model is unloaded after a period of inactivity. |
| **My secure knowledge** | Add files or a whole folder (PDF, Word, Excel, CSV, PowerPoint, text, web pages). AIOS stores an encrypted copy and reads the text. Your original is never changed. Pick documents in the message box to ask questions about them. Files that cannot be read stay in the list with the reason. |
| **Skills** | Switchable abilities that shape answers: Write and summarise, Read my documents, Meeting minutes, Spreadsheet analyst, Contract checker, Translator, Voice notes, Chart maker. Add your own with a `.aios-skill` file. |
| **Voice** | Speak instead of typing. Dictation shows the text while you talk, and the **Voice notes** skill turns a recording into text. Speech recognition runs locally (`whisper-server`). The audio is never kept, only the text you choose to use. Download the speech model during setup or in Settings › Voice. |
| **Search (Ctrl K)** | Full-text search across every conversation, plus documents by name. |

### Going beyond this computer (always opt-in)

| Feature | What it does |
| --- | --- |
| **Cloud AI models (Resources)** | Link a cloud model with your own API key: Claude, ChatGPT, Gemini, DeepSeek, Kimi, Mistral, Perplexity, plus video models through fal.ai. The key is checked, then stored only in Credential Manager. You can move a conversation to a linked model, see estimated costs from the providers' dated list prices, and set a monthly spending limit. Unlinking removes the key. |
| **Prompt masking** | Before anything is sent to a linked cloud model, private details (emails, phone numbers, IBANs, card numbers, IDs, passwords, API keys, addresses, names, companies, places and more) are replaced with placeholders such as `[PERSON_1]`. The real values are put back into the answer as it arrives. A preview shows exactly what will be sent. Per conversation you can **Allow once**, **Always send** or **Hide this**, and per workspace you can set always-hide and never-hide words. Passwords and secrets can never be unmasked. Everything runs locally. |
| **Company AI server** | An operator can configure an OpenAI-compatible company server (a lab GPU host or a hosted API such as DeepSeek). Moving a conversation or project to Company **always asks first**. Off until set up; see [docs/operations/company-server.md](docs/operations/company-server.md). |
| **Pictures and videos** | Make pictures or videos from a description, on the company server or a linked video model. Each one asks first. The finished file is stored encrypted, and you can save a copy. |

### Accountability

| Feature | What it does |
| --- | --- |
| **Activity (evidence log)** | Every significant action (setup, moves to Company or cloud, model installs, exports and so on) is recorded as a content-free event. A separate process, the evidence writer, hash-chains and signs the events. You can filter the log and save a verifiable copy for a project or date range. |
| **Independent verifier** | `aios-verify` ([apps/verifier-cli](apps/verifier-cli/README.md)) checks an exported bundle and reports `intact`, `branched`, `truncated`, `unknown_signer` or `altered`. It shares no code with the rest of AIOS, and the installer ships it as `resources\verifier\aios-verify.cmd`. |
| **Updates** | Checked at start and once a day. Offline is not an error. |
| **Offline install** | Put a `models` folder next to `AIOS Setup.exe`. The installer copies it, and first start checks each file like an import. No network needed ([build/installer/README.md](build/installer/README.md)). |

For end users, see the [pilot guide](docs/pilot-guide/README.md).

---

## Architecture

| Layer | Package | Details |
| --- | --- | --- |
| Frontend: React screens + Electron shell | `apps/ui`, `apps/desktop` | [apps/ui/README.md](apps/ui/README.md), [apps/desktop/README.md](apps/desktop/README.md) |
| Backend: FastAPI + encrypted database | `services/backend` | [services/backend/README.md](services/backend/README.md) |
| Evidence writer (its own process) | `services/evidence-writer` | [ADR 0014](docs/adr/0014-evidence-writer-process.md) |
| Shared plumbing | `packages/ts/bridge-contract`, `packages/py/aios-common` | [bridge-contract](packages/ts/bridge-contract/README.md), [aios-common](packages/py/aios-common/README.md) |
| Formats shared between processes | `contracts/` | [contracts/README.md](contracts/README.md) |
| Why things are built this way | `docs/adr/` | e.g. [0008 UI stack](docs/adr/0008-ui-stack.md), [0009 backend layout](docs/adr/0009-backend-layout.md), [0010 backend data](docs/adr/0010-backend-data.md), [0013 platform layer](docs/adr/0013-platform-layer.md), [0016 voice](docs/adr/0016-voice.md) |

Each feature has the same name on both sides, with one folder per side:

| Feature | UI (`apps/ui/src/features/`) | Backend (`services/backend/aios_backend/apps/`) |
| --- | --- | --- |
| First-run setup, backup and restore | `setup` (+ Settings › Backup) | `setup` |
| Home | `home` | (reads the others) |
| Conversations and chat, prompt masking | `chat` | `chat` |
| Activity (evidence log) | `activity` | `evidence` |
| Workspaces, projects, classification, packages | `projects` | `projects` |
| AI models and local engine | `models` | `models` |
| My secure knowledge | `knowledge` | `knowledge` |
| Skills | `skills` | `skills` |
| Cloud AI models (Resources) | `resources` | `resources` |
| Voice | `voice` | `voice` |
| Pictures and videos | `media` | `media` |
| Settings | `settings` | `settings` |
| Search (Ctrl K) | `search` | `search` |

The app shell (window frame, sidebar, project header, global dialogs) lives in `apps/ui/src/app/`.
Model requests always go chat → provider router (`providers.py`) → gateway (`gateway/`) → local
engine, company server or linked resource. The UI never calls a model directly.

AIOS ships for Windows only. Everything OS-specific sits behind one platform layer per language
(Python, Electron main, UI wording), so another OS can be added later with one new file per
layer. See [docs/platforms.md](docs/platforms.md).

---

## Getting started (for developers)

### 1. Install the tools (once per machine)

Windows 11, PowerShell. No admin rights needed, except where winget asks.

| Tool | Version | Why this version |
| --- | --- | --- |
| Git | any | |
| Node.js | **22** (pinned in `.nvmrc`) | Node 23+ breaks Electron's install; `pnpm` refuses other versions |
| pnpm | 9.12.0 | Comes from corepack (pinned in `package.json`) |
| uv | latest | Installs Python 3.12 and the Python packages |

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

No fnm? Install Node **22** LTS from https://nodejs.org instead. Check with `node -v`.

### 2. Get the code and install dependencies

```powershell
git clone https://github.com/tryaios-dev/aios-windows.git
cd aios-windows

uv sync --frozen --all-packages --all-extras    # Python 3.12 + packages exactly from uv.lock
pnpm install --frozen-lockfile                  # Node packages exactly from pnpm-lock.yaml (includes Electron)
pnpm check:all                                  # must end green (includes pnpm test:e2e)
```

`pnpm check:all` runs the same checks as CI:

- Python: the lock-file check, ruff lint and format, import rules, mypy, an up-to-date
  `openapi.json`, the contract vector checks (`tools/contracts/gen_*.py --check`), and the Python
  tests for the backend, the evidence writer and the shared package.
- TypeScript: typecheck, eslint, and vitest for the desktop, UI and verifier packages.
- The end-to-end test: UI → preload → main → a real backend.

It should end with every end-to-end test passing. Run it before every push. If it is green, CI's
lint, test and e2e jobs should be green too.

### 3. Run and verify

Use three PowerShell windows, all in the `aios-windows` folder. For most work, Window 3 on its own
is enough.

#### Window 1: backend (FastAPI)

```powershell
pnpm dev:backend
```

It should print `READY {"api_port": 8765}`. Then open:

| URL | Expected |
| --- | --- |
| http://127.0.0.1:8765/health | `{"backend":"ok","database":"ok",...}` |
| http://127.0.0.1:8765/docs | Swagger page listing the API |

Or from PowerShell: `Invoke-RestMethod http://127.0.0.1:8765/health`

The dev backend opens `/health` and `/docs` without a token so a browser can reach them. Every
other path needs the token printed in the window. The shipped `backend.exe` needs the token for
everything and has no `/docs`.

#### Window 2: UI in the browser (React + Vite)

```powershell
pnpm dev:ui
```

Open http://localhost:5176. You should see the first-run wizard, *Private AI on this computer.*
Click through setup to reach the workspace. Every page then works on **simulated** sample data
(`apps/ui/src/bridge/sim/`). Nothing reaches a real backend, because `window.aios` exists only
inside Electron. Use this mode for layout work: edits reload instantly. To run setup again, clear
the site data in DevTools.

#### Window 3: the desktop app (Electron)

```powershell
pnpm dev:desktop
```

A window opens with the same first-run wizard, now on the **real** backend. Electron starts its
own backend with a fresh token, so Window 1 is not needed. The UI is built once at start, so run
the command again after UI changes. Closing the window stops both.

The desktop app uses the real per-user locations:

- Database: `%LOCALAPPDATA%\AIOS\data\chats.db`
- Key: Windows Credential Manager (`AIOS` / `db-key`), created on first start

Chat answers need a local model. Install one from **AI models** (see the walkthrough below).

### 4. Build the installer (optional)

```powershell
pnpm package:win
```

This builds llama-server, `backend.exe` and `evidence-writer.exe` (in `build\out\`), the UI, and
`apps\desktop\release\AIOS Setup <version>.exe`. The local build is unsigned; the release job in
CI signs it. To try the packaged app without installing it, run
`apps\desktop\release\win-unpacked\AIOS.exe`. Speech recognition needs `pnpm build:whisper` once
([build/whisper/README.md](build/whisper/README.md)).

---

## Using the app: first-run walkthrough

1. **Welcome.** A short tour of what AIOS does. No account is needed.
2. **This computer.** AIOS checks the memory, free space and graphics card, then recommends a
   model size. You can change it later in **AI models**. If the computer cannot run a model,
   AIOS still opens: projects, search and backups work without chat.
3. **Setting up.** The encrypted store is created and the AI model (and the speech model) are
   downloaded or copied from an offline package, then checked. A download can be paused and
   resumed, and nothing already downloaded is lost if the connection drops. You can also skip the
   model and add one later.
4. **Protect.** AIOS shows your **recovery key** once. Copy it or save it to a file, then confirm
   its last four characters. Choose a folder or drive for encrypted backups (a USB drive or a
   shared folder is safest), or set this up later.
5. **Ready.** An overview of where everything is. You land in your default project, and the first
   answer starts the local engine.
6. **Next steps:**
   - Add documents in **My secure knowledge** and pick them in the message box.
   - Switch skills on in **Skills**.
   - Use the microphone button to dictate.
   - Press **Ctrl K** to search.
   - Check **Activity** to see what was recorded.
7. **Optional:** link a cloud model in **Resources**. Before you send, the line under the message
   box shows what will be masked.

To restore an existing installation instead, choose **I have a backup to restore** on the Welcome
screen, then select the backup folder and enter its recovery key.

---

## Everyday commands

| Command | What it does |
| --- | --- |
| `pnpm check:all` | Everything CI runs (Python + TypeScript + e2e) |
| `pnpm check:py` / `pnpm check` | Python half / TypeScript half |
| `pnpm test:e2e` | UI → preload → main → real backend on a throw-away database |
| `uv run python tools/run_tests.py` | Python tests only |
| `uv run aios-backend routes` | List every API route with a one-line description |
| `uv run aios-backend openapi` | Regenerate `contracts/local-api/openapi.json` (CI checks it is current) |
| `pnpm build:backend` | `build/out/backend/backend.exe` and `evidence-writer.exe` (PyInstaller) |
| `pnpm build:llama` / `pnpm build:whisper` | Fetch and check the pinned llama.cpp / whisper.cpp builds |
| `pnpm sbom` | CycloneDX SBOM in `build/out/sbom/` |
| `uv run python tools/release/dependency_scan.py` | Python dependency scan |
| `uv run aios-backend company set` | Configure a Company AI server for the dev backend (the key is typed at the prompt) |

### Database (chats.db)

The dev database is `services/backend/.dev/chats.db`. It uses a fixed dev key and holds throw-away
data.

| Command | What it does |
| --- | --- |
| `uv run aios-backend migrate` | Create or upgrade the dev database (backs it up first) |
| `uv run aios-backend makemigrations -m "add tags"` | After editing a `models.py`, write the next numbered migration; review it |
| `uv run aios-backend showmigrations` / `downgrade -1` | List migrations / undo the newest |
| `uv run aios-backend check` | Checks that the key opens the database, the SQLCipher version, that the database is at head, and that the models match the migrations |
| `uv run aios-backend sql "SELECT * FROM settings"` | Run one SQL statement on the encrypted dev database |
| `uv run aios-backend rebuild-search` | Rebuild the full-text search index |
| `uv run aios-backend reset-db --yes` | Delete the dev database |

More backend commands: [services/backend/README.md](services/backend/README.md#commands).

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ERR_PNPM_UNSUPPORTED_ENGINE` | Wrong Node version. Run `fnm use 22`, then check `node -v` |
| "Electron is not installed correctly" | It was installed with Node 23+. Switch to Node 22, delete every `node_modules` folder, and run `pnpm install` |
| `pnpm dev:ui` exits at once | Port 5176 is taken (an old Vite). Close it, or find it with `netstat -ano \| findstr :5176` |
| `pnpm dev:backend`: address in use | Port 8765 is taken. Close the old backend, or run `uv run aios-backend serve --port 8770` |
| Electron says `import "electron"` failed | Something set `ELECTRON_RUN_AS_NODE` (VS Code does). `pnpm dev:desktop` clears it; if you start Electron another way, clear it yourself |
| `pnpm package:win`: "cannot execute" while extracting winCodeSign | Windows blocks symlinks. Turn on Settings > System > For developers > Developer Mode, or run the terminal as administrator once |
| Health shows `"database":"locked"` | A `chats.db` exists, but its key is not in Credential Manager. Restore the key, or (test machines only) delete `%LOCALAPPDATA%\AIOS\data\chats.db` |
| Chat says no model is installed | Install one from **AI models**, or import a `.gguf` that matches a catalogue entry |
| Answers are slow or the GPU fails | AIOS falls back to the CPU by itself. Settings › This computer runs a speed test and has **Safe mode (CPU)** |

## Repository layout

| Path | What it is |
| --- | --- |
| `apps/desktop/` | Electron main + preload: launch token, starts the backend, IPC, auto-update, installer config ([README](apps/desktop/README.md)) |
| `apps/ui/` | React renderer (Vite, Tailwind). One folder per feature in `src/features/` ([README](apps/ui/README.md)) |
| `apps/verifier-cli/` | `aios-verify`: checks an evidence export on its own and shares no code with the rest ([README](apps/verifier-cli/README.md)) |
| `packages/ts/bridge-contract/` | Types + zod schemas of the `window.aios` bridge ([README](packages/ts/bridge-contract/README.md)) |
| `packages/ts/config/` | Shared tsconfig and eslint rules (renderer: no network, no Node) |
| `services/backend/` | `backend.exe`: the FastAPI app (`aios_backend/`, one package per feature in `apps/`, plus gateway, engine, voice, media and privacy) and `db/` (chats.db) ([README](services/backend/README.md)) |
| `services/evidence-writer/` | `evidence-writer.exe`: its own process, and the only one that opens `evidence.db` (hash chain, signed checkpoints, export; ADR 0014) |
| `packages/py/aios-common/` | Token handshake, loopback/token middleware, keystore, content-free logging, canonical JSON, paths, the platform layer ([README](packages/py/aios-common/README.md)) |
| `contracts/` | The six versioned contracts (process IPC, evidence wire format, recovery package, model catalogue, project package, network allowlist) with golden vectors, plus the generated OpenAPI file ([README](contracts/README.md)) |
| `catalogue/` | The unsigned draft of the model catalogue and its manifests ([README](catalogue/README.md)) |
| `build/` | PyInstaller specs, installer assets ([README](build/installer/README.md)), signing scripts, SQLCipher, llama.cpp ([README](build/llama/README.md)) and whisper.cpp ([README](build/whisper/README.md)) pins |
| `tools/` | Test runner, contract vector generators, catalogue tools, benchmarks, drills, release (SBOM, update feed) |
| `tests/` | Cross-process suites: the real engine, whisper-server, repository security checks |
| `licenses/` | Third-party and model licences shipped with the app ([README](licenses/README.md)) |
| `docs/` | [Developer Brief](docs/AIOS-Developer-Brief.md) (start here), ADRs ([docs/adr/](docs/adr/)), platform layer, GitHub setup, operations, [pilot guide](docs/pilot-guide/README.md), gap log; finished work logs in [docs/archive/](docs/archive/) |

The rules every change follows are in [CLAUDE.md](CLAUDE.md). CI lives in `.github/workflows/`. To
contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems privately, as
described in [SECURITY.md](SECURITY.md). Server-side GitHub settings are in
[docs/github-setup.md](docs/github-setup.md).

## Project contacts (A-02)

The technical reviewer and the deputy are the members of the GitHub team
`@tryaios-dev/security-reviewers`. `.github/CODEOWNERS` names this team on every
security-relevant path.

| Role | Who |
| --- | --- |
| Technical and security reviewer (2-working-day turnaround) | [developer-rpma](https://github.com/developer-rpma) |
| Deputy reviewer | not named yet |
| Product owner (scope decisions) | [arbaz07](https://github.com/arbaz07) |
| IT contact (proxy, certificates, hosting) | not named yet |
| Legal contact (gates L1-L7) | not named yet |

If the reviewer and the deputy are both unavailable, security-relevant work is parked and never
merged unreviewed.

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). Copyright 2026 The AIOS Authors.
Bundled third-party software and models keep their own licences ([licenses/](licenses/README.md)).
