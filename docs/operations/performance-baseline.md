# Performance baseline and bottlenecks (Ready for testing v1.0, M4 and M5)

How fast AIOS is, measured the same way on every test machine, before and after each change of
the "Ready for testing" pass. Figures are medians of five runs unless a row says otherwise.

## How to measure

| Figure | How |
|---|---|
| Start-up phases | The content-free logs (M3): `startup.*` lines with `duration_ms` / `durationMs`. Electron: `startup.electron` (launch to Electron ready), `startup.backend` (backend launch to READY), `startup.window` (READY to the window shown), `startup.shown` (launch to the window shown). Backend (`backend.log`): `startup.imports`, `startup.handshake`, `startup.load`, `startup.migrate`, `startup.app`, `startup.lifespan.engine`, `startup.lifespan.hardware`, `startup.lifespan.writer`, `startup.api`, `startup.gateway`. |
| Processor and memory | `uv run python tools/bench/process_sample.py --label at-rest --seconds 600 --out at-rest.json` (M2). One JSON per run, per role and over time. Memory is given twice: `rss` (the working set, which the system trims from an idle process while the memory is still held) and `private` (what the process holds for itself). Use `private` to see whether memory came back. |
| First words, answer speed | `uv run python tools/bench/engine_bench.py --model <the installed model> --runs 5`. |
| Window script, backend modules | `tools/ci/check_budgets.py ui` and `backend` (M6); CI fails on growth over 10%. |
| Re-drawing while an answer streams | `apps/ui/src/features/chat/ChatPane.render.test.tsx` counts Markdown renders per poll. |

At rest means: AIOS open on Home, nothing being written or read, after the background work of the
start (library summaries, indexing) has finished. Take the start-up figures from a later launch,
not the first one after a build or an install.

## Baseline table

Only the first machine is measured so far. It ran a development build from source (`pnpm dev`
equivalent), not the packaged build from CI: the packaged figures and the other machines are still
to come (M4, section 05 of the task list).

| Machine | Build | Launch to window | Backend to READY | Imports | Writer start | First words (model loaded) | Model load | Words per second | At rest, processor | At rest, memory | Window script | Backend modules | Installed size |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Windows 11, Intel Core i5 7th gen (4 threads), 8 GB, no graphics card used, CPU build, MiniCPM5 2B | dev, main 1198910 | 11.9 s | 10.4 s | 6.0 s | 2.2 s | 1.15 s | 15.8 s | 4.6 (6.2 tokens/s) | 4.3 % of one core (2 runs of 10 min: 4.33, 4.28) | 330 to 510 MB working set without the model; the model adds 1.5 GB while loaded | 2,157,418 B | 1772 | 859 MB (the installed build of 4 December, see C4 below) |
| Windows, smallest supported computer | packaged | | | | | | | | | | | | |
| Windows, 16 GB with a graphics card | packaged | | | | | | | | | | | | |
| macOS, smallest supported | packaged | | | | | | | | | | | | |
| macOS, 16 GB with a graphics card | packaged | | | | | | | | | | | | |
| Linux (Ubuntu), smallest supported | packaged | | | | | | | | | | | | |
| Linux (Ubuntu), 16 GB with a graphics card | packaged | | | | | | | | | | | | |

Memory after two hours (M4) needs the T4 session and is not measured yet.

## Bottlenecks (M5)

One line each: where, what it costs, the change, the risk. Measured on the first machine above.

