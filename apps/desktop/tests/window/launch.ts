/**
 * Starts the real app for the window tests: Electron from source with the built UI, the real
 * preload and main, and the throw-away e2e backend (test profile, own temp folder, never the key
 * store or anyone's data; see withTestBackend in src/main/backend/spawn.ts).
 */
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import { _electron as electron, type ElectronApplication, type Page } from "playwright-core";

const APP_DIR = path.resolve(import.meta.dirname, "../..");
const electronBinary = createRequire(import.meta.url)("electron") as unknown as string;
// Electron needs a display; Linux CI runners have none.
export const canOpenWindow = process.platform !== "linux" || Boolean(process.env.DISPLAY);

/** Longer than the app's own wait for the backend (BACKEND_START_TIMEOUT_MS, 120 s in
 * src/main/backend/spawn.ts) plus opening the window, so a slow cold start on a CI runner is not
 * cut short by the test before the app itself would have given up. */
const MAIN_WINDOW_WAIT_MS = 180_000;
/** electron.launch (up to 180 s) + MAIN_WINDOW_WAIT_MS: for the beforeAll that launches. */
export const LAUNCH_TIMEOUT_MS = 400_000;

export interface Launched {
  app: ElectronApplication;
  page: Page;
  /** The temp folder: the backend's data in store/, Electron's profile in electron/. */
  data: string;
  /** The last lines Electron main and the backend printed, so a failure says why. */
  lastOutput: () => string;
}

/** Start AIOS; ``args`` go to Electron (``data`` is the temp folder, for paths inside it). */
export async function launch(args: (data: string) => string[] = () => []): Promise<Launched> {
  const data = mkdtempSync(path.join(tmpdir(), "aios-window-"));
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) if (v !== undefined && k !== "ELECTRON_RUN_AS_NODE") env[k] = v;
  env.AIOS_E2E_DATA = path.join(data, "store");
  // Its own profile folder: a copy of AIOS already open on this computer is not disturbed.
  const app = await electron.launch({ executablePath: electronBinary, args: [APP_DIR, `--user-data-dir=${path.join(data, "electron")}`, ...args(data)], env, timeout: 180_000 });
  const output: string[] = [];
  for (const stream of [app.process().stdout, app.process().stderr]) {
    stream?.on("data", (chunk: Buffer) => output.push(chunk.toString("utf8")));
  }
  const lastOutput = () => output.join("").split(/\r?\n/).filter(Boolean).slice(-40).join("\n");
  const page = await mainWindow(app, lastOutput);
  await page.waitForLoadState("domcontentloaded");
  return { app, page, data, lastOutput };
}

/** Close the app and remove its temp folder. */
export async function close(launched: Launched | undefined): Promise<void> {
  await launched?.app.close().catch(() => undefined);
  try {
    if (launched?.data) rmSync(launched.data, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch {
    /* in the temp folder; safe to leave */
  }
}

/** The main window (the small "Starting AIOS…" window comes first and closes). */
async function mainWindow(app: ElectronApplication, lastOutput: () => string): Promise<Page> {
  const deadline = Date.now() + MAIN_WINDOW_WAIT_MS;
  while (Date.now() < deadline) {
    const found = app.windows().find((w) => w.url().endsWith("index.html"));
    if (found) return found;
    await new Promise((r) => setTimeout(r, 500));
  }
  const open = app.windows().map((w) => w.url().slice(0, 80));
  throw new Error(
    `the main window did not open within ${MAIN_WINDOW_WAIT_MS / 1000} s ` +
      `(open windows: ${JSON.stringify(open)})\n--- app output ---\n${lastOutput()}`,
  );
}

/** Every address in a Chromium network log that is not this computer or the app's own files. */
export function outsideAddresses(log: string): string[] {
  const found = new Set<string>();
  for (const m of log.matchAll(/"(?:url|original_url|host|origin)":"([^"]+)"/g)) {
    const value = m[1]!;
    if (/^(file|data|devtools|chrome|chrome-extension|about|blob):/i.test(value)) continue;
    const host = value.replace(/^[a-z]+:\/\//i, "").replace(/[/:?].*$/, "").replace(/^\[|\]$/g, "");
    if (["127.0.0.1", "localhost", "::1", ""].includes(host)) continue;
    // Finding the Windows system proxy (WPAD: a DHCP query and a "wpad" name lookup on the local
    // network, no request sent). Network allowlist v1 rule 5: the system proxy is used if
    // configured, so its discovery is allowed; it carries no content.
    if (host === "wpad") continue;
    found.add(host);
  }
  return [...found].sort();
}
