/**
 * The one place in Electron main that looks at the operating system. Everything else asks
 * `currentPlatform()`; a desktop test fails if `process.platform` is read anywhere else.
 */
import { flatpak, inFlatpak } from "./flatpak.js";
import { generic } from "./generic.js";
import { linux } from "./linux.js";
import type { DesktopPlatform } from "./types.js";
import { windows } from "./windows.js";

export type { BackendCommand, BackendLocation, DesktopPlatform } from "./types.js";

/** process.platform -> implementation. Add "darwin" here when that port exists. */
const BY_NODE_PLATFORM: Partial<Record<NodeJS.Platform, DesktopPlatform>> = { win32: windows, linux };

/** Shown by the installed app on an OS it does not ship for (or not yet: Linux before B14). */
export const UNSUPPORTED_MESSAGE =
  "This version of AIOS does not run on this operating system. AIOS runs on Windows 10 and 11.";

export function platformFor(nodePlatform: NodeJS.Platform, sandboxed = false): DesktopPlatform {
  if (nodePlatform === "linux" && sandboxed) return flatpak;
  return BY_NODE_PLATFORM[nodePlatform] ?? generic;
}

export function currentPlatform(): DesktopPlatform {
  return platformFor(process.platform, inFlatpak());
}
