# Sovereign AIOS Local: Developer Brief

Phase 1a MVP — architecture, repository, local setup and working rules.

| Item | Detail |
|---|---|
| Version | 0.2 (FastAPI backend, week 1) |
| Date | 26 October 2026 |
| Audience | Developers joining the Phase 1a build |
| Source documents | Master Product & Implementation Specification v1.0; MVP Product & Implementation Specification v1.0 |
| Repository | `D:\aios_desktop` (to be pushed to the self-hosted GitLab) |

> **How to use this brief**
>
> It explains how the two specifications became this repository, so you can find your way and start building. It does not replace the specifications: when this brief and a specification disagree, the specification wins, and the Master wins over the MVP.
>
> IDs such as M-15, AC-17, FR-30 or SR-08 refer to the specifications. Look them up there for the full text.

## 1 What we are building

Sovereign AIOS Local, Phase 1a: a Windows 11 desktop application that a standard user installs with one signed Setup.exe. It runs an AI model on the user's own machine, keeps every project and conversation in an encrypted store, records what happened in a verifiable evidence log, and sends nothing off the device unless the user explicitly asks.

The MVP exists to prove four things at once:

- The hard practical problems are solved: one-step install, a bundled inference engine, model delivery, encrypted storage with real recovery.
- The product's defining ideas are present from the first build: projects with a classification, evidence by design, an explicit disclosure boundary.
- The architecture extends into Phase 1b without rewriting data, evidence or recovery material.
- An internal pilot group of 5 to 10 people finds it useful.

> **What the MVP does not claim**
>
> It uses application-level controls only. It does not protect against other software running as the same Windows user, it records classifications but does not enforce them, and it is not for Restricted production or regulated data. OS isolation, default-deny egress and policy gates arrive in Phase 1b.

### 1.1 Plan in one table

| Milestone | Target | Planning date | Exit check |
|---|---|---|---|
| M1 Signed installer spike | End of week 1 | Week 2 | Signed Setup.exe installs on a clean VM and returns one local answer |
| M2 Vertical slice | Week 3 | Week 4 | Store, Recovery Package, restore, continuation event, independent verification |
| M3 Persistence | Week 4 | Week 6 | Projects and conversations persist; evidence events carry commitments |
| M4 Model delivery | Week 5 | Week 7 | Fresh install downloads and verifies a model end to end |
| M5 Context, search, packages | Week 6 | Week 8 | 100-message chat in budget; search; golden packages import |
| M6 Evidence export | Week 7 | Week 10 | Export verifies; flagged company provider works in the lab |
| M7 Release candidate | Week 10 | Week 14 | All of MVP Section 13 passes on the hardware matrix |
| M8 Pilot sign-off | Week 12 | Week 17 | Pilot assessment written |

## 2 Architecture

### 2.1 Processes on the user's PC

Three of our processes run on the device, plus the inference engine as a child of the backend. Every service binds to 127.0.0.1 only.

| Process | Built from | Owns | Never does |
|---|---|---|---|
| Electron main | `apps/desktop/src/main` | Window, per-launch token, starting backend.exe, forwarding IPC to the backend, auto-update | Hand the token to the renderer; talk to a model |
| React renderer | `apps/ui` | Every screen: projects, chat, models, evidence, settings | fetch, Node, electron, holding any token. Its only door is `window.aios` |
| backend.exe | `services/backend` (FastAPI on uvicorn; SQLAlchemy + Alembic) | Local API, gateway module, provider router, chat service, context builder, model and process manager, storage in chats.db | Open evidence.db |
| evidence-writer.exe | `services/evidence-writer` (FastAPI; SQLAlchemy + Alembic) | evidence.db: hash chain, signed checkpoints, export manifests, continuation events | Accept unauthenticated intents |
| llama-server.exe | llama.cpp CPU and Vulkan builds (`build/llama`) | Running the model on loopback with a random port and key, inside a Windows Job Object | Read files or call tools |

### 2.2 Trust path of one chat message

