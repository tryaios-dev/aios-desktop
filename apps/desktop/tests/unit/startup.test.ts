import { spawn, type ChildProcess } from "node:child_process";
import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({ app: { isPackaged: false } }));

// A fake backend: a Node process that reads its stdin and never prints READY.
const started: ChildProcess[] = [];
vi.mock("../../src/main/platform/index.js", () => ({
  currentPlatform: () => ({
    backendCommand: () => ({
      cmd: process.execPath,
      args: ["-e", "process.stdin.resume(); setInterval(() => {}, 1000)"],
      env: process.env,
    }),
    stopProcessTree: (c: ChildProcess) => {
      started.push(c);
      c.kill();
    },
  }),
}));

const { BACKEND_START_TIMEOUT_MS, startBackend, stopBackend } = await import("../../src/main/backend/spawn.js");
const { onSecondInstance, runStartup } = await import("../../src/main/startup.js");
type Deps = Parameters<typeof runStartup>[0];

const exited = (c: ChildProcess) =>
  c.exitCode !== null || c.signalCode !== null ? Promise.resolve() : new Promise((r) => c.once("exit", r));

function deps(over: Partial<Deps>): Deps & { calls: string[] } {
  const calls: string[] = [];
  return {
    calls,
    showStarting: () => void calls.push("starting"),
    startBackend: async () => ({ apiPort: 1, client: {} as never }),
    stopBackend: async () => void calls.push("stop"),
    openApp: async () => void calls.push("open"),
    askRetryOrQuit: async (code) => (calls.push(`ask:${code}`), "quit"),
    quit: () => void calls.push("quit"),
    quitting: () => false,
    ...over,
  };
}

describe("app start-up (bug 1: no window on a slow first start)", () => {
  it("waits 120 s for the backend, as the contract says", () => {
    expect(BACKEND_START_TIMEOUT_MS).toBe(120_000);
  });

  it("a backend that never prints READY gives the error screen, and Quit leaves no process", async () => {
    const d = deps({ startBackend: () => startBackend(300), stopBackend });
    const result = await runStartup(d);
    expect(result).toBeNull();
    expect(d.calls).toEqual(["starting", "ask:backend_start_timeout", "quit"]);
    expect(started).toHaveLength(1);
    await exited(started[0]!);
    expect(started[0]!.exitCode !== null || started[0]!.signalCode !== null).toBe(true);
  });

  it("shows the start-up window before the backend starts", async () => {
    const d = deps({});
    d.startBackend = async () => {
      expect(d.calls).toEqual(["starting"]);
      return { apiPort: 1, client: {} as never };
    };
    expect(await runStartup(d)).not.toBeNull();
    expect(d.calls).toEqual(["starting", "open"]);
  });

  it("Retry starts the backend again and then opens the app", async () => {
    let attempts = 0;
    const d = deps({
      startBackend: async () => {
        if (++attempts === 1) throw new Error("backend_exit_1");
        return { apiPort: 1, client: {} as never };
      },
      askRetryOrQuit: async (code) => (d.calls.push(`ask:${code}`), "retry"),
    });
    expect(await runStartup(d)).not.toBeNull();
    expect(d.calls).toEqual(["starting", "stop", "ask:backend_exit_1", "starting", "open"]);
  });

  it("asks nothing when the user already closed AIOS", async () => {
    const d = deps({ startBackend: async () => Promise.reject(new Error("backend_exit_1")), quitting: () => true });
    expect(await runStartup(d)).toBeNull();
    expect(d.calls).toEqual(["starting", "stop"]);
  });

  it("never shows an error message's text, only a code", async () => {
    const d = deps({ startBackend: async () => Promise.reject(new Error("spawn C:\\some path ENOENT")) });
    await runStartup(d);
    expect(d.calls).toContain("ask:backend_start_failed");
  });
});

describe("second launch", () => {
  const win = () => ({ isMinimized: () => true, restore: vi.fn(), show: vi.fn(), focus: vi.fn() });

  it("opens a window when none exists", () => {
    const reopen = vi.fn();
    onSecondInstance([], reopen);
    expect(reopen).toHaveBeenCalledOnce();
  });

  it("brings the existing window forward", () => {
    const w = win();
    const reopen = vi.fn();
    onSecondInstance([w], reopen);
    expect(reopen).not.toHaveBeenCalled();
    expect(w.restore).toHaveBeenCalled();
    expect(w.focus).toHaveBeenCalled();
  });
});

