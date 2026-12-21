// electron-updater is CommonJS; named ESM imports fail at runtime, so take the default export.
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { app } from "electron";
import updater from "electron-updater";
import type { BackendHandle } from "./backend/spawn.js";
import { log } from "./logging.js";
import { currentPlatform } from "./platform/index.js";

/** Created on first use: constructing it reads the app version from Electron. */
const autoUpdater = () => updater.autoUpdater;
const DAY = 24 * 60 * 60 * 1000;

interface Found {
  version: string;
  size_bytes: number;
}

/** The settings fields the schedule needs (GET /settings). */
export interface CheckSettings {
  update_check: boolean;
  last_update_check: string | null;
}

/**
 * At start and at most once a day (M-18): the last check time is kept by the backend, so twenty
 * restarts in a day still give one check. Never while the switch is off.
 */
export function checkIsDue(settings: CheckSettings, now = Date.now()): boolean {
  if (!settings.update_check) return false;
  if (!settings.last_update_check) return true;
  const last = Date.parse(settings.last_update_check);
  return Number.isNaN(last) || now - last >= DAY;
}

/** Strictly newer by major.minor.patch; anything unreadable counts as not newer. */
export function isNewer(candidate: string, current: string): boolean {
  const parse = (v: string) => (/^\d+\.\d+\.\d+$/.test(v) ? v.split(".").map(Number) : null);
  const a = parse(candidate);
  const b = parse(current);
  if (!a || !b) return false;
  for (let i = 0; i < 3; i++) if (a[i]! !== b[i]!) return a[i]! > b[i]!;
  return false;
}

interface UpdaterOptions {
  autoDownload: boolean;
  allowDowngrade: boolean;
  allowPrerelease: boolean;
  autoInstallOnAppQuit: boolean;
}

/** The installer's Authenticode signature is checked by electron-updater against publisherName
 * before it runs. latest.yml itself is not signed: it only names the installer and its SHA-512.
 * Downgrades and pre-releases are never installed. */
export function configureUpdater(target: UpdaterOptions, packaged: boolean): void {
  target.autoDownload = packaged;
  target.allowDowngrade = false;
  target.allowPrerelease = false;
  // Installed only after the person pressed "Install when I close AIOS" (design 0.9.4).
  target.autoInstallOnAppQuit = false;
}

/* ------------------------------------------------------------------ install when AIOS closes */
/** The update the person chose to install, kept so the next start can say how it went. Holds two
 * version numbers and nothing else. */
interface Pending {
  version: string;
  from: string;
}

const pendingFile = () => join(app.getPath("userData"), "update-pending.json");

function readPending(): Pending | null {
  try {
    const raw = JSON.parse(readFileSync(pendingFile(), "utf8")) as Partial<Pending>;
    return typeof raw.version === "string" && typeof raw.from === "string"
      ? { version: raw.version, from: raw.from }
      : null;
  } catch {
    return null;
  }
}

export type UpdateOutcome = { kind: "installed" | "failed"; version: string } | null;

/** What happened to an update chosen before this start: installed (this is the new version), or
 * failed (still the old one; the installer leaves the data folder as it was). */
export function outcomeFor(pending: Pending | null, current: string): UpdateOutcome {
  if (!pending) return null;
  if (!isNewer(pending.version, current)) return { kind: "installed", version: current };
  return { kind: "failed", version: pending.version };
}

let outcome: UpdateOutcome | undefined;

/** Read once per start, so every screen that asks gets the same answer. A failed update is tried
 * again when AIOS next closes ("AIOS will try again next time it starts"). */
export function takeUpdateOutcome(): UpdateOutcome {
  if (outcome !== undefined) return outcome;
  const pending = readPending();
  outcome = outcomeFor(pending, app.getVersion());
  if (outcome?.kind === "installed") rmSync(pendingFile(), { force: true });
  if (outcome?.kind === "failed" && app.isPackaged) autoUpdater().autoInstallOnAppQuit = true;
  return outcome;
}

/** "Install when I close AIOS": the signed update downloads (if it has not yet) and installs when
 * AIOS closes. False when there is nothing to install (a development build has no feed). */
export function installOnClose(version: string): boolean {
  if (!app.isPackaged || !currentPlatform().updates || !isNewer(version, app.getVersion())) return false;
  writeFileSync(pendingFile(), JSON.stringify({ version, from: app.getVersion() } satisfies Pending), "utf8");
  autoUpdater().autoInstallOnAppQuit = true;
  return true;
}

/** Ask the signed update feed. Only the installed app has a feed; dev builds find nothing. A
 * platform without in-app updates (Linux, P6) never contacts the feed (R10). */
async function askFeed(): Promise<Found | null> {
  if (!app.isPackaged || !currentPlatform().updates) return null;
  const result = await autoUpdater().checkForUpdates();
  const info = result?.updateInfo;
  if (!info || !isNewer(info.version, app.getVersion())) return null; // no downgrade (M-18)
  const size = info.files.reduce((sum, f) => sum + (f.size ?? 0), 0);
  return { version: info.version, size_bytes: size };
}

/** Check now and record the result in the backend (Settings > General shows it).
 * `manual`: the user pressed "Check now", which is recorded even while automatic checks are off. */
export async function checkForUpdate(backend: BackendHandle, manual = false): Promise<unknown> {
  let found: Found | null = null;
  try {
    found = await askFeed();
  } catch {
    // Offline or feed unreachable: keep working and record that nothing was found.
    log("updater.check_failed", { component: "updater" });
  }
  return backend.client.request("POST", "/settings/update-check", { update_available: found, manual });
}

/**
 * Check at start and at most once a day, signed updates only, and only while the update check
 * is switched on in Settings (M-17). A feed that cannot be reached is logged and ignored.
 */
export function initUpdater(current: () => BackendHandle): void {
  configureUpdater(autoUpdater(), app.isPackaged);
  autoUpdater().on("error", () => log("updater.error", { component: "updater" }));
  const tick = async () => {
    try {
      const backend = current(); // the backend running now: crash recovery may have replaced it
      const settings = await backend.client.request<CheckSettings>("GET", "/settings");
      if (checkIsDue(settings)) await checkForUpdate(backend);
    } catch {
      log("updater.check_failed", { component: "updater" });
    }
  };
  void tick();
  setInterval(() => void tick(), 60 * 60 * 1000); // look hourly; checkIsDue allows one a day
}