A message travels down this path; tokens stream back up the same way over server-sent events.

1. Renderer calls `window.aios.chat.send(...)` (the preload bridge, typed by `@aios/bridge-contract`).
2. Electron main zod-validates the input in `apps/desktop/src/main/ipc/chat.ts` and calls the backend with `Authorization: Bearer <token>`.
3. Backend chat service saves the user message, asks the context builder for the exact message list within the model's token budget, and gets back the canonical bytes of that context.
4. Provider router picks Local (or Company only after explicit confirmation) and calls the gateway module's OpenAI-compatible endpoint.
5. Gateway calls llama-server on loopback with the derived engine key.
6. The answer is saved with provider, model, status and token counts. An evidence intent with separate input and output commitments goes to the evidence writer, which appends it to the chain.

### 2.3 Start-up and the per-launch token

Defined in `contracts/process-ipc/v1/spec.md` (Process and IPC Contract v1):

- Electron main generates a 32-byte random token in memory (`apps/desktop/src/main/backend/token.ts`).
- It starts backend.exe with no token in argv or environment, writes one JSON line on stdin, then closes stdin.
- The backend reads it (`aios_common.handshake`), backs up and migrates chats.db, starts the API and gateway on loopback, and prints one `READY {api_port, gateway_port}` line.
- The backend derives separate tokens for the evidence writer and the engine (HMAC per purpose). Every request without the right bearer token is rejected.

### 2.4 Data on disk

