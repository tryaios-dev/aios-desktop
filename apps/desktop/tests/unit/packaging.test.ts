import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

/** apps/desktop/electron-builder.config.mjs, for one build target (ADR 0023). */
const DESKTOP = path.join(import.meta.dirname, "../..");
const TARGETS = JSON.parse(readFileSync(path.join(DESKTOP, "../../build/targets.json"), "utf8")) as Record<
  string,
  { platform: string; engines: { variants: string[] } }
>;

interface Resource {
  from: string;
  to: string;
}

async function configFor(target: string): Promise<Record<string, unknown> & { extraResources: Resource[] }> {
  vi.resetModules();
  vi.stubEnv("AIOS_TARGET", target);
  return (await import("../../electron-builder.config.mjs")).default;
}

afterEach(() => vi.unstubAllEnvs());

describe("packaging configuration", () => {
  it("ships every engine variant of the target, and no other", async () => {
    const config = await configFor("win-x64");
    const engines = config.extraResources.filter((r) => /^(llama|whisper)\//.test(r.to)).map((r) => r.to);
    const variants = TARGETS["win-x64"].engines.variants;
    expect(engines).toEqual([...variants.map((v) => `llama/${v}`), ...variants.map((v) => `whisper/${v}`)]);
  });

  it("points at files that exist for Windows (installer script, signing hook, icons, verifier)", async () => {
    const config = (await configFor("win-x64")) as Record<string, any>;
    const committed = [
      ...config.extraResources.map((r: Resource) => r.from).filter((from: string) => !/\/(out|dist)\b/.test(from)),
      config.win.icon,
      config.win.signtoolOptions.sign,
      config.nsis.include,
      config.nsis.installerIcon,
    ];
    for (const file of committed) expect(existsSync(path.join(DESKTOP, file)), file).toBe(true);
    expect(config.win.target).toEqual(["nsis"]);
  });

  it("refuses a target whose OS has no packaging configuration yet", async () => {
    const missing = Object.entries(TARGETS).find(
      ([id, t]) =>
        !id.startsWith("$") &&
        !id.startsWith("_") &&
        !existsSync(path.join(DESKTOP, `../../build/platforms/${t.platform}/electron-builder.mjs`)),
    );
    if (!missing) return; // every OS has one
    await expect(configFor(missing[0])).rejects.toThrow(/no packaging configuration/);
  });
});

describe("macOS packaging (ad-hoc signed test build)", () => {
  it("makes an arm64 disk image and zip, without a Developer ID, with the microphone reason and the verifier", async () => {
    const config = (await configFor("macos-arm64")) as Record<string, any>;
    expect(config.mac.target).toEqual([
      { target: "dmg", arch: ["arm64"] },
      { target: "zip", arch: ["arm64"] },
    ]);
    expect(config.mac.identity).toBeNull();
    expect(config.mac.minimumSystemVersion).toBe("15.0"); // ADR 0023, D7
    expect(config.mac.extendInfo.NSMicrophoneUsageDescription).toMatch(/dictate/);
    const to = config.extraResources.map((r: Resource) => r.to);
    expect(to).toEqual(
      expect.arrayContaining(["verifier/aios-verify.sh", "llama/metal", "whisper/metal", "test-build.txt"]),
    );
    expect(to).not.toContain("llama/vulkan");
    for (const file of [config.mac.icon, config.mac.entitlements])
      expect(existsSync(path.join(DESKTOP, file)), file).toBe(true);
  });

  it("signs the app ad hoc after packing it, and only on macOS (ADR 0023, D2)", async () => {
    const config = (await configFor("macos-arm64")) as Record<string, any>;
    const { default: adhocSign } = await import("../../../../build/platforms/macos/adhoc-sign.mjs");
    expect(config.afterPack).toBe(adhocSign);
    const calls: string[][] = [];
    const run = (cmd: string, args: string[]) => void calls.push([cmd, ...args]);
    const context = { appOutDir: "out", packager: { appInfo: { productFilename: "AIOS" } } };
    await adhocSign({ ...context, electronPlatformName: "win32" }, run);
    expect(calls).toEqual([]);
    await adhocSign({ ...context, electronPlatformName: "darwin" }, run);
    const app = path.join("out", "AIOS.app");
    expect(calls).toEqual([
      ["codesign", "--force", "--deep", "--sign", "-", app],
      ["codesign", "--verify", "--deep", "--strict", "--verbose=2", app],
    ]);
  });

  it("lets no other package start before its OS ships", async () => {
    for (const id of ["win-x64", "linux-x64"]) {
      const config = await configFor(id);
      expect(config.extraResources.map((r) => r.to), id).not.toContain("test-build.txt");
    }
  });
});
