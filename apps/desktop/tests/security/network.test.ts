import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { CHROMIUM_SWITCHES, disableBackgroundNetworking } from "../../src/main/chromium.js";
import { RENDERER_PREFERENCES } from "../../src/main/window.js";

/** C-01 / AC-21: Electron itself makes no network connections of its own. */
describe("ac-21 chromium background networking", () => {
  it("switches off every known background service", () => {
    const applied: string[] = [];
    disableBackgroundNetworking({ appendSwitch: (name) => void applied.push(name) });
    for (const name of [
      "disable-background-networking",
      "disable-component-update",
      "disable-domain-reliability",
      "no-pings",
      "dns-prefetch-disable",
      "disable-breakpad",
    ]) {
      expect(applied).toContain(name);
    }
    expect(applied).toHaveLength(CHROMIUM_SWITCHES.length);
  });

  it("is applied at start-up, before the app is ready", () => {
    const index = readFileSync(path.join(import.meta.dirname, "../../src/main/index.ts"), "utf8");
    const applied = index.indexOf("disableBackgroundNetworking(app.commandLine)");
    expect(applied).toBeGreaterThan(-1);
    expect(applied).toBeLessThan(index.indexOf("app.whenReady()"));
  });

  it("no window spellchecks: on Linux, Chromium downloads its dictionaries from Google", () => {
    const main = path.join(import.meta.dirname, "../../src/main");
    const sources = readdirSync(main, { recursive: true, encoding: "utf8" }).filter((f) => f.endsWith(".ts"));
    const windows = sources.flatMap((f) =>
      readFileSync(path.join(main, f), "utf8")
        .split("new BrowserWindow(")
        .slice(1)
        .map((rest) => [f, rest.slice(0, rest.indexOf("\n  });"))] as const),
    );
    expect(windows.length).toBeGreaterThanOrEqual(3);
    for (const [file, options] of windows) {
      expect(options.includes("spellcheck: false") || options.includes("...RENDERER_PREFERENCES"), file).toBe(true);
    }
    expect(RENDERER_PREFERENCES.spellcheck).toBe(false);
  });

  it("no session has a spellcheck language, so none fetches a dictionary (seen on Linux)", () => {
    const read = (f: string) => readFileSync(path.join(import.meta.dirname, "../../src/main", f), "utf8");
    const index = read("index.ts");
    const emptied = index.indexOf("session.defaultSession.setSpellCheckerLanguages([])");
    expect(emptied).toBeGreaterThan(index.indexOf("app.whenReady()"));
    expect(emptied).toBeLessThan(index.indexOf("runStartup("));
    expect(read("ipc/documents.ts")).toContain("printing.setSpellCheckerLanguages([])");
  });

  it("never starts Electron's crash reporter", () => {
    const sources = ["index.ts", "window.ts", "startup.ts", "updater.ts"].map((f) =>
      readFileSync(path.join(import.meta.dirname, "../../src/main", f), "utf8"),
    );
    for (const text of sources) expect(text).not.toMatch(/crashReporter\.start/);
  });
});
