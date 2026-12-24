import type { MenuKind } from "../menu.js";
import type { ChildProcess } from "node:child_process";

/** How main starts the backend: program, arguments and the (minimal) environment it gets. */
export interface BackendCommand {
  cmd: string;
  args: string[];
  env: NodeJS.ProcessEnv;
  /** Start the backend in its own process group, so `stopProcessTree` can end the group. */
  detached?: boolean;
}

export interface BackendLocation {
  /** True in the installed app, false under `pnpm dev:desktop`. */
  packaged: boolean;
  /** Electron's `process.resourcesPath` (installed app). */
  resourcesPath: string;
  /** The repository root (development). */
  repoRoot: string;
}

/**
 * Everything in Electron main that depends on the operating system. Each OS is one implementation
 * next to `windows.ts` (`linux.ts`), registered in `index.ts` (docs/platforms.md).
 */
export interface DesktopPlatform {
  /** Same ids as the Python platform layer: "windows", "linux", later e.g. "macos". */
  readonly id: string;
  /** True only for an OS AIOS ships for. The installed app refuses to start on any other. */
  readonly shipped: boolean;
  /** True: the app checks its signed update feed. False: no update check runs and the feed is
   * never contacted; a newer version is installed by hand (Linux, P6). */
  readonly updates: boolean;
  /** The "could not start" text when the backend found the OS key store locked or missing. */
  readonly keyStoreUnavailable: string;
  /** The application menu (S8): "none" where copy and paste work without one, "edit" where they
   * come from an Edit menu. See ../menu.ts. */
  readonly menu: MenuKind;
  backendCommand(where: BackendLocation): BackendCommand;
  /** The shared log folder of the installed app (backend, evidence writer, main); null in development. */
  logsDir(packaged: boolean): string | null;
  /** Stop the backend and every process it started. */
  stopProcessTree(child: ChildProcess): void;
}
