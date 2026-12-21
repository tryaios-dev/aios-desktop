import { existsSync } from "node:fs";
import { linux } from "./linux.js";
import type { DesktopPlatform } from "./types.js";

/** Flatpak puts this file in every sandbox; nothing outside one has it. */
export const inFlatpak = (): boolean => existsSync("/.flatpak-info");

/**
 * AIOS installed as a Flatpak (ADR 0022). The backend stops as in the .deb and starts with one more
 * variable: Flatpak itself points XDG_DATA_HOME and the session bus address at what the sandbox may use. The id
 * differs, so the UI shows the right folders and how to update.
 */
export const flatpak: DesktopPlatform = {
  ...linux,
  id: "linux-flatpak",
  shipped: false, // its own switch: true only after the security review of ADR 0022

  backendCommand(where) {
    const command = linux.backendCommand(where);
    if (!where.packaged) return command;
    // The runtime's OpenSSL configuration loads a PKCS#11 engine that AIOS does not use. A backend
    // built with uv's own Python (a local build) crashes on it; CI's build does not.
    return { ...command, env: { ...command.env, OPENSSL_CONF: "/dev/null" } };
  },
};
