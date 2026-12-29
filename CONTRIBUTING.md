# Contributing to AIOS

New here? Read the [Developer Brief](docs/AIOS-Developer-Brief.md) first, then set up your machine
with the [README](README.md). The rules below apply to every change.

## Workflow

1. **Fork, then branch from `main`.** Fork the repository on GitHub and push your branch to your
   fork; only maintainers push to this repository. One branch and one pull request per change:
   `fix/...`, `feat/...` or `docs/...`. Keep unrelated changes out.
2. **Tests first.** Every acceptance criterion (AC-xx) is a failing test before the feature:
   `test_ac_XX_*` in Python, `ac-XX` in the test name in TypeScript. Fixes come with a test that
   fails without them.
3. **Run the checks before you push:** `pnpm check:all` runs what CI runs. If it is green, CI's
   lint, test and e2e jobs should be too.
4. **Open the pull request** from your fork with the template filled in, and leave "Allow edits by
   maintainers" ticked. CI must be green, and the branch must be up to date with `main` before it
   can merge (use "Update branch"). A first-time contributor's CI runs once a maintainer approves
   it.
5. **Review.** Every pull request needs one approval. Paths listed in `.github/CODEOWNERS` need a
   member of `@tryaios-dev/security-reviewers`; GitHub requests them automatically. If no reviewer
   is available, the work waits. It is never merged unreviewed.
   The ruleset (`tools/github/main-ruleset.json`) also means: a new push dismisses earlier approvals
   and the last push needs its own approval, every review thread must be resolved before merging,
   and `main` cannot be force-pushed or deleted.

## Rules that are easy to break

- **No content in logs.** No message text, prompts, file names, tokens, keys or recovery material in
  any log line, error body or evidence event (SR-07).
- **Secrets only in the key store** and the wrapped Recovery Package. Never in files, settings,
  environment variables, the renderer or the repository.
- **The UI's only door is `window.aios`.** A new call goes into `@aios/bridge-contract` first, then
  the IPC handler in `apps/desktop/src/main/ipc/` (zod-validated), then the UI.
- **A backend API change** lands with the regenerated `contracts/local-api/openapi.json`
  (`uv run aios-backend openapi`) and the UI change in the same pull request.
- **Schema changes** only through a new numbered migration (`uv run aios-backend makemigrations`).
  Never edit a migration that has been merged.
- **New dependency:** update the lock file in the same pull request (`uv lock`, `pnpm install`);
  CI installs with `--frozen`.
- **OS-specific code** only in the platform layer (`aios_common/platforms/`,
  `apps/desktop/src/main/platform/`, `apps/ui/src/lib/platform.ts`); see
  [docs/platforms.md](docs/platforms.md).
- **Contracts** under `contracts/` only gain optional fields. A change of meaning needs a new version
  and an ADR in `docs/adr/`.

The full list, with the seven invariants they protect, is in [CLAUDE.md](CLAUDE.md).

**Touching inference or chat?** If your change sends text to the local model, changes what is in the
prompt, or starts, stops or configures the engine, read
[docs/local-inference-and-chat.md](docs/local-inference-and-chat.md) first and answer its checklist
in the pull request. A mistake there makes every message slow and no test fails.

## Commit messages and pull requests

- Say what changed for the person using AIOS, in plain words: "Models: a display adapter without
  its own memory is not named as a graphics card".
- The pull request says what it does and how it was tested. Open questions and design decisions
  go to the review document, not into the pull request.

## Testing on Windows

CI runs the Windows jobs and builds an unsigned installer (`aios-windows-unsigned`, under the run's
Artifacts). Anything that depends on real hardware, the installer or the Windows platform layer is
also tried on a clean Windows 11 machine or VM before it is merged.

## Reporting bugs

Security problems go through [SECURITY.md](SECURITY.md), never a public issue. For everything else, use the issue templates. Never paste conversation content, documents or keys into an issue: the
support bundle (Settings → Troubleshooting) holds what we need and no content.

## License

AIOS is licensed under the [Apache License 2.0](LICENSE). By contributing, you agree that your
contribution is licensed under the same terms (section 5 of the licence).
