# Frontend: React UI (`apps/ui`) + Electron shell (`apps/desktop`)

The desktop app is two packages that ship together:

| Package | What it is | Runs where | May use |
| --- | --- | --- | --- |
| `apps/ui` | React screens (the *renderer*) | Inside the Electron window, sandboxed | `window.aios` only |
| `apps/desktop` | Electron *main* + *preload* | Node.js process on Windows | OS, files, child processes, the backend |

Visual and UX reference: the `aios-prototype` design handover. Screens are ported from its code,
not redrawn from screenshots.

## How React and Electron work together

```text
┌──────────────── Electron window (sandboxed, no Node) ────────────────┐
│  apps/ui  React + Vite build (ui/dist/index.html)                    │
│     features/*  ──calls──►  src/bridge/index.ts  ──►  window.aios    │
└──────────────────────────────────────────────┬───────────────────────┘
                                               │ ipcRenderer.invoke("aios:invoke", method, …args)
┌──────────────── apps/desktop ────────────────▼───────────────────────┐
│  preload/index.cts   exposes window.aios (shape = @aios/bridge-contract)
│  main/ipc/*.ts       allow-list of methods, zod-validates every call │
│  main/backend/       starts backend, holds the launch token          │
│        client.ts  ──HTTP 127.0.0.1 + Bearer token──►  FastAPI backend │
└──────────────────────────────────────────────────────────────────────┘
```

1. **Start.** `apps/desktop/src/main/index.ts` starts the backend (`backend/spawn.ts`). It
   generates a per-launch token, sends it to the backend over stdin, and waits for the
   `READY {"api_port": …}` line.
2. **Window.** `main/window.ts` opens a `BrowserWindow` with `contextIsolation`, `sandbox` and
   a strict CSP (no network, no inline script), then loads `apps/ui/dist/index.html` (dev) or
   `resources/ui/index.html` (installed app).
3. **Bridge.** `preload/index.cts` puts one object on the page: `window.aios`. Its type is
   `AiosBridge` from `packages/ts/bridge-contract`. The UI never receives the token or the port.
4. **A call.** The UI calls, for example, `window.aios.system.health()`. Preload forwards it as
   `aios:invoke("system.health")`. `main/ipc/` rejects unknown methods, calls the backend with
   the token, validates the reply with zod and returns it to the page.

Adding a backend call therefore touches four places, in this order: `bridge-contract` →
`desktop/src/main/ipc/` → `desktop/src/preload/` → `ui/src/lib/api.ts` (and a reload in
`ui/src/bridge/live.ts`).

## UI layout (`apps/ui/src`)

The screens are the `aios-prototype` design handover (12 November 2026), kept as close to its code
as possible so later design drops copy in. Its own docs (`docs/DEVELOPER-HANDOVER.md`,
`PRODUCT-DESIGN.md`, `GLOSSARY.md`) are the reference.

```text
main.tsx                 Loads the data (hydrate), then mounts <App/>
App.tsx                  Routes and the start-up gate (setup first; "cannot open your data")
app/                     The shell: window frame, layout, sidebar, project header, global dialogs, toasts
bridge/
  index.ts               The ONLY file that touches window.aios (falls back to sim/ in a plain browser)
  live.ts                Loads the backend's data into the store; error messages
  sim/                   Simulated backend with sample data, for `pnpm dev:ui` only
lib/
  api.ts                 The seam: one function per local API endpoint (MVP 9.3), all through window.aios
  store.ts, extras.ts    App state (zustand): only what the backend returned, plus interface state
  types.ts, words.ts, activity.ts, format.ts, platform.ts, ...
data/                    catalogue.ts (filled from GET /models/catalogue), product wording (stack.ts),
                         file kinds (knowledge.ts). No sample data anywhere
components/ui/, components/app/   Design-system primitives and shared product pieces
assets/                  Colour icons, model and resource logos, AIOS brand (imported for file://)
features/                One folder per area (below)
```

### Features

Every feature runs on the real backend in the desktop app.

