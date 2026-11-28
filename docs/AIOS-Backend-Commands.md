# Sovereign AIOS Local: Backend & Database Commands

Every command for setting up, migrating, running and checking the FastAPI backend, the evidence writer and their databases.

| Item | Detail |
|---|---|
| Version | 1.0 — FastAPI, SQLAlchemy 2 and Alembic (ADR 0004) |
| Date | 26 October 2026 |
| Audience | Developers working on services/backend and services/evidence-writer |
| Where to run | PowerShell in the repository root `D:\aios_desktop` unless a step says otherwise |

> **Read this first**
>
> Every command starts with `uv run`, which runs it inside the project's Python environment. You never activate a virtual environment by hand.
>
> `aios-backend` and `aios-evidence-writer` replace Django's `manage.py`. Add `--help` to any of them, or to any sub-command, to see its options.
>
> They work only on the **dev** and **test** databases. Real user data is only ever touched by the installed backend.exe and evidence-writer.exe.

## 1 Databases and profiles

There are two databases, each owned by one process. Which file a command uses depends on the **profile**.

| Database | Owned by | Encryption | Migrations folder |
|---|---|---|---|
| chats.db | backend | SQLCipher (256-bit key) | `services/backend/db/migrations/versions/` |
| evidence.db | evidence writer only | none (integrity comes from the hash chain); append-only triggers | `services/evidence-writer/src/aios_evidence_writer/db/migrations/versions/` |

| Profile | Used by | Files | Database key |
|---|---|---|---|
| dev (default) | You, on your machine | `services/backend/.dev/chats.db`, `services/evidence-writer/.dev/evidence.db` (git-ignored) | Fixed development key; data is throw-away |
| test | pytest, CI | `%TEMP%\aios-test\` (each pytest test gets its own temp DB) | Fixed test key |
| desktop | Only the shipped .exe files | `%LOCALAPPDATA%\SovereignAIOS\data\` | Windows Credential Manager; the CLIs refuse this profile |

Choose the profile per command with `--profile`, or for the whole terminal with an environment variable:

```powershell
uv run aios-backend --profile test migrate   # one command on the test database
$env:AIOS_ENV = "test"                       # every following command in this terminal
Remove-Item Env:AIOS_ENV                     # back to dev
```

## 2 One-time setup

| Command | What it does |
|---|---|
| `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` | Installs uv, the Python package manager. Open a new terminal afterwards so uv is on PATH. |
| `uv python install 3.12` | Downloads Python 3.12 for this project. Your system Python can stay as it is. |
| `uv sync --all-packages --all-extras` | Installs every Python package (FastAPI, SQLAlchemy, Alembic, SQLCipher, test tools, PyInstaller) into .venv. Run again after pulling changes to pyproject.toml. |
| `pnpm install` | Installs the TypeScript workspace (Electron, React, verifier). Needs Node 22. |
| `uv run aios-backend migrate` | Creates the encrypted dev chats.db with every table. |
| `uv run aios-evidence-writer migrate` | Creates the dev evidence.db with the evidence tables and append-only triggers. |
| `pnpm check:all` | Runs everything CI runs. Should finish green on a fresh setup. |

## 3 Database migrations (chats.db)

Migrations are numbered files (`0001_initial_schema.py`, `0002_messages_fts.py`, ...). Each one moves the database one step forward (upgrade) and knows how to undo itself (downgrade).

| Command | What it does |
|---|---|
| `uv run aios-backend migrate` | Brings the database to the newest migration. Creates the file if it does not exist. Backs up chats.db first and restores the backup if a migration fails (M-18). |
| `uv run aios-backend migrate 0001` | Upgrades only up to revision 0001. Useful to test a later migration against older data. |
| `uv run aios-backend downgrade 0001` | Rolls the database back to revision 0001 by running the `downgrade()` of every newer migration. |
| `uv run aios-backend downgrade -1` | Undoes only the newest applied migration (one step back). |
| `uv run aios-backend downgrade base` | Rolls back everything: an empty database with only the alembic_version table. |
| `uv run aios-backend showmigrations` | Lists all migrations in order. `[X]` = applied to this database, `[ ]` = not yet. |
| `uv run aios-backend makemigrations -m "add tags to projects"` | After you change a models.py: compares the models with the database and writes the next numbered migration file. Always read and test the file it creates. |
| `uv run aios-backend makemigrations -m "search index" --empty` | Writes a blank numbered migration for hand-written SQL (triggers, FTS5, data fixes) that autogenerate cannot detect. |
| `uv run aios-backend check` | Opens the database with its key, confirms it is at the newest migration, and fails if any model changed without a migration. Run before every commit that touches models. |

> **Rules for migrations**
>
> Never edit a migration that has been merged; write a new one. Installed apps have already applied the old one.
>
> Every migration needs a working `downgrade()`. The test `test_downgrade_to_base_and_back` runs every migration down and up again.
>
> The full-text index `messages_fts` is ignored by autogenerate on purpose; change it only with an `--empty` migration.
>
> A new models.py must be imported in `services/backend/db/registry.py`, or autogenerate will not see its tables.

## 4 Looking inside the databases

chats.db is encrypted, so ordinary SQLite tools (DB Browser, the sqlite3 command) cannot open it; that is the point of AC-06. Use these commands instead.

| Command | What it does |
|---|---|
| `uv run aios-backend sql "SELECT name FROM sqlite_master WHERE type='table'"` | Runs one SQL statement on the encrypted dev chats.db and prints the rows. Here: lists all tables. |
| `uv run aios-backend sql "SELECT id, name, classification FROM projects"` | Shows the projects you created through the API. |
| `uv run aios-backend sql "SELECT count(*) FROM messages_fts WHERE messages_fts MATCH 'budget'"` | Tries the full-text search index directly. |
| `uv run aios-evidence-writer sql "SELECT seq, event_type, event_hash FROM evidence_events"` | Reads the evidence chain. Writing is impossible: triggers abort UPDATE and DELETE. |
| `uv run aios-backend reset-db --yes` | Deletes the dev chats.db. Run migrate afterwards for a fresh, empty database. Without `--yes` it only tells you what it would delete. |
| `uv run aios-evidence-writer reset-db --yes` | Same for the dev evidence.db. |

## 5 Running the services

| Command | What it does |
|---|---|
| `uv run aios-backend serve` | Migrates, then runs the local API on 127.0.0.1:8765 and the gateway on 127.0.0.1:8766. Prints a fresh dev token for each. Stop with Ctrl+C; restart after code changes. |
| `uv run aios-backend serve --port 9000 --gateway-port 9001` | Same on other ports. |
| `uv run aios-evidence-writer serve` | Runs the evidence writer on 127.0.0.1:8767 with its own dev token. |
| `uv run aios-backend routes` | Lists every endpoint of the API app and the gateway app, without starting a server. |

### 5.1 Calling the API by hand

Every request needs the token that serve printed. Without it the API answers 401; from another machine it answers 403.

```powershell
$h = @{ Authorization = "Bearer <token printed by serve>" }
Invoke-RestMethod http://127.0.0.1:8765/health -Headers $h
Invoke-RestMethod http://127.0.0.1:8765/projects -Headers $h
Invoke-RestMethod http://127.0.0.1:8765/projects -Method Post -Headers $h `
  -ContentType application/json -Body '{"name":"My project"}'

