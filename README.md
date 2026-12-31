# AIOS - desktop app

Electron + React desktop app with a local FastAPI backend and an encrypted SQLite database
(SQLCipher). The UI never talks to the network; it reaches the backend only through Electron.

```text
React UI (apps/ui)  --window.aios-->  Electron main (apps/desktop)  --HTTP + token-->  FastAPI backend (services/backend)  -->  chats.db (SQLCipher)
```

## Architecture

| Layer | Package | Details |
| --- | --- | --- |
| Frontend: React screens + Electron shell | `apps/ui`, `apps/desktop` | [apps/ui/README.md](apps/ui/README.md), [apps/desktop/README.md](apps/desktop/README.md) |
| Backend: FastAPI + encrypted database | `services/backend` | [services/backend/README.md](services/backend/README.md) |
| Shared plumbing | `packages/ts/bridge-contract`, `packages/py/aios-common` | [bridge-contract](packages/ts/bridge-contract/README.md), [aios-common](packages/py/aios-common/README.md) |
| Why things are built this way | `docs/adr/` | e.g. [0008 UI stack](docs/adr/0008-ui-stack.md), [0009 backend layout](docs/adr/0009-backend-layout.md), [0010 backend data](docs/adr/0010-backend-data.md), [0011 setup and settings live](docs/adr/0011-setup-settings-live.md), [0012 all apps live](docs/adr/0012-all-apps-live.md), [0013 platform layer](docs/adr/0013-platform-layer.md); OS support: [docs/platforms.md](docs/platforms.md) |

Features are named the same on both sides, one folder each:

| Feature | UI (`features/`) | Backend (`apps/`) |
| --- | --- | --- |
| First-run setup and restore | `apps/ui/src/features/setup` | `services/backend/aios_backend/apps/setup` |
| Conversations and chat | `apps/ui/src/features/chat` | `services/backend/aios_backend/apps/chat` |
| Evidence log | `apps/ui/src/features/evidence` | `services/backend/aios_backend/apps/evidence` |
| Projects, classification, packages | `apps/ui/src/features/projects` | `services/backend/aios_backend/apps/projects` |
| Model manager | `apps/ui/src/features/models` | `services/backend/aios_backend/apps/models` |
| Settings | `apps/ui/src/features/settings` | `services/backend/aios_backend/apps/settings` |
| Search (Ctrl K) | `apps/ui/src/features/search` | `services/backend/aios_backend/apps/search` |

Every screen of the `aios-product-designs` prototype is built in the UI. In the desktop app all
seven areas (setup, settings, projects, chat, search, evidence, models) run on the real backend
(UI → `window.aios` → Electron IPC → backend; `uv run aios-backend routes`). In a plain browser
the UI uses its simulated backend (`apps/ui/src/bridge/sim/`). The evidence writer
(`services/evidence-writer`, its own process; ADR 0014) chains, signs and exports every event, and
`apps/verifier-cli` checks an export. Models download from Hugging Face (the mirror is not set up
yet) and chat answers come from the local model through the gateway once one is installed. Without a
network, a model can come in an offline package: a `models` folder next to `AIOS Setup.exe` is copied by
the installer and checked like an import on first start ([build/platforms/windows/installer/README.md](build/platforms/windows/installer/README.md)).
`pnpm test:e2e` runs the whole chain against a real backend. The
app shell (sidebar, project header) lives in `apps/ui/src/app/`.

AIOS ships for Windows. A Linux build for Ubuntu 24.04 and 26.04 (one `.deb`, `pnpm package:linux`)
is written and waits for its security review before it ships ([ADR 0019](docs/adr/0019-linux-port.md),
[tester guide](docs/pilot-guide/linux.md)). macOS (Apple silicon) is being ported from the same
repository. Everything OS-specific sits behind one platform layer per language (Python, Electron
main, UI wording) and one build folder per OS (`build/platforms/<os>/`), and every build tool
works per build target (`build/targets.json`); see [docs/platforms.md](docs/platforms.md) and
[ADR 0024](docs/adr/0024-build-targets.md).

## Getting started

Set up your machine, then run the app, with the guide for your OS:

| OS | Guide | What works there today |
| --- | --- | --- |
| Windows 10 and 11 | [docs/development/windows.md](docs/development/windows.md) | Everything: development, tests, installer (`pnpm package:win`) |
| Linux | [docs/development/linux.md](docs/development/linux.md) | Development, tests (the CI runs here) and the `.deb` for Ubuntu (`pnpm package:linux`), which refuses to start until its security review |
| macOS 15 or later (Apple silicon) | [docs/development/macos.md](docs/development/macos.md) | Development, tests (CI runs them on macOS) and a test-build DMG (`pnpm package:mac`) |

