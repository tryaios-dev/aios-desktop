import path from "node:path";
import type { DesktopPlatform } from "./types.js";

/**
 * Ubuntu Desktop 24.04 and 26.04 LTS, x86_64 (AIOS for Linux Requirements v1.0, B8). Installed
 * from the .deb into /opt/AIOS; data in ~/.local/share/aios (or $XDG_DATA_HOME/aios).
 *
 * `shipped` stays false until the security review of the Linux rules (B14): until then the
 * installed app refuses to start on Linux.
 */

/** B8: the backend gets only these from the person's environment, nothing else. */
export function linuxBackendEnv(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const out: NodeJS.ProcessEnv = { HOME: env.HOME ?? "" };
  // Where the data folder is.
  if (env.XDG_DATA_HOME) out.XDG_DATA_HOME = env.XDG_DATA_HOME;
  // The way to the login keyring (Secret Service, B3).
  if (env.DBUS_SESSION_BUS_ADDRESS) out.DBUS_SESSION_BUS_ADDRESS = env.DBUS_SESSION_BUS_ADDRESS;
  // The system proxy for model downloads. Linux tools set either spelling.
  const proxy = env.HTTPS_PROXY ?? env.https_proxy;
  if (proxy) out.HTTPS_PROXY = proxy;
  const noProxy = env.NO_PROXY ?? env.no_proxy;
  if (noProxy) out.NO_PROXY = noProxy;
  return out;
}

/** Same folder as `aios_common.platforms.linux.LinuxPlatform.data_dir`. */
export function linuxDataDir(env: NodeJS.ProcessEnv): string {
  const xdg = env.XDG_DATA_HOME;
  const base = xdg && path.isAbsolute(xdg) ? xdg : path.join(env.HOME ?? "", ".local", "share");
  return path.join(base, "aios");
}

/** Ends the backend's process group (B8): the backend, and anything still in its group. */
export function killGroup(pid: number, kill: (pid: number, signal: NodeJS.Signals) => void = process.kill): boolean {
  try {
    kill(-pid, "SIGKILL");
    return true;
  } catch {
    return false; // already gone
  }
}

export const linux: DesktopPlatform = {
  id: "linux",
  shipped: false, // B14: true only after the security review of the Linux rules
  allowsTestBuilds: false, // refuses to start until that review, whatever the package holds
  updates: false, // P6: no update check on Linux; a newer .deb is installed by hand
  keyStoreUnavailable:
    "AIOS keeps its keys in your login keyring. The keyring is locked or not available on this computer. Unlock it and try again.",

  backendCommand({ packaged, resourcesPath, repoRoot }) {
    if (packaged) {
      return {
        cmd: path.join(resourcesPath, "backend", "backend"),
        args: [],
        env: linuxBackendEnv(process.env),
        detached: true, // its own process group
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
    return packaged && process.env.HOME ? path.join(linuxDataDir(process.env), "logs") : null;
  },

  // The engines and the evidence writer also die with the backend on their own (PR_SET_PDEATHSIG,
  // B6); ending the group covers the moment before they are started.
  stopProcessTree(child) {
    if (child.pid === undefined || child.exitCode !== null) return Promise.resolve();
    if (!killGroup(child.pid)) child.kill("SIGKILL");
    return Promise.resolve(); // SIGKILL: nothing in the group runs on
  },

  // Electron's default folder (~/.config/AIOS) is not the AIOS data folder here.
  userDataDir() {
    return null;
  },

  applicationMenu() {
    return null; // Electron's default menu, as on Windows
  },

  async askMicrophone() {
    return true; // no OS prompt for the microphone; the page's own permission check is enough
  },
};
