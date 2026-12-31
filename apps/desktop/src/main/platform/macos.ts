import os from "node:os";
import path from "node:path";
import { systemPreferences } from "electron";
import { stopProcessGroup } from "./posix.js";
import type { DesktopPlatform } from "./types.js";

/** The AIOS data folder; the same as the Python layer's (aios_common.platforms.macos). */
const dataDir = () => path.join(os.homedir(), "Library", "Application Support", "AIOS");

/**
 * macOS on Apple silicon: being ported, not shipped yet (ADR 0024). The backend runs in its own
 * process group, like on every POSIX system (posix.ts).
 */
export const macos: DesktopPlatform = {
  id: "macos",
  shipped: false,
  allowsTestBuilds: true, // ADR 0024: testers may start it before it ships
  // No signed update feed until macOS builds are signed and notarised (ADR 0024, D2): no update
  // check runs and the feed is never contacted.
  updates: false,
  keyStoreUnavailable:
    "AIOS keeps its keys in your login keychain. The keychain is locked or could not be reached. Unlock it and try again.",

  backendCommand({ packaged, resourcesPath, repoRoot }) {
    if (packaged) {
      return {
        cmd: path.join(resourcesPath, "backend", "backend"),
        args: [],
        // Only what the backend needs: the home folder (data folder, Keychain) and temp.
        env: { HOME: os.homedir(), TMPDIR: process.env.TMPDIR ?? os.tmpdir() },
        detached: true,
      };
    }
    return {
      cmd: path.join(repoRoot, ".venv", "bin", "python"),
      args: ["-m", "aios_backend"],
      env: { ...process.env, PYTHONUNBUFFERED: "1" },
      detached: true,
    };
  },

  logsDir(packaged) {
    // Same folder as the backend's logs (aios_common.paths.logs_dir).
    return packaged ? path.join(dataDir(), "logs") : null;
  },

  stopProcessTree(child) {
    return stopProcessGroup(child);
  },

  // Electron's default folder is ~/Library/Application Support/AIOS, the AIOS data folder itself.
  userDataDir() {
    return path.join(dataDir(), "electron");
  },

  // A Mac app always has a menu: the app, editing (copy and paste need it) and the window. No View
  // menu, so no developer tools.
  applicationMenu() {
    return [{ role: "appMenu" }, { role: "editMenu" }, { role: "windowMenu" }];
  },

  // macOS asks the user once and remembers; the page's own permission check comes first.
  async askMicrophone() {
    return systemPreferences.askForMediaAccess("microphone");
  },
};
