import { spawnSync } from "node:child_process";
import path from "node:path";
import type { DesktopPlatform } from "./types.js";

/** Windows 10 and 11: the platform AIOS ships for. */
export const windows: DesktopPlatform = {
  id: "windows",
  shipped: true,
  allowsTestBuilds: false,
  updates: true,
  keyStoreUnavailable:
    "AIOS keeps its keys in Windows Credential Manager, and it could not be reached. Sign out of Windows and in again, then try again.",

  backendCommand({ packaged, resourcesPath, repoRoot }) {
    if (packaged) {
      return {
        cmd: path.join(resourcesPath, "backend", "backend.exe"),
        args: [],
        // Only what Windows and the data folder need; nothing else from the user's environment.
        env: { SystemRoot: process.env.SystemRoot ?? "", LOCALAPPDATA: process.env.LOCALAPPDATA ?? "" },
        detached: false,
      };
    }
    return {
      cmd: path.join(repoRoot, ".venv", "Scripts", "python.exe"),
      args: ["-m", "aios_backend"],
      env: { ...process.env, PYTHONUNBUFFERED: "1" },
      detached: false, // taskkill /T stops the tree
    };
  },

  logsDir(packaged) {
    // Same folder as the backend's logs (aios_common.paths.logs_dir): %LOCALAPPDATA%\AIOS\logs.
    return packaged && process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, "AIOS", "logs") : null;
  },

  // The venv's python.exe starts the real interpreter as a child, so killing the parent alone
  // would leave the backend running. taskkill /T stops the whole tree.
  stopProcessTree(child) {
    if (child.pid === undefined || child.exitCode !== null) return Promise.resolve();
    const result = spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
      windowsHide: true,
      timeout: 10_000, // never hold up quitting for good
    });
    if (result.status !== 0) child.kill();
    return Promise.resolve(); // taskkill returns once the tree is stopped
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
