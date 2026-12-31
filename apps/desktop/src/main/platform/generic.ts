import path from "node:path";
import { stopProcessGroup } from "./posix.js";
import type { DesktopPlatform } from "./types.js";

/**
 * Development fallback for an OS AIOS does not ship for (a developer's Mac or Linux machine):
 * `pnpm dev:desktop` works there, the installed app does not. A real port replaces it.
 */
export const generic: DesktopPlatform = {
  id: "generic",
  shipped: false,
  allowsTestBuilds: false,
  updates: false,
  keyStoreUnavailable: "AIOS could not reach the key store of this computer.",

  backendCommand({ repoRoot }) {
    return {
      cmd: path.join(repoRoot, ".venv", "bin", "python"),
      args: ["-m", "aios_backend"],
      env: { ...process.env, PYTHONUNBUFFERED: "1" },
      detached: true,
    };
  },

  logsDir() {
    return null; // development only: logs go to the terminal
  },

  stopProcessTree(child) {
    return stopProcessGroup(child);
  },

  userDataDir() {
    return null; // Electron's default folder is not the AIOS data folder here
  },

  applicationMenu() {
    return null; // Electron's default menu, as before
  },

  async askMicrophone() {
    return true; // the OS asks on its own when the page first records
  },
};
