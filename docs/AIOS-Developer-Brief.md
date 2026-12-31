# AIOS: Developer Brief

Start here if you are new to the repository. This page explains what AIOS is, how its parts fit
together and where to read next. Setup steps are in the [README](../README.md); the rules every
change follows are in [CLAUDE.md](../CLAUDE.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).

> **The specifications win.** This brief summarises the Master and MVP Product & Implementation
> Specifications. When it and a specification disagree, the specification wins, and the Master
> wins over the MVP. IDs such as M-15, AC-17, FR-30 or SR-08 refer to them.

## 1 What we are building

AIOS (Phase 1a, the MVP) is a Windows 11 desktop app that a standard user installs with one
Setup.exe. It runs an AI model on the user's own computer, keeps every project and conversation
in an encrypted store, records what happened in a verifiable evidence log, and sends nothing off
the device unless the user explicitly asks.

The MVP has to prove four things at once:

- The hard practical problems are solved: one-step install, a bundled inference engine, model
  delivery, encrypted storage with real recovery.
- The product's defining ideas are there from the first build: projects with a classification,
  evidence by design, an explicit disclosure boundary.
- The architecture extends into Phase 1b without rewriting data, evidence or recovery material.
- An internal pilot group of 5 to 10 people finds it useful.

> **What the MVP does not claim.** It uses application-level controls only. It does not protect
> against other software running as the same Windows user, it records classifications but does not
> enforce them, and it is not for Restricted production or regulated data. OS isolation,
> default-deny egress and policy gates arrive in Phase 1b.

## 2 Processes on the user's computer

Every service listens on 127.0.0.1 only and every request carries a bearer token.

| Process | Built from | Owns | Never does |
|---|---|---|---|
| Electron main | `apps/desktop/src/main` | The window, the per-launch token, starting `backend.exe`, IPC (one channel, one allow-list of methods), auto-update | Hand the token to the renderer; talk to a model |
| React renderer | `apps/ui` | Every screen | Network, Node or Electron. Its only door is `window.aios` |
| `backend.exe` | `services/backend` (FastAPI) | The local API, the provider router, the OpenAI-compatible gateway (its own loopback port), chat, knowledge, models, voice, `chats.db` | Open `evidence.db` |
| `evidence-writer.exe` | `services/evidence-writer` (started by the backend) | `evidence.db`: the hash chain, signed checkpoints, export | Accept a request without its token |
| `llama-server` | llama.cpp, CPU and Vulkan builds (`build/engines/llama`) | Running the model, with a random port and key, in a Job Object that ends with the backend | Read files or call tools |
| `whisper-server` | whisper.cpp, CPU and Vulkan builds (`build/engines/whisper`, ADR 0016) | Speech to text for dictation and voice notes | Keep audio |

How each process starts, authenticates and gets its secret:
[contracts/process-ipc/v1/spec.md](../contracts/process-ipc/v1/spec.md) (IPC-01 to IPC-62).

### One chat message, end to end

1. The renderer calls `window.aios.conversations.send(...)` (typed by `@aios/bridge-contract`).
2. Electron main validates it with zod (`apps/desktop/src/main/ipc/chat.ts`) and calls the backend
   with `Authorization: Bearer <token>`.
3. The chat app saves the message and packs the context: the latest summary plus the newest
   messages that fit the model's budget.
4. The provider router picks Local (or Company, only after the user confirmed) and calls the
   gateway, which calls `llama-server` with the engine key.
5. The answer streams back the same way. It is saved with provider, model and token counts, and an
   evidence event with input and output commitments (no content) is queued with
   `db.outbox.record` in the same transaction. The evidence writer chains and signs it.

## 3 Data on disk

