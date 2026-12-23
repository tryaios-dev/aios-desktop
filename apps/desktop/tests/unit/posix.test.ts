import { spawn } from "node:child_process";
import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({}));

const alive = (pid: number) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};

async function until(cond: () => boolean, timeoutMs = 5_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (!cond()) {
    if (Date.now() > deadline) throw new Error("condition not reached");
    await new Promise((r) => setTimeout(r, 25));
  }
}

describe.skipIf(process.platform === "win32")("POSIX process group stop (ADR 0023)", () => {
  it("stops the backend and every process it started", async () => {
    const { stopProcessGroup } = await import("../../src/main/platform/posix.js");
    // A parent that starts a child of its own, like the dev launcher's python starting the backend.
    const parent = spawn("sh", ["-c", "sleep 60 & echo $!; wait"], {
      detached: true,
      stdio: ["ignore", "pipe", "ignore"],
    });
    const grandchild = await new Promise<number>((resolve) =>
      parent.stdout!.once("data", (d: Buffer) => resolve(Number(d.toString().trim()))),
    );
    expect(alive(grandchild)).toBe(true);
    await stopProcessGroup(parent, 2_000);
    await until(() => parent.exitCode !== null || parent.signalCode !== null);
    expect(alive(grandchild)).toBe(false); // the child it started is gone once the stop settles
  });

  it("kills what ignores SIGTERM after the grace period, and settles only then", async () => {
    const { stopProcessGroup } = await import("../../src/main/platform/posix.js");
    const stubborn = spawn("sh", ["-c", "trap '' TERM; sleep 60 & wait"], { detached: true, stdio: "ignore" });
    await new Promise((r) => setTimeout(r, 100));
    const started = Date.now();
    await stopProcessGroup(stubborn, 300);
    expect(Date.now() - started).toBeGreaterThanOrEqual(300);
    await until(() => stubborn.signalCode !== null || stubborn.exitCode !== null);
  });

  it("kills a child that outlives the backend after SIGTERM", async () => {
    const { stopProcessGroup } = await import("../../src/main/platform/posix.js");
    // The leader exits on SIGTERM at once; its child ignores SIGTERM, as a hung engine would.
    const leader = spawn("sh", ["-c", "sh -c \"trap '' TERM; echo \\$\\$; sleep 60\" & wait"], {
      detached: true,
      stdio: ["ignore", "pipe", "ignore"],
    });
    const engine = await new Promise<number>((resolve) =>
      leader.stdout!.once("data", (d: Buffer) => resolve(Number(d.toString().trim()))),
    );
    await stopProcessGroup(leader, 300);
    await until(() => !alive(engine), 2_000);
  });

  it("does nothing for a process that already ended", async () => {
    const { stopProcessGroup } = await import("../../src/main/platform/posix.js");
    const done = spawn("true", [], { detached: true });
    await new Promise((r) => done.once("exit", r));
    await expect(stopProcessGroup(done)).resolves.toBeUndefined();
  });
});
