import { describe, expect, it } from "vitest";
import { stopBackendBeforeQuit } from "../../src/main/quit.js";

function setup(stop: () => Promise<void>) {
  const calls: string[] = [];
  const queued: (() => void)[] = [];
  const handler = stopBackendBeforeQuit({
    stopBackend: () => {
      calls.push("stop");
      return stop();
    },
    markQuitting: () => calls.push("quitting"),
    quit: () => calls.push("quit"),
    later: (fn) => queued.push(fn),
  });
  let prevented = 0;
  const event = { preventDefault: () => void prevented++ };
  return { calls, queued, handler, event, prevented: () => prevented };
}

describe("quitting stops the backend first", () => {
  it("holds the first quit back, stops the backend, then quits on a later turn", async () => {
    const t = setup(() => Promise.resolve()); // settles at once, as on Windows
    t.handler(t.event);
    expect(t.prevented()).toBe(1);
    await Promise.resolve();
    await Promise.resolve();
    // Not inside Electron's will-quit: a quit there is ignored and the app would never exit.
    expect(t.calls).toEqual(["quitting", "stop"]);
    expect(t.queued).toHaveLength(1);
    t.queued[0]!();
    expect(t.calls).toEqual(["quitting", "stop", "quit"]);
    t.handler(t.event); // the second will-quit goes through
    expect(t.prevented()).toBe(1);
  });

  it("still quits when the stop fails", async () => {
    const t = setup(() => Promise.reject(new Error("taskkill failed")));
    t.handler(t.event);
    await new Promise((r) => setTimeout(r, 0));
    t.queued[0]!();
    expect(t.calls.at(-1)).toBe("quit");
  });
});
