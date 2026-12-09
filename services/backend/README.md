# Backend: FastAPI (`services/backend`) + database (`chats.db`)

`backend.exe` is a local FastAPI server. Only Electron main talks to it, over `127.0.0.1` with
a per-launch token. It owns one database, `chats.db`, encrypted with SQLCipher.

## How the backend runs

```text
Electron main ──stdin {token, api_port}──►  backend.exe (__main__.py)
                                              1. read handshake (token never in argv/env)
                                              2. load the desktop profile, content-free logging
                                              3. back up chats.db, run migrations
                                              4. serve FastAPI on 127.0.0.1
Electron main ◄──stdout  READY {"api_port": N}──┘
Electron main ──HTTP + Authorization: Bearer <token>──►  routes ──► services ──► chats.db
```

- `aios_common.asgi_auth.LoopbackTokenMiddleware` rejects anything that is not loopback or has
  the wrong token.
- Error bodies are a code only (`{"error": "store_locked"}`), never user input.
- Logs never contain message text, prompts, tokens or keys (`aios_common.logging`).

Profiles (`config.py`): `desktop` (shipped, forced by `__main__`), `dev` (`aios-backend serve`,
fixed dev key, `/health` and `/docs` open) and `test` (pytest, temp folder).

## How the database works

```text
route ──Depends(get_session)──► Session ──► SQLAlchemy engine ──► sqlcipher3 ──► chats.db (encrypted file)
                                                     ▲
                              PRAGMA key on every new connection; key from Windows Credential Manager
```

| Piece | File | Role |
| --- | --- | --- |
| Engine | `db/sqlcipher/__init__.py` | The only module that imports `sqlcipher3`. Applies the 256-bit key on each connection |
| Key | `db/session.py` + `aios_common.keystore` | Desktop: key in Credential Manager (`AIOS` / `db-key`), created on first start. If `chats.db` exists without its key, it stays locked (`/health` → `locked`) |
| Sessions | `db/session.py` | `Database` (one per process). Routes get `db: Db` or `session: DbSession`: one session per request, committed on success, rolled back on error |
| Tables | `db/models.py`, `aios_backend/apps/*/models.py` | SQLAlchemy models on the shared `Base` (`db/base.py`) |
| Registry | `db/registry.py` | Imports every models module so Alembic and tests see all tables |
| Migrations | `db/migrations/versions/` | Numbered Alembic files; run at startup after a backup. Never edit an applied one |

Only `chats.db` is declared here. The evidence log (`evidence.db`) belongs to the separate
evidence writer and is never opened by this backend.

## Code layout (`services/backend`)

Two Python packages sit side by side, with no `src/` folder. Both ship in the `aios-backend`
distribution (`pyproject.toml`) and in `backend.exe` (`build/pyinstaller/backend.spec`).

```text
aios_backend/          the API (import as aios_backend.*)
  __main__.py          backend.exe entry: handshake, migrate, serve, READY line
  main.py              App factory: logging, error handlers, routers, token middleware
  config.py            Settings and the three profiles
  cli.py               aios-backend: serve, serve-e2e, migrate, makemigrations, check, openapi, sql, …
  routes.py            System routes (/health)
  errors.py            AppError: what services raise; main.py returns {"error": code}
  deps.py              Shared FastAPI dependencies (AppSettings)
  gateway/             OpenAI-compatible inference gateway (security-relevant path)
  providers.py         Provider router: chat's only way to a model, through the gateway
  local.py             Local provider: answers, token counts, engine start/benchmark/unload
  company.py, company_config.py   Company provider: an OpenAI-compatible company server (G-06)
  linked.py, linked_config.py     Linked cloud models (Claude, ChatGPT, Gemini, DeepSeek, Kimi, Mistral, Perplexity, fal.ai video)
  prices.py            Providers' dated list prices (provider_prices.json, newer copy from the feed)
  prompting.py         The system prompt each provider puts in front of a conversation
  privacy/             Prompt masking for linked cloud models (below)
  retrieval.py         The pages of a long document that answer a question (BM25, page references)
  digests.py           Background notes and overview of each knowledge document
  engine/              llama-server launcher and process manager (one model at a time, GPU to CPU)
  voice/               whisper-server launcher and manager, speech model, languages (ADR 0016)
  media/               Picture and video sources: company server, fal.ai queue
  net.py               The one door to the network: every hop checked against the allowlist
  origin.py            Model files from Hugging Face at a pinned revision (resumable)
  runtime.py           The answer being generated now, and background summary jobs
  components.py        Process states reported on /health
  apps/                One package per feature, named like apps/ui/src/features
    chat/              Conversations and messages, context packing, summaries, masking records
    evidence/          Evidence log as the app shows it
    knowledge/         My secure knowledge: copy in, read (reader.py), list, retry, remove
    media/             Pictures and videos: make, follow, keep encrypted, save, cancel, delete
    models/            Model manager, catalogue, downloads, offline package, hardware, engine
    projects/          Workspaces, projects, classification, packages
    resources/         Link and unlink cloud models, spending limit, prices
    search/            Search across projects
    settings/          Settings, masking settings and words, the network allowlist, system info
    setup/             First run (store, recovery key), backup, new recovery key and restore
    skills/            Skills that shape an answer (catalogue.py) and .aios-skill files
    voice/             Dictation sessions and recordings to text
db/                    chats.db (import as db.*): engine, sessions, base, models, registry, migrations
  models.py            The shared tables (projects, conversations, messages, summaries, outbox)
  outbox.py            record(): queue a content-free evidence event in the caller's transaction
  lookups.py           One-value reads/writes of another app's table in plain SQL (default model)
tests/                 pytest suite (pytest.ini puts this folder on the path)
alembic.ini            Plain `alembic` access to db/migrations
.dev/                  Dev database and log (not committed)
```

