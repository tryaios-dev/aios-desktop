import { mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";

const app = {
  isPackaged: true,
  commandLine: { appendSwitch: vi.fn() },
  requestSingleInstanceLock: () => true,
  whenReady: () => Promise.resolve(),
  on: vi.fn(),
  quit: vi.fn(),
};
const dialog = { showErrorBox: vi.fn(), showMessageBox: vi.fn(async () => ({ response: 1 })) }; // Quit
const platform = {
  shipped: false,
  updates: false,
  keyStoreUnavailable: "locked",
  logsDir: () => logs,
  userDataDir: () => null,
  applicationMenu: () => null,
};
const startBackend = vi.fn(() => Promise.reject(new Error(failure)));
let failure = "";
let home = "";
let logs = "";

vi.mock("electron", () => ({ app, dialog, BrowserWindow: { getAllWindows: () => [] }, Menu: {} }));
// Not a test build of a port (ADR 0023): an unshipped OS refuses to start.
vi.mock("../../src/main/testBuild.js", () => ({ isTestBuild: () => false, TEST_BUILD_NOTICE: {} }));
vi.mock("../../src/main/platform/index.js", () => ({ currentPlatform: () => platform, UNSUPPORTED_MESSAGE: "no" }));
vi.mock("../../src/main/backend/spawn.js", () => ({ startBackend, stopBackend: async () => undefined }));
vi.mock("../../src/main/ipc/index.js", () => ({ registerIpc: vi.fn() }));
vi.mock("../../src/main/updater.js", () => ({ initUpdater: vi.fn() }));
vi.mock("../../src/main/window.js", () => ({ createStartupWindow: () => ({ isDestroyed: () => false }), createMainWindow: vi.fn() }));

/** What the installed app has written by the time it gives up. */
describe("r3 b14 a start that is refused", () => {
  beforeEach(() => {
    vi.resetModules();
    app.quit.mockClear();
    dialog.showMessageBox.mockClear();
    platform.shipped = true;
    home = mkdtempSync(path.join(tmpdir(), "aios-home-"));
    logs = path.join(home, "aios", "logs");
  });

  it("writes nothing on an OS AIOS does not ship for", async () => {
    platform.shipped = false;
    await import("../../src/main/index.js");
    await vi.waitFor(() => expect(app.quit).toHaveBeenCalled());
    expect(dialog.showErrorBox).toHaveBeenCalled();
    expect(startBackend).not.toHaveBeenCalled();
    expect(readdirSync(home)).toEqual([]);
  });

  /** Start with a backend that fails with `code`, and quit when AIOS says it could not start. */
  const refusedWith = async (code: string) => {
    failure = code;
    await import("../../src/main/index.js");
    await vi.waitFor(() => expect(app.quit).toHaveBeenCalled());
    expect(dialog.showMessageBox).toHaveBeenCalledOnce();
  };

  it("writes nothing while the key store is locked or missing (T6)", async () => {
    await refusedWith("backend_exit_5");
    expect(readdirSync(home)).toEqual([]);
  });

  it("notes any other failed start in its log, in a private folder", async () => {
    await refusedWith("backend_start_timeout");
    expect(readdirSync(home, { recursive: true }).sort()).toEqual(["aios", path.join("aios", "logs"), path.join("aios", "logs", "main.log")]);
    expect(readFileSync(path.join(logs, "main.log"), "utf8")).toContain('"errorCode":"backend_start_timeout"');
    if (process.platform !== "win32")
      for (const dir of [logs, path.dirname(logs)]) expect(statSync(dir).mode & 0o777, dir).toBe(0o700);
  });

  it("still says what went wrong when the log folder cannot be made", async () => {
    writeFileSync(path.join(home, "aios"), "a file where the folder should be");
    await refusedWith("backend_start_timeout");
  });
});