| Feature | Route | What the person can do |
| --- | --- | --- |
| `setup` | `#/setup`, `#/setup/restore` | Five steps: Welcome, This computer (hardware check, recommended model size), Setting up (store, model and speech model download or offline package, with pause and resume), Protect (recovery key shown once, backup folder), Ready. Restore a backup with its recovery key |
| `home` | `#/` | Overview of projects, conversations, models and recent activity |
| `chat` | `#/projects/:id`, `…/c/:conversationId` | Conversations with streamed answers, Stop, Ask again, rename, archive and change model. Move between Local, Company and a linked cloud model (leaving Local asks first). Pick knowledge documents, dictate with the microphone, see charts and Markdown. `chat/masking/`: preview of what a cloud model receives, Allow once, Always send, Hide this |
| `activity` | `#/activity`, `#/projects/:id/activity` | The evidence log in plain words, filters, event detail, and a verifiable copy for an auditor (written by the evidence writer) |
| `projects` | `#/projects/:id/settings` | Workspaces (switcher, create, rename). Create, rename, archive or delete a project, set the sensitivity label (lowering makes a reviewed copy), use Company AI, export and import a project file |
| `media` | `#/projects/:id/media` | Make pictures and videos on the company server or a linked video model (asks first), follow running jobs, view, save a copy, cancel, delete |
| `models` | `#/models` | Catalogue with the recommended size, downloads (pause, resume, cancel), import of a `.gguf`, installed models with their checks, remove, model update journey |
| `knowledge` | `#/knowledge` | My secure knowledge: add files or a folder (with a preview), see the text AIOS read, retry, remove the encrypted copy |
| `skills` | `#/skills` | Add a listed skill or a `.aios-skill` file, switch skills on and off, remove |
| `resources` | `#/resources` | Link a cloud AI model with an API key, see dated list prices and estimated costs, set a monthly spending limit, unlink |
| `voice` | (panels in chat) | Dictation (`useDictation`, audio worklet) and recordings to text for the Voice notes skill (`useRecording`) |
| `search` | `#/search`, Ctrl K | Messages across every project, and knowledge documents by name |
| `settings` | `#/settings/:section` | General (updates, version), Backup and recovery (back up now, restore, new recovery key), Privacy and connections (allowlist, prompt masking), This computer (hardware, speed test, Safe mode), Voice, Troubleshooting (health, diagnostic file), About (licences) |

### Data

**Desktop app: everything comes from the backend.** `main.tsx` calls `hydrate()` from
`bridge/live.ts` before the first render; it first clears the browser preview's sample data. Screens
read the zustand store with `useStore(...)`, but in the desktop app the store only holds what the
backend returned: `lib/api.ts` sends each change through `window.aios` → Electron main → backend,
then `live.ts` reloads what the change touched. A failed call shows a toast in plain words
(`MESSAGES` in `live.ts`). Reloads that answer out of order are dropped.

**Plain browser (`pnpm dev:ui`):** there is no `window.aios`, so `bridge/index.ts` uses the
simulated backend in `bridge/sim/` (sample projects, a catalogue and canned answers). Use it for
layout and design work only. The desktop app never uses the simulation. The simulated workspace
and interface preferences (menu collapsed, last project, setup step) are kept in browser storage
(`aios-ui-v1`), so clear the site data in DevTools to run setup again.

### End-to-end test

`pnpm test:e2e` (repo root, after `uv sync`) runs `e2e/fullStack.e2e.ts`: the UI's `lib/api.ts`,
the real preload, the real main handlers with their zod checks, and a real backend on a
throw-away database (`aios-backend serve-e2e --echo`). Only Electron itself is replaced
(`e2e/electronStub.ts`: the IPC pipe and the file dialogs). `--echo` is a test-only answer source
that repeats the question, so chat, evidence and search run before the engine exists.

## Rules (checked in CI)

- No `fetch`, `XMLHttpRequest`, `WebSocket`, Node built-ins, `electron` or `eval` in `apps/ui`
  (`packages/ts/config/eslint.renderer.js`).
- Hash routing (`#/…`): the page is loaded from `file://`, where path routing cannot work.
- Assets are imported, never referenced by absolute `/path` (breaks under `file://`).
- Code is formatted with Prettier (`.prettierrc.json` at the repo root).
- The built `index.html` gets the strict CSP meta tag (`vite.config.ts`), matching `window.ts`.

## Commands

| Command (repo root) | What it does |
| --- | --- |
| `pnpm dev:ui` | Vite dev server at http://localhost:5176 with the simulated backend (instant reload) |
| `pnpm dev:desktop` | Builds the UI, starts Electron + backend. No hot reload: run it again after changes |
| `pnpm --filter @aios/ui typecheck` / `lint` / `test` | Checks for this package |
| `pnpm test:e2e` | UI → preload → main → real backend, on a throw-away database |
| `pnpm --filter @aios/ui build` | Production build to `apps/ui/dist` |