| # | Where | Cost (before) | Change | Risk | After |
|---|---|---|---|---|---|
| 1 | Backend imports at every start | 6.0 s of 10.4 s; 1772 modules, of which about 500 are the Word, Excel, PowerPoint and PDF libraries | S3: the document libraries load when a document is made or saved | Low: the same code, imported later; covered by the document tests and the import test | 1265 to 1267 modules |
| 2 | Evidence writer start | 2.2 s after everything else in the app's start-up | S2: the writer starts right after the settings load, while the backend loads the rest; READY still waits for it | Medium (start order of a security process, IPC-40/50 unchanged): technical reviewer | Writer wait in the lifespan: 6 to 158 ms (median 11 ms) instead of 2.2 s |
| 3 | An answer being written | Every 250 ms, every row drawn again and every answer's Markdown parsed again: 105 Markdown renders for 5 polls in a 40-message conversation | S5: rows memoised with stable props; a poll with no new words leaves the store as it is | Low: covered by a render-count test and the live answer tests | 5 renders for 5 polls |
| 4 | Evidence pump at rest | Every second: reads the encrypted store, 2 to 3 calls to the writer and a commit, with nothing queued | R1: wakes when a transaction that queued evidence commits; otherwise looks every 30 s. Drains are serialised (a race with the shutdown checkpoint, seen in a test) | Medium (evidence path): technical reviewer | At rest 4.3 % → 1.0 to 1.1 % of one core (the whole app) |
| 5 | Window polls while minimised | Health every 10 s, and the progress polls, also while hidden | R1: they skip while the window is hidden and look once when it shows | Low | Covered by `apps/ui/src/lib/visible.test.ts` |
| 6 | Company server check while it is off | A connection attempt about every 30 s (23 in 12 min), driven by the window's status poll | Not changed: a fixed server should show up quickly. Listed for the product owner | | |
| 7 | Idle look-ups of the background workers | Profiled at rest (py-spy, 5 min) and timed on this computer's library of 408 documents: the library summaries' look counted the gists, which made SQLite read every document's file stored before them in the row: 58 to 68 ms (31 to 47 ms of processor) every 15 s. The other looks take 1 to 3 ms | A5: the same answer from "documents per collection" and "collections with a document still lacking a gist", which SQLite reads from the row headers: about 4.5 ms | Low: `test_a5_with_nothing_to_do_the_look_does_not_load_every_gist` and `test_b11_a_collection_is_summarised_again_once_its_new_document_has_a_gist`; the digests and knowledge tests pass | Backend at rest 0.93 % → 0.80 % of one core |
| 8 | Default application menu | Electron's File/Edit/View menu (finding 12) | S8: no menu on Windows and Linux, only Edit where copy and paste need it; the zoom keys kept | Low | `apps/desktop/tests/unit/menu.test.ts` |
| 9 | First words with the first question (A2) | 15.8 s model load + 1.2 s on this machine: over the 10 s of AC-04 | Not in this pass (no engine change). For the product owner | | |
| 10 | The window's script | 2.16 MB in one file | S4 not done: the window phase is 0.8 s of 11.9 s, so splitting is not where the time goes (S1) | | |
| 11 | Left-over partial download | `MiniCPM5-2B-Q4_K_M.gguf.download`, 779 MB, beside the installed model since 4 December. Cause: a paused or failed download stays (its row and its part) when the same model is then installed another way (Choose file, the offline package); a new download of it is refused with `model_installed`, so the part can never be used | R6: the downloads list drops such a download with its part, and at each start a part beside an installed model is deleted. A part of a model that is not installed is kept, so it can resume | Low: two tests in `tests/test_models_runtime.py` (`test_r6_*`), which fail without the change | The 779 MB file goes at the next start of this build |
| 12 | The names model (spaCy, R3) | Loaded into the backend a few seconds after start, only when a cloud model is linked (masking needs it; this machine has one), and kept: the backend holds 711 MB of private memory at rest, of which about 500 MB is this model. Its working set falls to 128 MB after a few minutes, but only because the system trims it; the memory is still held | Not changed: whether to load it at the first message to a cloud model instead, or unload it after a while, on 8 GB computers, is a product decision (R3). For the product owner and the lead | | |
| 13 | The documents list with many documents (S6, T5, A4) | Real window, test profile, 400 documents: opening the page 3.2 s (one task of 670 ms); a search key took up to 552 ms to show | S6: the search box shows each key at once and the list follows (`useDeferredValue`); the first 30 rows are drawn at once and the rest without holding the window (`startTransition`); a row is drawn again only when its document changes (`memo`, stable callbacks, and the list read every 20 s keeps unchanged documents). All in React, no new package | Low: `Library.render.test.tsx` (3 tests) and a test in `live.test.ts`, which fail without the change | Opening 0.36 to 0.40 s (longest task 331 to 384 ms); a search key at most 48 to 64 ms |
| 14 | Work on the backend's event loop (S7) | The async voice routes read one setting and one skill row on the loop: 0.1 to 0.4 ms from the pool, at most 8 ms with a new connection (the raw key needs no key derivation). The first key store call of a process takes about 185 ms, but it happens at start-up, before the API serves | Not changed: nothing near 50 ms. Electron main has only short synchronous calls (the task kill at quit) | | |
| 15 | Slow database queries (R5) | Not visible before | R5: a query that takes 100 ms or more is logged as `slow_query` with its duration only, never the SQL or its values | Low: `test_r5_a_slow_query_is_logged_with_its_duration_only` | |
| 16 | Installed size (C4) | 859 MB: Electron 268, backend 285 (spaCy 90, the names model 39, blis 22, numpy 28, Pillow 13, mypy 2), llama 119 (Vulkan 80, CPU 39), evidence writer 92, whisper 87 (Vulkan 66, CPU 22), locales 41. The evidence writer carried numpy, Pillow, mypy and setuptools, which it never imports: PyInstaller picked them up while scanning (numpy and mypy through hooks, Pillow through pygments, setuptools through cffi's build helpers) | C4: `excludes` in `build/pyinstaller/evidence-writer.spec`. Built here both ways: 92 MB → 45 MB, 1664 → 1230 bundled modules; none of the modules dropped is loaded by the writer, aios_common or the key store backends; both builds start and refuse a bad handshake alike. The backend's mypy (2 MB) is left for a later change | Medium: `build/` is a security path (technical reviewer); the packaged smoke test in CI has to pass | Writer 92 → 45 MB |

## After the changes

| Machine | Build | Launch to window | Backend to READY | Imports | Writer start | At rest, processor | At rest, memory |
|---|---|---|---|---|---|---|---|
| Windows 11, first machine | dev, S3 + S5 + S8 + R1 + S2 in the lifespan | 9.9 s | 8.0 s | 3.8 s | 2.1 s | 0.96 % of one core (second half 0.66 %) | not measured with `private` |
| Windows 11, first machine | dev, as above + the writer started right after the key store (S2) + R5 | **8.75 s** (8.2 to 15.2; the slowest run with the machine busy) | 7.1 s | 1.3 s before the settings, 3.4 s after (the writer starts in between) | waited 11 ms (6 to 158) | 1.14 % (second half 1.12 %) | working set 1.06 GB → 0.40 GB; private: backend 711 MB, Electron 199 MB, writer 43 MB |

| Windows 11, first machine | dev, as above + S6 + the digests look (A5) | not measured again | | | | 1.45 % (backend 0.80 %, Electron 0.61 %: the window's processes were busier than in the run before, with nothing animating on Home; most likely other use of the computer during the run) | private: backend 698 MB |

At rest on this machine the whole app measured 0.96 %, 1.14 % and 1.45 % in three runs of ten minutes, so A5 (under 1 %) sits on the line here and depends on what else the computer does. The backend's own share fell from 3.67 % to about 0.8 %. A5 is to be judged on the release candidate on the test machines, as section 06 says.

Start-up phases of the last row (median of 5): `startup.electron` 0.64 s, `startup.backend` 7.1 s, `startup.window` 1.18 s, `startup.imports` 1.29 s, `startup.handshake` 0.24 s, `startup.load` 3.42 s, `startup.migrate` 0.28 s, `startup.lifespan.engine` 0.59 s, `startup.lifespan.hardware` 0.22 s, `startup.lifespan.writer` 0.011 s, `startup.api` 0.88 s.

Not measured on this machine, and why:

- R4 (a large import on 8 GB) and memory after two hours (M4): they need the T4 session on the test machines.
- The packaged build's start-up and the other machines (M4, sections 05 and 06): they need the release candidate on each machine.
## Real window, test profile (S6, T5, A4, T6 on the development build)

Measured with Playwright on the development build, in a throw-away test profile (`AIOS_E2E_DATA`, the e2e backend with the echo model, made to answer slowly for the A4 check): never a person's own data. The figures below are from this machine; on the packaged build and the test machines they still have to be taken (section 05).

| Check | Result |
|---|---|
| 400 documents imported and read (T5) | 4 to 6 s, all 400 ready |
| Opening the documents page, 400 documents | 3.2 s before S6, 0.36 to 0.40 s after |
| A search key, 400 documents (A4) | up to 552 ms before S6, 48 to 64 ms after |
| Opening a conversation of 98 messages | 0.6 s (longest task 232 ms) |
| A key typed while an answer streams into that conversation (A4) | at most 80 ms, 95th percentile 56 ms: within 100 ms |
| Opening Activity (about 60 events) | longest task 106 to 135 ms |
| Animations at rest (Home, a conversation, documents, Settings) | none running; on Activity the green "live" dot pings without end, which keeps the window drawing while Activity is open |
| T6: the backend ends mid-answer | The window says "Cut off. Saved as far as it got.", the backend starts again, the 16 words so far are kept (status partial); after closing, no AIOS process is left |
| T1, the Windows part | The real-window test (5 tests, with the network capture: nothing outside this computer, in use and idle) and the full-stack suite (20 tests) pass; the backend, UI and desktop suites as in the handover |
| T6: the app ends mid-answer | Not judged here: the e2e backend watches no parent by design, and in development the virtual environment's launcher stands between Electron and the backend. In the packaged build `backend.exe`'s parent is Electron main, which `test_ipc_51_backend_exits_when_its_parent_is_gone` covers. To run on the packaged build (T6) |