# the same with curl
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8765/health
```

> **No Swagger page**
>
> `/docs`, `/redoc` and `/openapi.json` are switched off on purpose: the shipped app has no web surface. Use `aios-backend routes` and `contracts/local-api/openapi.json` instead.

## 6 Evidence writer commands

`aios-evidence-writer` has the same commands as `aios-backend`, working on evidence.db.

| Command | What it does |
|---|---|
| `uv run aios-evidence-writer migrate` | Creates or upgrades evidence.db. |
| `uv run aios-evidence-writer downgrade base` | Rolls back all evidence migrations (dev and test only). |
| `uv run aios-evidence-writer showmigrations` | Lists evidence migrations, `[X]` = applied. |
| `uv run aios-evidence-writer makemigrations -m "add anchor table"` | Writes the next numbered evidence migration. Evidence Wire Format v1 is a frozen contract: only add optional fields, and only with an ADR and the technical reviewer. |
| `uv run aios-evidence-writer check` | Confirms evidence.db is at head and the models match the migrations. |

## 7 Plain Alembic (optional)

If you know Alembic, its own command works too. It uses the profile from `$env:AIOS_ENV` (default dev) and refuses the desktop profile.

| Command | What it does |
|---|---|
| `uv run alembic -c services/backend/alembic.ini upgrade head` | Same as `aios-backend migrate`, without the automatic backup. |
| `uv run alembic -c services/backend/alembic.ini current` | Prints the revision the database is at. |
| `uv run alembic -c services/backend/alembic.ini history` | Lists all revisions. |
| `uv run alembic -c services/evidence-writer/alembic.ini upgrade head` | Same for evidence.db. |

Prefer `aios-backend makemigrations` over `alembic revision`: it numbers files `0003_...` automatically.

## 8 Tests and checks

| Command | What it does |
|---|---|
| `pnpm check:all` | Everything: Python (ruff, import rules, mypy, pytest) and TypeScript (typecheck, eslint, vitest). |
| `pnpm check:py` | Python only: ruff, import-linter, mypy, all pytest suites. |
| `uv run python tools/run_tests.py` | All Python test suites (shared packages, backend, writer), each in its own folder. |
| `cd services/backend; uv run pytest` | Backend tests only. Each test gets a fresh, migrated, encrypted database in a temp folder. |
| `uv run pytest services/backend/tests/api/test_projects.py -k ac_05` | One file, filtered to tests whose name contains ac_05. |
| `cd services/evidence-writer; uv run pytest` | Evidence writer tests only. |
| `uv run ruff check . --fix` | Lints Python and fixes what it can (import order, small issues). |
| `uv run ruff format .` | Formats Python code. |
| `uv run lint-imports` | Checks the architecture rules: backend never imports the writer, routers never import SQLAlchemy, only db/sqlcipher imports sqlcipher3, and so on. |
| `uv run mypy packages/py/aios-wire/src packages/py/aios-common/src services/backend/aios_backend services/backend/db services/evidence-writer/src` | Strict type checking, as in CI. |
| `uv run python tools/checks/no_evidence_db_in_backend.py` | AC-14: fails if any backend file mentions evidence.db. |

## 9 API contract and UI types

| Command | What it does |
|---|---|
| `uv run aios-backend openapi` | Writes `contracts/local-api/openapi.json` from the FastAPI app. |
| `uv run aios-backend openapi --check` | Fails if openapi.json is out of date. CI runs this. |
| `pnpm gen:api-types` | Writes openapi.json and regenerates the TypeScript types in `packages/ts/api-types`. Run after every API change; commit both with the UI change in the same merge request. |

## 10 Building and running the desktop app

| Command | What it does |
|---|---|
| `pnpm build:backend` | PyInstaller builds `build/out/backend/backend.exe` and `build/out/evidence-writer/evidence-writer.exe`, including the migration files. |
| `pnpm build` | Builds all TypeScript packages, including the React UI. |
| `pnpm --filter @aios/desktop dev` | Starts Electron, which starts backend.exe with a fresh token over stdin. Needs the two commands above first. |
| `pnpm package:win` | Exe files + TypeScript build + NSIS installer. Signing runs in CI. |

> **Expected today**
>
> backend.exe stops with "database key missing from keystore": first-run store creation (M-15, AC-17) is not built yet. The dev and test profiles do not need it, so all commands in this document work.

## 11 Recipes

### 11.1 Add a column or table

1. Write a failing test first, for example in `services/backend/tests/api/`.
2. Change the model in `aios_backend/apps/<app>/models.py`. For a new app with tables, import its models in `db/registry.py`.
3. `uv run aios-backend makemigrations -m "add tags to projects"`
4. Open the new file in `db/migrations/versions/`, check `upgrade()` and `downgrade()`, and fix anything autogenerate got wrong (for example, give new NOT NULL columns a `server_default`).
5. `uv run aios-backend migrate`, then `uv run aios-backend check`.
6. `uv run aios-backend downgrade -1`, then migrate again, to prove the way back works.
7. `pnpm check:py`

### 11.2 Add an endpoint

1. Write the failing test (`test_ac_XX_...`) in `services/backend/tests/api/`.
2. Request and response models in `aios_backend/apps/<app>/schemas.py` (Pydantic).
3. Logic in `aios_backend/apps/<app>/service.py` (takes a SQLAlchemy Session; no FastAPI imports). Business rules that need no database go in `domain/`.
4. The route in `aios_backend/apps/<app>/router.py`: take `session: DbSession`, call the service, return a schema. Raise `ApiError(404, "project_not_found")` for errors.
5. New router? Include it in `aios_backend/main.py`.
6. `uv run pytest` in services/backend, then `pnpm gen:api-types`, then the IPC handler in `apps/desktop/src/main/ipc/` and the UI.

### 11.3 Start again with empty databases

```powershell
uv run aios-backend reset-db --yes; uv run aios-backend migrate
uv run aios-evidence-writer reset-db --yes; uv run aios-evidence-writer migrate
```

## 12 Troubleshooting

| Message | Cause and fix |
|---|---|
| table models already exists during migrate | An old database from the Django scaffold (no alembic_version table). Run `reset-db --yes` for that profile, then migrate. |
| database is not at head: run migrate first | makemigrations compares against the database, so it must be up to date. Run `uv run aios-backend migrate`. |
| file is not a database / DatabaseError | The file was created with a different key (for example a test DB opened as dev). Use the right `--profile`, or reset it. |
| database key missing from keystore | Only in the desktop profile (backend.exe): the encrypted store has not been created yet (M-15). |
| refusing to run plain alembic against the desktop profile | `$env:AIOS_ENV` is desktop. Set it to dev or remove it. |
| 401 unauthorized | Missing or wrong `Authorization: Bearer <token>` header. The token changes every time serve starts. |
| 422 invalid_request | The request body did not match the schema. The API never repeats your input in errors (SR-07); compare with the route's schema. |
| uv not found | Open a new terminal, or add `%USERPROFILE%\.local\bin` to PATH. |
| Port already in use | Another serve is still running. Stop it, or use `--port` and `--gateway-port`. |