describe("start-up window text", () => {
  it("says why it is slow only once the start is slow", async () => {
    vi.doMock("electron", () => ({ app: {}, BrowserWindow: class {}, shell: {} }));
    const { startupPage, SLOW_START_HINT_MS } = await import("../../src/main/window.js");
    expect(startupPage(false)).toContain("Starting AIOS");
    expect(startupPage(false)).not.toContain("first time");
    expect(startupPage(true)).toContain("first time after installing");
    expect(SLOW_START_HINT_MS).toBe(5_000);
  });
});

/** C-04: after a rollback to an older version the backend exits with 4 (data from a newer AIOS). */
describe("ac-21 start failure after a rollback", () => {
  it("explains newer data and offers no retry", async () => {
    const { startFailureText } = await import("../../src/main/startup.js");
    const newer = startFailureText("backend_exit_4");
    expect(newer.canRetry).toBe(false);
    expect(newer.detail).toContain("newer version of AIOS");
    expect(newer.detail).toContain("has not been changed");
  });

  it("keeps Retry for any other failure", async () => {
    const { startFailureText } = await import("../../src/main/startup.js");
    expect(startFailureText("backend_start_timeout").canRetry).toBe(true);
  });
});

/** R3 / T6: the backend exits with 5 when the key store is locked or missing; the dialog says why. */
describe("r3 start failure when the key store is unavailable", () => {
  it("shows the platform's key store text with its own code, and offers Retry", async () => {
    const { startFailureText } = await import("../../src/main/startup.js");
    const { linux: linuxPlatform } = await import("../../src/main/platform/linux.js");
    const { windows: windowsPlatform } = await import("../../src/main/platform/windows.js");
    const linux = startFailureText("backend_exit_5", linuxPlatform.keyStoreUnavailable);
    expect(linux.canRetry).toBe(true);
    expect(linux.detail).toContain("AIOS keeps its keys in your login keyring.");
    expect(linux.detail).toContain("Unlock it and try again.");
    expect(linux.detail).toContain("Code: backend_exit_5");
    const windows = startFailureText("backend_exit_5", windowsPlatform.keyStoreUnavailable);
    expect(windows.detail).toContain("Windows Credential Manager");
  });
});

/** Crash recovery: a backend that stops while AIOS is open is started again (report 16 Nov, D-07). */
describe("a backend that exits while AIOS is open", () => {
  type SDeps = Parameters<typeof import("../../src/main/startup.js").superviseBackend>[1];

  function handle(port: number) {
    let exit!: (code: number | null) => void;
    const exited = new Promise<number | null>((r) => (exit = r));
    return { apiPort: port, client: {} as never, exited, exit };
  }

  function sdeps(over: Partial<SDeps>): SDeps & { calls: string[] } {
    const calls: string[] = [];
    return {
      calls,
      startBackend: async () => handle(99),
      stopBackend: async () => void calls.push("stop"),
      replaced: (b) => void calls.push(`replaced:${b.apiPort}`),
      askRestartOrQuit: async (code) => (calls.push(`ask:${code}`), "quit"),
      quit: () => void calls.push("quit"),
      quitting: () => false,
      ...over,
    };
  }

  it("is started again without asking, and the app uses the new one", async () => {
    const { superviseBackend } = await import("../../src/main/startup.js");
    const first = handle(1);
    const second = handle(2);
    let quitting = false;
    const d = sdeps({ startBackend: async () => second, quitting: () => quitting });
    const done = superviseBackend(first, d);
    first.exit(1);
    await vi.waitFor(() => expect(d.calls).toEqual(["replaced:2"]));
    quitting = true;
    second.exit(0);
    await done;
    expect(d.calls).toEqual(["replaced:2"]);
  });

  it("asks Restart or Quit when it keeps stopping", async () => {
    const { superviseBackend, QUIET_RESTARTS } = await import("../../src/main/startup.js");
    const handles = Array.from({ length: QUIET_RESTARTS + 1 }, (_, i) => handle(10 + i));
    let next = 0;
    const d = sdeps({ startBackend: async () => handles[next++]!, now: () => 1_000 });
    const first = handle(1);
    const done = superviseBackend(first, d);
    // Every backend stops at once, within the same minute.
    [first, ...handles].forEach((h) => h.exit(3));
    await vi.waitFor(() => expect(d.calls.at(-1)).toBe("quit"));
    await done;
    expect(d.calls.filter((c) => c.startsWith("replaced"))).toHaveLength(QUIET_RESTARTS);
    expect(d.calls).toContain("ask:backend_exit_3");
  });

  it("does nothing when the user is closing AIOS", async () => {
    const { superviseBackend } = await import("../../src/main/startup.js");
    const first = handle(1);
    const d = sdeps({ quitting: () => true });
    const done = superviseBackend(first, d);
    first.exit(0);
    await done;
    expect(d.calls).toEqual([]);
  });
});