`aios_backend` imports `db` for sessions and migrations; `db` imports only
`aios_backend.config` (for `Settings`).

### Apps

Each backend app mirrors its UI feature folder and has the same five modules. An app may add
helper modules with pure logic (no HTTP, no database), such as `projects/package.py`.

| Module | Holds | May import |
| --- | --- | --- |
| `router.py` | HTTP endpoints. Thin: validate, call the service, return a schema | `service`, `schemas` |
| `schemas.py` | Pydantic request/response bodies, the shape the UI gets through the bridge | — |
| `service.py` | The app's rules; raises `AppError("code", status)` | `repository`, `schemas` |
| `repository.py` | Reads and writes `chats.db` through the session | `models`, `db.*` |
| `models.py` | Tables only this app uses (setup: `store_identity`, `setup_state`; settings: `settings`; models: `installed_models`, `hardware_profile`). Shared tables are in `db/models.py` | `db.base` |

Not in this build: the EU model mirror (downloads come from the model's publisher on Hugging
Face, `origin.py`) and a signed catalogue (I-01). The company provider is present, but it is off
until an operator configures a server ([docs/operations/company-server.md](../../docs/operations/company-server.md)).
Until then, Company conversations answer `company_unreachable`.

| Backend app | Endpoints | Notes |
| --- | --- | --- |
| `apps/setup` | `GET /setup/status`, `POST /setup/store`, `POST /setup/project`, `POST /setup/complete`, `POST /recovery-key`, `PUT /backup/location`, `POST /backup`, `POST /restore` | Store creation writes `recovery.pkg` (Recovery Package v1, `recovery_package.py`) and returns the recovery key once. Restore unwraps the package, checks the backup belongs to it, then swaps `chats.db` and the keys, all or nothing. State in `store_identity` and `setup_state` |
| `apps/projects` | `GET/POST /workspaces`, `PATCH /workspaces/{id}`, `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}`, `POST /projects/{id}/reclassify`, `PUT /projects/{id}/company-ai`, `POST /projects/{id}/export`, `POST /projects/import` | Lowering a class makes a reviewed copy (M-04). Project Package v1 in `package.py`, with every ZIP and checksum rule of the contract |
| `apps/chat` | `GET/POST /projects/{id}/conversations`, `PATCH/DELETE /conversations/{id}`, `POST /conversations/{id}/provider`, `GET/POST /conversations/{id}/messages` (and `/messages/stream`, Server-Sent Events), `POST /conversations/{id}/regenerate` (and `/stream`), `POST /conversations/{id}/stop`, `POST /conversations/{id}/continue-locally`, `GET /conversations/{id}/summary`, `/conversations/{id}/masking/…`, `GET /providers/status` | Providers are `local`, `company` and `resource` (a linked cloud model); leaving Local needs the confirmation flag. Answers come from an `AnswerSource` (`answers.py`): in `backend.exe` the provider router, which reaches the local model through the gateway; tests use a fake. Each request is the latest summary plus the newest messages that fit, counted with the engine's tokenizer when the model is loaded (else characters / 3.5 with a 20% margin); the summary is refreshed in the background after the answer. A conversation whose model was removed answers `409 model_missing` (the app asks which model carries on). Commitments per Evidence Wire Format v1 §8 |
| `apps/search` | `GET /search?q=` | Substring match over messages, newest first, at most 60 hits |
| `apps/evidence` | `GET /evidence`, `GET /projects/{id}/evidence`, `GET /evidence/status`, `POST /evidence/export` | Lists the outbox. The evidence writer (`services/evidence-writer`, its own process) chains and signs the events; while it is down they stay pending and export returns `503 writer_unavailable` |
| `apps/settings` | `GET/PATCH /settings`, `POST /settings/update-check`, `GET /system/network`, `GET /system/info`, `POST /system/support-bundle`, `GET/PATCH /settings/masking`, `GET/POST/DELETE /workspaces/{id}/masking-terms` | One typed row in `settings`. The support bundle zips the log folder only, never databases or keys. Electron main's updater records each check result. A test keeps the allowlist equal to `contracts/network-allowlist/v1` |
| `apps/models` | `GET /models/catalogue`, `GET /models`, `POST /models/import`, `POST /models/download/{entry_id}`, `DELETE /models/{id}`, `GET /system/hardware`, `GET /engine/status` | Catalogue from `catalogue_dev.json` (unsigned until I-01; equal to the UI's, a test checks). Entries are real published files (MiniCPM5 2B small, Ornith 1.5 9B medium) with real size and SHA-256. Import installs a .gguf only if size and SHA-256 match an entry and a third-party entry's review passed (`deviation_not_approved` otherwise), then copies it into the models folder. Offline package: `GET /models/offline-package` lists the files the installer copied into `models/offline`; `POST /models/offline-package/install` checks one the same way and moves it in, or deletes it. Delete stops the engine first if the model is loaded and refuses while it answers (`409 model_in_use`); engine start and benchmark for another model while one answers return `409 busy`. Hardware read from Windows (`hardware.py`). Downloads (`/models/downloads`: start, pause, resume, cancel) come from Hugging Face at a pinned revision and resume after a dropped connection; without a download source they answer `503 mirror_unavailable` |
| `apps/knowledge` | `GET/POST /knowledge`, `POST /knowledge/folder/preview`, `POST /knowledge/folder`, `POST /knowledge/{id}/retry`, `GET /knowledge/{id}/text`, `DELETE /knowledge/{id}` | Files are copied into chats.db (encrypted); originals are only read. `reader.py` reads PDF, Word, Excel, CSV, PowerPoint, text and web pages offline; an unreadable file stays listed with the reason. Long documents (up to 50 pages) are answered from the matching pages (`retrieval.py`) plus background notes (`digests.py`). Events hold kind and size only |
| `apps/skills` | `GET /skills`, `POST /skills/file/check`, `POST /skills/file`, `POST/DELETE /skills/{id}`, `PUT /skills/{id}/enabled` | Listed skills in `catalogue.py` (Write and summarise, Read my documents, Meeting minutes, Spreadsheet analyst, Contract checker, Translator, Voice notes, Chart maker); a `.aios-skill` file is checked before it is added. Enabled skills shape the system prompt |
| `apps/resources` | `GET /resources`, `POST /resources/{id}/link`, `PATCH /resources/{id}`, `DELETE /resources/{id}`, `GET /resources/prices`, `POST /resources/prices/check` | Linking checks the key with the provider (`GET /models`) and stores it only in the key store; nothing from a conversation is sent. Monthly spending limit; cost estimates from `prices.py`. Unlinking removes the key; conversations there answer `resource_not_linked` until moved |
| `apps/voice` | `GET /voice/status`, `POST /voice/model`, `/voice/sessions/…` (start, audio, finish, discard), `/voice/recordings/…` (start, audio, end, progress, stop, take, discard) | whisper-server started on demand (ADR 0016). Audio arrives in ~250 ms parts and is dropped as soon as its phrase is text; text lives in memory until the window takes it. Taking a recording's text into a conversation is recorded in Activity, never the text |
| `apps/media` | `GET /media/status`, `GET/POST /projects/{id}/media`, `GET/DELETE /media/{id}`, `GET /media/{id}/content`, `POST /media/{id}/cancel`, `POST /media/{id}/save` | Pictures and videos made on the company server or a linked fal.ai video model, only after the person agreed (`confirmed`). Finished files kept encrypted in chats.db; a job the server already deleted is `media_expired`. Evidence holds ids, kind, model, size and outcome, never the description |

Full list: `uv run aios-backend routes`. Request and response shapes:
`contracts/local-api/openapi.json`.

### Evidence from the backend

The backend never opens `evidence.db`. Every change the log covers calls
`db.outbox.record(session, "type", body=...)` inside the same transaction, so the change and its
event are saved together or not at all. The body may only hold ids, enum values, digests,
counts and flags: a string with spaces or over 128 characters is refused. The evidence writer
drains the outbox, chains and signs the events, and sets `seq`; while it is down events stay pending.

### Prompt masking (`aios_backend/privacy/`)

Before a conversation or a video prompt goes to a linked third-party model (Claude, ChatGPT,
Gemini, Hunyuan via fal.ai, ...), private details become numbered placeholders (`[EMAIL_1]`,
`[PERSON_1]`) and the answer gets the real values back as it streams. The company server and the
local model are never masked. Everything runs on this computer.

| Layer | What | Where |
| --- | --- | --- |
| A | Patterns with checks: email, phone, IBAN (mod-97), card (Luhn), bank account, IDs, passwords, API keys, IP, URLs with credentials, date of birth, street addresses, health terms; ages are generalised | `detect.py` |
| B | Names, companies and places: spaCy `xx_ent_wiki_sm` (MIT, multilingual; countries kept) | `entities.py` |
| C | Always-hide and never-hide words per workspace (`masking_terms`, `/workspaces/{id}/masking-terms`) | `rules.py`, settings app |
| D | Health details named by the local model; off unless switched on (`health_check`) | `apps/chat/service.py` |

- One entry point in chat (`_outgoing`): new message, history, Ask again, a moved conversation and
  the background summary all pass through it. If masking fails, nothing is sent
  (`masking_failed`, 422).
- A conversation keeps its placeholders (`[PERSON_1]` stays the same person), the person's
  choices (send once, always send here, Hide this) and a record of what each sent message looked
  like, in chats.db only (`masking_values`, `masking_records`; `apps/chat/masking.py`). They are
  never logged or sent. Logs, evidence and Activity hold counts only (`masked_<category>`).
- Before sending, `POST /conversations/{id}/masking/preview` shows what the model will receive
  (the line under the message box, Allow once, Review and the move question).
- Settings: `/settings/masking` switches categories (passwords and secrets cannot be switched
  off; company names, places, health details and ages are off until switched on) and the health
  check (`off` / `restricted` / `all`). The whole feature is off only when an operator writes
  `"prompt_masking": false` in `operator.json`; `masking_locked` and `masking_hide` there fix
  categories and words for everyone. Perplexity keeps names, companies and places (its web search
  needs them).
- Do not add spaCy's Italian `it_core_news` models: they are CC BY-NC-SA (no commercial use).

### Keys

| Key | Where it lives |
| --- | --- |
| Database key | Credential Manager `AIOS` / `db-key` (desktop); fixed in dev/test |
| Evidence signing seed | Credential Manager `AIOS` / `evidence-signing-seed` (desktop); fixed in dev/test |
| Recovery key | Nowhere. Returned once by `POST /setup/store`; it wraps the two keys above in `recovery.pkg` |

**Adding an endpoint:** write the schema, service and route (for a new app, also
`app.include_router(...)` in `main.py`). Run `uv run aios-backend openapi` and commit
`contracts/local-api/openapi.json`. Add the call to the bridge contract, desktop IPC, preload and
`apps/ui/src/lib/api.ts` in the same pull request.

**Adding a table:** shared tables go in `db/models.py`, tables only one app uses in that app's
`models.py` (listed in `db/registry.py`). Then `uv run aios-backend makemigrations -m "..."` and
review the file.

## Rules (checked in CI by import-linter, `pyproject.toml`)

- Apps never import each other.
- Inside an app, imports only go down: `router → service → repository → models`.
- Routers (`routes.py`, `apps/*/router.py`) never import sqlalchemy, the DB driver,
  `subprocess`, `httpx` or `socket`.
- Only `db/sqlcipher` imports `sqlcipher3`; only `aios_common.keystore` imports `keyring`.
- `aios_common` never imports `aios_backend` or `db`.

## Commands

Run from the repository root. `aios-backend` works only on the **dev** database
(`services/backend/.dev/`, fixed development key) or, with `--profile test`, the test one. It never
touches an installed app's data. Add `--help` to any command for its options.

```powershell
uv run aios-backend --profile test migrate   # one command on the test database
$env:AIOS_ENV = "test"                       # every following command in this terminal
Remove-Item Env:AIOS_ENV                     # back to dev
```

| Command | What it does |
| --- | --- |
| `pnpm dev:backend` (= `uv run aios-backend serve`) | Migrates, then serves the dev API on http://127.0.0.1:8765 (`/health` and `/docs` open, everything else needs the printed token). `--port` for another port |
| `uv run aios-backend migrate` | Brings the dev `chats.db` to the newest migration (creates it if missing). Backs up first and restores the backup if a migration fails (M-18). `migrate 0005` stops at a revision |
| `uv run aios-backend downgrade -1` | Undoes the newest migration; `downgrade 0005` or `downgrade base` go further back |
| `uv run aios-backend showmigrations` | Lists migrations, `[X]` = applied |
| `uv run aios-backend makemigrations -m "add tags"` | After a change to a `models.py`: writes the next numbered migration. Read and test the file it creates. `--empty` for hand-written SQL (triggers, FTS5) |
| `uv run aios-backend check` | Key works, database at head, models match the migrations. CI runs it |
| `uv run aios-backend sql "SELECT name FROM sqlite_master"` | One SQL statement on the encrypted dev database (ordinary SQLite tools cannot open it) |
| `uv run aios-backend reset-db --yes` | Deletes the dev database; `migrate` makes a fresh one. Without `--yes` it only says what it would delete |
| `uv run aios-backend routes` | Lists every route |
| `uv run aios-backend openapi` | Writes `contracts/local-api/openapi.json`; `--check` fails if it is out of date (CI) |
| `uv run aios-backend company set` | Saves the Company AI server address and model (default: DeepSeek), asks for the key and tests the server; `--no-check` skips the test |
| `uv run aios-backend company key` / `check` / `clear` | Stores only the key; checks the server answers; removes the address and the key |
| `uv run aios-backend resource models --id <resource>` | Lists the model names a key can use there (`*` = one AIOS offers); the key is not stored |
| `uv run aios-backend resource price --id <resource> --in <n> --out <n>` | What the company charges per million tokens read and written (`--per-second` for a video resource, `--model` for one model, `--clear` to count tokens only); the resource must be linked first |
| `uv run aios-backend rebuild-search` | Rebuilds the full-text search index from the messages |
| `pnpm check:py` | Lock file, ruff, import rules, mypy, OpenAPI file, contract vectors, Python tests |
| `pnpm build:backend` | `build/out/backend/backend.exe` and `evidence-writer.exe` (PyInstaller) |

API keys for `company` and `resource` are typed at the prompt or piped on stdin, never passed as
arguments (they would end up in the shell history and the process list). They go to the key store;
the output shows at most their length and last four characters.

### Add a column or table

1. Write the failing test in `services/backend/tests/`.
2. Change `aios_backend/apps/<app>/models.py`. A new models module is imported in `db/registry.py`.
3. `uv run aios-backend makemigrations -m "add tags to projects"`, then read the new file in
   `db/migrations/versions/`: check `upgrade()` and `downgrade()`, and give new NOT NULL columns a
   `server_default`.
4. `uv run aios-backend migrate`, then `check`; `downgrade -1` and `migrate` again to prove the way back.
5. Never edit a migration that has been merged; write a new one.

### Add an endpoint

1. Write the failing test (`test_ac_XX_...` when it covers an acceptance criterion).
2. Bodies in `apps/<app>/schemas.py`, rules in `service.py` (raises `AppError("code", status)`),
   database access in `repository.py`, the thin route in `router.py`. A new app's router is included
   in `aios_backend/main.py`.
3. `uv run aios-backend openapi`, then the bridge call, IPC handler and UI in the same pull request
   ([apps/desktop/README.md](../../apps/desktop/README.md), "Adding a bridge method").

### Troubleshooting

| Message | Cause and fix |
| --- | --- |
| `database is not at head: run migrate first` | `makemigrations` compares with the database: run `uv run aios-backend migrate` |
| `file is not a database` | The file was made with another key (a test database opened as dev). Use the right `--profile`, or `reset-db --yes` |
| `database key missing from keystore` | Installed app only: `chats.db` exists but its key is not in the key store; restore the key (Recovery Package) |
| `401 unauthorized` | Missing or wrong `Authorization: Bearer <token>`; the token changes every time `serve` starts |
| `422 invalid_request` | The body did not match the schema. Errors never repeat the input (SR-07); compare with `openapi.json` |
