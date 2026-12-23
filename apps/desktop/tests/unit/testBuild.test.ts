import { mkdtempSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { isTestBuild, TEST_BUILD_MARKER } from "../../src/main/testBuild.js";

describe("test builds of a port (ADR 0023)", () => {
  it("are recognised by the marker in the resources folder, and only by it", () => {
    const resources = mkdtempSync(path.join(os.tmpdir(), "aios-resources-"));
    expect(isTestBuild(resources)).toBe(false);
    writeFileSync(path.join(resources, TEST_BUILD_MARKER), "test build");
    expect(isTestBuild(resources)).toBe(true);
  });
});