| Location | Contents |
|---|---|
| `%LOCALAPPDATA%\Programs\SovereignAIOS\` | Program files; replaced on every update |
| `%LOCALAPPDATA%\SovereignAIOS\data\chats.db` | SQLCipher database: projects, conversations, messages, summaries, models, providers, settings, FTS5 index |
| `...\data\evidence.db` | Evidence Wire Format v1: stream, events, checkpoints. Written only by the evidence writer |
| `...\data\recovery.pkg` | Recovery Package v1: DB key and signing key wrapped under an Argon2id key derived from the recovery key |
| `...\models\*.gguf` | Installed models, verified against the signed catalogue |
| `...\backups\`, `...\logs\` | Backup before every migration; content-free logs, 14 days or 20 MB |
| Windows Credential Manager | Database key, evidence signing key, company API key if enabled |

> **Backend stack (ADR 0004)**
>
> Both Python executables are FastAPI apps on uvicorn, as the specifications say. Data access is SQLAlchemy 2.0; schema changes are numbered Alembic migrations that run automatically at start-up after a backup of chats.db. chats.db is SQLCipher; evidence.db is append-only (ORM guard plus database triggers).
>
> backend.exe serves two separate FastAPI apps: the local API (launch token) and the OpenAI-compatible gateway (derived token), each on its own loopback port. The gateway port cannot reach API routes.
>
> Every database and server command is in the companion document [AIOS-Backend-Commands.md](AIOS-Backend-Commands.md).

## 3 Repository map

One monorepo (ADR 0001): a uv workspace for Python and a pnpm + Turborepo workspace for TypeScript, with `contracts/` at the root as the source of truth for both languages.

| Path | What it is | Spec component |
|---|---|---|
| `contracts/` | Six versioned contracts with JSON schemas, specs and golden vectors; `local-api/openapi.json` | 1.2, 9.2–9.6 |
| `services/backend/` | backend.exe: FastAPI. `main.py` builds the API and gateway apps; `cli.py` is the aios-backend command | 5.1 backend, gateway, router, chat, storage |
| `services/backend/aios_backend/domain/` | Business rules with no FastAPI, no SQLAlchemy and no network: classification, provider rules, token budget, tiers | 11.2, 11.3, M-04 |
| `services/backend/aios_backend/apps/` | One folder per area, named like its UI feature folder (`repository.py` holds the database access), each with `router.py`, `schemas.py`, `service.py` and `models.py` where it owns tables. Today (layout only): chat, evidence, models, projects, search, settings and setup, one per UI feature. Planned later: projects, conversations, chat, context, providers, gateway, engine, catalogue, hardware, search, portability, recovery, evidence_client, preferences, system | 5.1 |
| `services/backend/db/` | Separate top-level package next to aios_backend, imported as `db.*`: SQLAlchemy base and sessions (DbSession), `sqlcipher/` engine (the only place sqlcipher3 is imported), `registry.py`, `migrate.py`, numbered Alembic migrations in `migrations/versions/` | ST-01, M-18 |
| `services/backend/aios_backend/config/` | `settings.py` with the desktop, dev and test profiles; `allowlist.py` | M-22 |
| `services/backend/aios_backend/net/` | The only place httpx is used; enforces the network allowlist | M-22 |
| `services/evidence-writer/` | evidence-writer.exe: chain, checkpoints, export, continuation, append-only triggers | GV-01, M-11, M-12 |
| `packages/py/aios-wire/` | Canonical JSON, domain tags, hashing; pure, no I/O | 9.2 |
| `packages/py/aios-common/` | Content-free logging, keystore, handshake, loopback/token ASGI middleware, paths | SR-07, FR-30, SR-08 |
| `apps/desktop/` | Electron main + preload, IPC handlers, updater, electron-builder config | 5.1 Electron main |
| `apps/ui/` | React + Vite renderer; one folder per feature in `src/features/` | 5.1 renderer |
| `apps/verifier-cli/` | aios-verify: independent verifier; reads only `contracts/` | GV-02, M-13 |
| `packages/ts/bridge-contract/` | Types and zod schemas of `window.aios` | M-19 |
| `packages/ts/api-types/` | Types generated from openapi.json | 9.3 |
| `packages/ts/config/` | Shared tsconfig and eslint rule sets (renderer and verifier bans) | CLAUDE.md |
| `build/` | PyInstaller specs, llama.cpp manifest, installer assets, signing hooks | 10.1 |
| `tools/` | Test runner, contract checks, OpenAPI export, vector generators, release steps | 12 |
| `tests/` | Cross-process suites: e2e (Playwright), restore drill, hardware matrix, security | 12 |
| `docs/` | ADRs, contract notes, gap log, pilot guide, threat model, this brief | — |

## 4 Invariants and how they are enforced

These come from MVP Section 5.3 and live in CLAUDE.md. Never violate them; CI is set up to catch most violations.

| Invariant | Enforced by |
|---|---|
| The UI never calls a model. `apps/ui` has no fetch, Node built-ins or electron; its only door is `window.aios` | eslint `packages/ts/config/eslint.renderer.js`; strict CSP; security tests |
| No silent Local → Company transfer | `domain/provider_rules.py` + tests; confirmation dialog (AC-15) |
| Secrets only in Credential Manager and recovery.pkg | import-linter (keyring only in `aios_common.keystore`); `tests/security/test_repo_secrets.py`; artefact scans (AC-20) |
| Token generated in Electron main, sent over stdin, never argv/env/logs/files | Process and IPC Contract v1; `token.test.ts`; process inspection (AC-10) |
| Only the evidence writer opens evidence.db; backend settings declare one database | import-linter independence contract; `tools/checks/no_evidence_db_in_backend.py` (AC-14) |
| Logs contain no content | ContentFreeFormatter in `aios_common.logging`; `test_logging.py` |
| Frozen contracts only gain optional fields | `tools/checks/frozen_contracts.py` + golden vectors in CI |
| `apps/verifier-cli` shares no code with the rest of the repo | eslint `eslint.verifier.js` (no `@aios/*`, no `services/`) |

### 4.1 Python import boundaries (pyproject.toml)

- Backend and evidence writer never import each other.
- `domain/` imports no FastAPI, no SQLAlchemy, no network.
- sqlcipher3 only in `db/sqlcipher`; httpx only in `net/`; keyring only in `aios_common.keystore`.
- Routers (`apps/*/router.py`) never import SQLAlchemy, the DB driver, network or subprocess; they take `session: DbSession` and call `service.py`. Process spawning only in `apps/engine` and `apps/evidence_client`.

Check them any time with `uv run lint-imports`.

## 5 Contracts

A contract is frozen when a `FROZEN` file is added to its `v1/` folder and its golden vectors are in CI. After that only new optional fields are accepted; a semantic change needs a new version and an ADR.

| Contract | Folder | Freezes | Owner of the code |
|---|---|---|---|
| Process and IPC v1 | `contracts/process-ipc/v1` | Week 1 | Electron main, backend, writer |
| Evidence Wire Format v1 | `contracts/evidence-wire-format/v1` | Week 2 | Writer (Python) and verifier (TypeScript) |
| Recovery Package v1 | `contracts/recovery-package/v1` | Week 2 | Backend recovery app |
| Model Catalogue v1 | `contracts/model-catalogue/v1` | Week 4 | Backend catalogue app, `tools/catalogue/sign.py` |
| Project Package v1 | `contracts/project-package/v1` | Week 6 | Backend portability app |
| Network allowlist v1 | `contracts/network-allowlist/v1` | Fixed in the 1a build | `backend/net`, `config/allowlist.py` |
| Local API | `contracts/local-api/openapi.json` | Not frozen; drift-checked | Generated from FastAPI (`aios-backend openapi`) |

> **State today**
>
> All six contracts are drafted (schemas and specs) but none is frozen yet, and the golden vector folders are empty. The verifier's vector test is a placeholder. Generating and freezing the evidence and recovery vectors is the first job of week 2.
>
> The network allowlist still uses placeholder hosts (models.example.eu, updates.example.eu) until Phase 0 decides the real EU mirror and update feed.

## 6 Local setup on Windows 11

### 6.1 Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Node.js | 22 LTS (`.nvmrc`) | Node 23 and later break Electron's binary extraction during install |
| pnpm | 9.12.0 | `corepack enable` or `npm i -g pnpm@9.12.0` |
| uv | 0.5 or later | Python package manager; also installs Python 3.12 |
| Python | 3.12 | Installed by uv; the system Python version does not matter |
| Git | any | Repository lives on the self-hosted GitLab |

### 6.2 Install

Run in PowerShell from the repository root.

```powershell
# 1. uv (once per machine)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"   # or open a new terminal