The same tools everywhere: Git, Node.js **22** (`.nvmrc`; Node 23+ breaks Electron's install),
pnpm 9.12.0 (through corepack, pinned in `package.json`) and uv 0.12.22 or newer (installs Python
3.12; `required-version` in `pyproject.toml`: an older uv refuses to run here). Then:

```bash
uv sync --frozen --all-packages --all-extras    # Python 3.12 + packages exactly from uv.lock
pnpm install --frozen-lockfile                  # Node packages exactly from pnpm-lock.yaml (includes Electron)
pnpm check:all                                  # everything CI runs; must end green
```

## Everyday commands

| Command | What it does |
| --- | --- |
| `pnpm check:all` | Everything CI runs (Python + TypeScript) |
| `pnpm check:py` / `pnpm check` | Python half / TypeScript half |
| `uv run aios-backend routes` | List API routes |
| `uv run aios-backend openapi` | Regenerate `contracts/local-api/openapi.json` (CI checks it is current) |
| `pnpm build:backend` | `build/out/backend/` and `build/out/evidence-writer/` (PyInstaller) |
| `pnpm package` | Package this machine's build target (`build/package.py`); `pnpm package:win` for Windows |
| `pnpm sbom` | CycloneDX SBOM in `build/out/sbom/` |
| `uv run python tools/release/dependency_scan.py` | Python dependency scan |

### Database (chats.db)

Dev database: `services/backend/.dev/chats.db` (fixed dev key, throw-away data).

| Command | What it does |
| --- | --- |
| `uv run aios-backend migrate` | Create or upgrade the dev database (backs it up first) |
| `uv run aios-backend makemigrations -m "add tags"` | After editing `db/models.py`: write the next numbered migration; review it |
| `uv run aios-backend showmigrations` / `downgrade -1` | List migrations / undo the newest |
| `uv run aios-backend check` | Opens with its key, SQLCipher version, at head, models match migrations |
| `uv run aios-backend sql "SELECT * FROM settings"` | One SQL statement on the encrypted dev database |
| `uv run aios-backend reset-db --yes` | Delete the dev database |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ERR_PNPM_UNSUPPORTED_ENGINE` | Wrong Node version. Switch to Node 22 (`fnm use 22`), check `node -v` |
| "Electron is not installed correctly" | It was installed with Node 23+. Switch to Node 22, delete every `node_modules` folder, `pnpm install` |
| `pnpm dev:ui` exits at once | Port 5173 is taken (an old Vite). Close it |
| `pnpm dev:backend`: address in use | Port 8765 is taken. Close the old backend or run `uv run aios-backend serve --port 8770` |
| Electron says `import "electron"` failed | Something set `ELECTRON_RUN_AS_NODE` (VS Code does). `pnpm dev:desktop` clears it; when starting Electron another way, clear it yourself |

OS-specific problems are in each OS's guide.

## Repository layout

| Path | What it is |
| --- | --- |
| `apps/desktop/` | Electron main + preload: launch token, starts the backend, IPC, auto-update, installer config ([README](apps/desktop/README.md)) |
| `apps/ui/` | React renderer (Vite, Tailwind). One folder per feature in `src/features/` ([README](apps/ui/README.md)) |
| `packages/ts/bridge-contract/` | Types + zod schemas of the `window.aios` bridge ([README](packages/ts/bridge-contract/README.md)) |
| `packages/ts/config/` | Shared tsconfig and eslint rules (renderer: no network, no Node) |
| `services/backend/` | The backend program: `aios_backend/` (FastAPI app: `main.py`, `routes.py`, `config.py`, `cli.py`, `__main__.py`, one package per feature in `apps/`) and `db/` (chats.db) ([README](services/backend/README.md)) |
| `services/evidence-writer/` | The evidence writer: its own process, the only one that opens `evidence.db` (hash chain, signed checkpoints, export; ADR 0014) |
| `packages/py/aios-common/` | Token handshake, loopback/token middleware, keystore, content-free logging, canonical JSON, paths, the platform layer ([README](packages/py/aios-common/README.md)) |
| `apps/verifier-cli/` | `aios-verify`: checks an evidence export on its own; shares no code with the rest ([README](apps/verifier-cli/README.md)) |
| `contracts/` | The six versioned contracts (process IPC, evidence wire format, recovery package, model catalogue, project package, network allowlist) with golden vectors, and the generated OpenAPI file ([README](contracts/README.md)) |
| `catalogue/` | The unsigned draft of the model catalogue (A-04) and its manifests ([README](catalogue/README.md)) |
| `build/` | Build targets, packaging, engine builds (llama.cpp, whisper.cpp), PyInstaller specs, SQLCipher pins; OS-specific installer and signing files in `build/platforms/<os>/` ([README](build/README.md)) |
| `tools/` | Test runner, contract vector generators, catalogue tools, benchmarks, drills, release (SBOM, update feed) |
| `tests/` | Cross-process suites: the real engine, whisper-server, repository security checks |
| `licenses/` | Third-party and model licences shipped with the app |
| `docs/` | [Developer Brief](docs/AIOS-Developer-Brief.md) (start here), ADRs ([docs/adr/](docs/adr/): why each major choice was made), platform layer, [local inference and chat rules](docs/local-inference-and-chat.md), GitHub setup, operations, pilot guide, gap log; finished work logs in [docs/archive/](docs/archive/) |

Rules every change follows: [CLAUDE.md](CLAUDE.md). CI: `.github/workflows/`. How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md).
Security problems: report them privately, as described in [SECURITY.md](SECURITY.md).
Server-side GitHub settings: [docs/github-setup.md](docs/github-setup.md).

## Project contacts (A-02)

The technical reviewer and the deputy are the members of the GitHub team
`@tryaios-dev/security-reviewers`, which `.github/CODEOWNERS` names on every security-relevant path.

| Role | Who |
| --- | --- |
| Technical and security reviewer (2-working-day turnaround) | [developer-rpma](https://github.com/developer-rpma) |
| Deputy reviewer | not named yet |
| Product owner (scope decisions) | [arbaz07](https://github.com/arbaz07) |
| IT contact (proxy, certificates, hosting) | not named yet |
| Legal contact (gates L1-L7) | not named yet |

If the reviewer and the deputy are both unavailable, security-relevant work is parked, never merged unreviewed.

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). Copyright 2026 The AIOS Authors.
Bundled third-party software and models keep their own licences ([licenses/](licenses/README.md)).