All per-user, under `%LOCALAPPDATA%\AIOS\` (the platform layer gives the folder; see
[docs/platforms.md](platforms.md)).

| Location | Contents |
|---|---|
| `data\chats.db` | SQLCipher database: projects, conversations, messages, summaries, knowledge, models, settings, search index |
| `data\evidence.db` | Evidence Wire Format v1: stream, events, checkpoints. Written only by the evidence writer |
| `data\recovery.pkg` | Recovery Package v1: the database key and signing seed, wrapped under the recovery key |
| `models\` | Installed models, checked against the catalogue (size and SHA-256) |
| `backups\`, `logs\` | Backup before every migration; content-free logs |
| Windows Credential Manager (service `AIOS`) | Database key, evidence signing seed, Company and resource API keys when set |

## 4 Where things live

| Path | What it is | Read |
|---|---|---|
| `apps/ui/` | React screens, one folder per feature in `src/features/` | [README](../apps/ui/README.md) |
| `apps/desktop/` | Electron main and preload, IPC handlers, installer config | [README](../apps/desktop/README.md) |
| `services/backend/` | `aios_backend/` (one package per feature in `apps/`, named like the UI's) and `db/` (`chats.db`, migrations) | [README](../services/backend/README.md) |
| `services/evidence-writer/` | The evidence writer | ADR 0014 |
| `packages/ts/bridge-contract/` | The definition of `window.aios` | [README](../packages/ts/bridge-contract/README.md) |
| `packages/py/aios-common/` | Handshake, token middleware, keystore, content-free logging, canonical JSON, the platform layer | [README](../packages/py/aios-common/README.md) |
| `apps/verifier-cli/` | `aios-verify`: checks an evidence export with no shared code | [README](../apps/verifier-cli/README.md) |
| `contracts/` | The versioned contracts and the generated OpenAPI file | [README](../contracts/README.md) |
| `docs/adr/` | Why each major choice was made | |

## 5 Invariants

The seven invariants of MVP Section 5.3 are in [CLAUDE.md](../CLAUDE.md), with how this repository
applies them. CI catches most violations:

| Check | What it enforces |
|---|---|
| import-linter (`pyproject.toml`) | The backend never imports the evidence writer and the other way round; only `db.sqlcipher` imports sqlcipher3; only `aios_common.keystore` imports keyring; backend apps never import each other; routes stay thin |
| eslint (`packages/ts/config/eslint.renderer.js`) | The renderer has no fetch, Node or Electron |
| Desktop security tests (`apps/desktop/tests/security/`) | The renderer never holds the token; strict CSP; external links; Electron makes no network connections of its own |
| `tests/security/test_repo_secrets.py`, `services/backend/tests/test_content_scan.py` | No secrets in the repository; no content in the logs, the support bundle or the evidence export |
| Contract vector checks (`tools/contracts/gen_*.py --check`) | The contracts' golden vectors still match the code |

## 6 Contracts

| Contract | Folder |
|---|---|
| Process and IPC v1 | `contracts/process-ipc/v1` |
| Evidence Wire Format v1 | `contracts/evidence-wire-format/v1` |
| Recovery Package v1 | `contracts/recovery-package/v1` |
| Model Catalogue v1 | `contracts/model-catalogue/v1` |
| Project Package v1 | `contracts/project-package/v1` |
| Network allowlist v1 | `contracts/network-allowlist/v1` |
| Local API | `contracts/local-api/openapi.json`, generated from FastAPI and drift-checked in CI |

All six have schemas, specs and golden vectors checked in CI. A contract is frozen once a `FROZEN`
file is added to its `v1/` folder; after that it only gains optional fields, and a change of
meaning needs a new version and an ADR.

## 7 Glossary

| Term | Meaning |
|---|---|
| Local / Company | Local: the model on the user's computer. Company: the organisation's own server, behind a flag and only after the user confirms |
| Classification | Restricted (default), Internal or Public. Recorded on every project, conversation, message and summary; enforced from Phase 1b |
| Gateway | The only inference endpoint on the device: an OpenAI-compatible module inside the backend, on loopback |
| Evidence log | Append-only, hash-chained events with signed checkpoints, under Evidence Wire Format v1 |
| Commitment | A hash that binds an event to the exact model input or output without storing the content |
| Stream, epoch | One evidence log with a stable identity; the epoch goes up on restore or key rotation |
| Recovery Package / key | The file that makes a backup restorable on a clean computer, unlocked by the recovery key shown once |
| Project Package | The versioned ZIP export format for a project |
| M-xx / AC-xx | MVP requirements / MVP acceptance criteria |
| RG-xx / G0–G2 | Release gates / approval tiers (Master specification). Never confuse them |
