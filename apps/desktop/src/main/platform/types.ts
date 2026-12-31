import type { ChildProcess } from "node:child_process";
import type { MenuItemConstructorOptions } from "electron";

/** How main starts the backend: program, arguments and the (minimal) environment it gets. */
export interface BackendCommand {
  cmd: string;
  args: string[];
  env: NodeJS.ProcessEnv;
  /** Start it in its own process group (POSIX), so `stopProcessTree` can end the whole group. */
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
 * next to `windows.ts` (`macos.ts`, `linux.ts`), registered in `index.ts` (docs/platforms.md); a
 * POSIX one may reuse `posix.ts`.
 */
export interface DesktopPlatform {
  /** Same ids as the Python platform layer and build/targets.json. */
  readonly id: string;
  /** True only for an OS AIOS ships for. The installed app refuses to start on any other. */
  readonly shipped: boolean;
  /** True where a package marked as a test build may start before the OS ships (ADR 0024; as
   * `test_build` in build/targets.json). Elsewhere the mark in the package changes nothing. */
  readonly allowsTestBuilds: boolean;
  /** True: the app checks its signed update feed. False: no update check runs and the feed is
   * never contacted; a newer version is installed by hand (Linux, P6; macOS until its builds are
   * signed, ADR 0024 D2). */
  readonly updates: boolean;
  /** The "could not start" text when the backend found the OS key store locked or missing. */
  readonly keyStoreUnavailable: string;
  backendCommand(where: BackendLocation): BackendCommand;
  /** The shared log folder of the installed app (backend, evidence writer, main); null in development. */
  logsDir(packaged: boolean): string | null;
  /** Stop the backend and every process it started; settles once they are gone (or killed). */
  stopProcessTree(child: ChildProcess): Promise<void>;
  /** Electron's own folder (Chromium caches, local storage), or null for Electron's default.
   * Must not be the AIOS data folder. */
  userDataDir(): string | null;
  /** The application menu, or null to keep Electron's default one. A menu given here never
   * offers the developer tools. */
  applicationMenu(): MenuItemConstructorOptions[] | null;
  /** Ask the OS for the microphone once the page asked for it (true when allowed). */
  askMicrophone(): Promise<boolean>;
}
