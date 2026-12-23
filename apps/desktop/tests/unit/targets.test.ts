import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({}));

/** build/targets.json (ADR 0023): one entry per OS and architecture AIOS can be built for. */
interface Target {
  platform: string;
  node: NodeJS.Platform;
  shipped: boolean;
}

const FILE = path.join(import.meta.dirname, "../../../../build/targets.json");
const TARGETS = Object.entries(JSON.parse(readFileSync(FILE, "utf8")) as Record<string, Target>).filter(
  ([id]) => !id.startsWith("$") && !id.startsWith("_"),
);

describe("build targets", () => {
  it("lists at least the Windows, macOS and Linux targets", () => {
    expect(TARGETS.map(([id]) => id)).toEqual(expect.arrayContaining(["win-x64", "macos-arm64", "linux-x64"]));
  });

  it("marks a target shipped exactly when the Electron platform layer ships for its OS", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    for (const [id, target] of TARGETS) {
      const chosen = platformFor(target.node);
      expect(chosen.shipped, id).toBe(target.shipped);
      if (target.shipped) expect(chosen.id, id).toBe(target.platform);
    }
  });
});