# 2. Python 3.12 and the Python workspace (dev tools + PyInstaller)
uv python install 3.12
uv sync --all-packages --all-extras

# 3. TypeScript workspace
pnpm install

# 4. Prove it works: everything should end green
pnpm check:all
```

### 6.3 Daily commands

| Command | What it does |
|---|---|
| `pnpm check:all` | Everything CI runs on every change |
| `pnpm check:py` | ruff, import boundaries, mypy, pytest for all Python packages |
| `pnpm check` | TypeScript typecheck, eslint, vitest (Turborepo) |
| `uv run python tools/run_tests.py` | Python tests only |
| `uv run ruff format .` | Format Python |
| `uv run lint-imports` | Architecture boundaries |
| `pnpm --filter @aios/ui dev` | Renderer alone in a browser (no `window.aios` there) |
| `pnpm gen:api-types` | Export OpenAPI from FastAPI and regenerate `@aios/api-types` |
| `pnpm --filter @aios/verifier-cli test:vectors` | Verifier against the golden vectors |
| `pnpm --filter @aios/desktop test:security` | Desktop security tests |
| `pnpm build:backend` | PyInstaller: `build/out/backend/backend.exe` and `build/out/evidence-writer/evidence-writer.exe` |
| `pnpm build` | Build all TypeScript packages |
| `pnpm --filter @aios/desktop dev` | Run the desktop app (after build:backend and build) |
| `pnpm package:win` | Exe files + TS build + NSIS installer (signing runs in CI) |
| `pnpm e2e` | Playwright end-to-end tests |

### 6.4 Backend on its own

`aios-backend` and `aios-evidence-writer` replace Django's `manage.py`. They work on the dev database (`services/*/.dev/`) or, with `--profile test`, the test one. The full list with explanations is in [AIOS-Backend-Commands.md](AIOS-Backend-Commands.md).

```powershell
uv run aios-backend migrate                        # create / upgrade the encrypted dev chats.db
uv run aios-backend check                          # key works, at head, models match migrations
uv run aios-backend serve                          # API on :8765, gateway on :8766, prints a dev token
uv run aios-backend makemigrations -m "add tags"   # after changing a models.py
uv run aios-evidence-writer migrate                # the same commands exist for evidence.db
```

### 6.5 Troubleshooting

| Symptom | Fix |
|---|---|
| `pnpm install` fails in the Electron step with ECONNRESET | Network blip while downloading Electron; run `pnpm install` again |
| Electron: "failed to install correctly" | Use Node 22; delete `%LOCALAPPDATA%\electron\Cache` and node_modules; `pnpm install` |
| Electron starts but behaves like plain Node | `ELECTRON_RUN_AS_NODE` is set (common in VS Code terminals): `Remove-Item Env:ELECTRON_RUN_AS_NODE` |
| uv not found | Add `%USERPROFILE%\.local\bin` to PATH or open a new terminal |
| `pnpm build:backend` fails with "No module named pyinstaller" | Run `uv sync --all-packages --all-extras` (PyInstaller is the backend's build extra) |
| Ruff reports thousands of errors in build/out | Old PyInstaller output outside the excluded folder; delete `build/backend` and `build/evidence-writer` if present |
| table ... already exists on migrate | A database left from the Django scaffold: `uv run aios-backend reset-db --yes`, then migrate |
| Desktop app: "database key missing from keystore" | Expected today; see Section 8 |

## 7 How we work

### 7.1 Tests first

- Every acceptance criterion AC-01 to AC-23 exists as a failing test before the feature: `test_ac_XX_*` in Python, `ac-XX` in the TypeScript test name.
- Business rules go in `services/backend/aios_backend/domain/` and are unit-tested there. Routers stay thin.
- Every IPC handler in `apps/desktop/src/main/ipc/` zod-validates input before calling the backend.
- One UI feature is one folder in `apps/ui/src/features/`.

### 7.2 Merge requests

- A backend API change, the regenerated openapi.json, `@aios/api-types` and the UI change land in the same merge request.
- A contract change uses the contract-change MR template and needs an ADR in `docs/adr/`.
- Security-relevant paths (listed in `.gitlab/CODEOWNERS`: contracts, evidence writer, database layer, token middleware, app factories, error handling, net, settings, engine, gateway, recovery, evidence client, desktop main and preload, verifier, bridge contract, build, CI) need the technical reviewer. Two-working-day turnaround; if the reviewer is unavailable, work is parked, never merged unreviewed.

### 7.3 CI pipeline

GitLab CI (`.gitlab-ci.yml` + `.gitlab/ci/`): stages lint → unit → contracts → build → package → security → e2e → release. Python and TypeScript run in parallel; the Windows package job needs both. Linux runs unit tests from week 1 and the full backend build from week 5 (AC-23).

### 7.4 Working with Claude Code

CLAUDE.md at the root holds the invariants, boundaries and working rules. Claude Code reads it automatically. Write the failing acceptance test first, then let Claude Code implement against it; review security-relevant output as carefully as human code.

## 8 Current state and next steps

### 8.1 Verified on 26 October 2026

| Check | Result |
|---|---|
| uv sync, pnpm install | Installed (Python 3.12.15, Node 22 recommended) |
| ruff, import-linter (6 contracts) | Pass |
| pytest (wire, common, backend, writer) | 39 tests pass (4 + 28 + 7) |
| mypy strict | Pass (133 files) |
| TypeScript typecheck, eslint, vitest | 17 Turborepo tasks pass |
| aios-backend migrate, check, downgrade base; serve answered real HTTP calls | Pass; SQLCipher 4.19 under SQLAlchemy, FTS5 works (week-2 risk retired) |
| OpenAPI export and api-types generation | Pass |
| pnpm build:backend | Both exe files build |
| Desktop dev run | evidence-writer.exe migrates and reports READY; backend.exe completes the stdin handshake, then stops at the missing database key (expected) |

### 8.2 Changes made in week 1

The ones in security-relevant paths need the technical reviewer's sign-off before they merge.

| Change | Detail | Reviewer |
|---|---|---|
| Backend and evidence writer moved from Django to FastAPI (ADR 0004) | SQLAlchemy models, numbered Alembic migrations, aios-backend / aios-evidence-writer CLIs, API and gateway as separate apps; Projects list/create built tests-first as the reference endpoint | Yes |
| Backup restored when a migration fails | M-18 asks for this; the Django version only took the backup. Covered by `test_m18_failed_migration_restores_the_backup` | Yes |
| No empty chats.db on a missing key | The key is checked before SQLite opens the file, so a failed first start leaves nothing behind | Yes |
| Content-free API contract | 422 errors are `{"error": ...}` and the published OpenAPI says so; FastAPI's default echoes the input | Yes |
| UTC timestamps | Timestamps read back from SQLite are timezone-aware UTC | No |
| Shared token middleware | The loopback + bearer check lives once in `aios_common.asgi_auth`, used by both services | Yes |
| PyInstaller specs | Ship the Alembic migration files; include aios_common and aios_wire | Yes |
| `apps/desktop/src/main/updater.ts` | Import electron-updater via its default export (CommonJS) | Yes |
| Build script, ruff, mypy | build:backend with `--noconfirm` and a work folder under build/out; mypy added to check:py | Yes (build/) |

### 8.3 What to build next

1. **Store creation (M-15, AC-17).** On first run: generate the SQLCipher key and the Ed25519 signing key, put them in Credential Manager, write recovery.pkg, show the recovery key once, record store_created, recovery_package_written and recovery_key_issued evidence events. Write the AC-17 tests first. This is what the desktop run is waiting for.
2. **Freeze Process and IPC v1 (week 1).** Fill `token-handshake.schema.json` (it is still an open schema) and add FROZEN.
3. **Golden vectors (week 2).** Generate valid, altered, truncated, branched and unknown-signer evidence vectors and the reference Recovery Package with `tools/vectors/`; freeze both contracts; make the verifier vector test real.
4. **Signed installer spike (M1).** Needs the validated signing capability from Phase 0 and a clean Windows 11 VM.
5. **Restore drill (M2, week 3).** Clean profile, backup + recovery key → store opens, continuation event under a new epoch, export verifies.
6. **Real allowlist hosts.** Replace the placeholder mirror and update-feed hosts once Phase 0 decides them.
7. **Git.** The folder is not a Git repository yet. Run `git init`, commit, and push to the GitLab project so CI starts running.

## 9 Glossary

| Term | Meaning |
|---|---|
| Local / Company | Local: the engine on the user's device. Company: the organisation's own server; lab only, behind a flag, in the MVP |
| Classification | Restricted (default), Internal or Public. Recorded on every project, conversation, message and summary; enforced from Phase 1b |
| Gateway | The only inference endpoint on the device: an OpenAI-compatible module inside the backend on loopback |
| Evidence log | Append-only, hash-chained events with signed checkpoints, under Evidence Wire Format v1 |
| Commitment | A hash binding an event to the exact model input or output without storing the content |
| Stream, epoch | One evidence log with a stable identity; the epoch increments on restore or key rotation |
| Branch | Two valid continuations of one evidence tip, for example after a restore while the old device kept writing |
| Recovery Package / key | The file that makes a backup restorable on a clean device, unlocked by the recovery key shown once |
| Project Package | The versioned ZIP export format for a project, with checksums and golden packages in CI |
| M-xx / AC-xx | MVP requirements / MVP acceptance criteria |
| RG-xx / G0–G2 | Release gates / approval tiers (Master specification). Never confuse them |
