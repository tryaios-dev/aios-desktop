/**
 * M-03: the real app in a real window. Electron starts from source with the built UI, the real
 * preload and main, and the throw-away e2e backend (test profile, own temp folder, never the key
 * store or anyone's data; see withTestBackend in src/main/backend/spawn.ts). Playwright drives
 * the window. The full-stack suite (apps/ui/e2e) covers every feature in detail; this one proves
 * the pieces work together in Electron itself.
 *
 * Run with `pnpm --filter @aios/desktop test:window` (builds the UI and main first).
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import type { Page } from "playwright-core";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { canOpenWindow, close, launch, LAUNCH_TIMEOUT_MS, outsideAddresses, type Launched } from "./launch";

let launched: Launched | undefined;
let page: Page;
/** What the page reported as refused by its Content Security Policy. */
const refused: string[] = [];

const netLog = () => path.join(launched!.data, "net-log.json");

beforeAll(async () => {
  if (!canOpenWindow) return;
  // Chromium's own network log for the whole run (C-01, L-02): every connection the app's
  // Chromium side makes, read after the app has closed.
  launched = await launch((data) => [`--log-net-log=${path.join(data, "net-log.json")}`]);
  page = launched.page;
  page.on("console", (m) => {
    if (m.type() === "error" && m.text().startsWith("Refused to")) refused.push(m.text().slice(0, 120));
  });
}, LAUNCH_TIMEOUT_MS);

afterAll(() => close(launched));

describe.runIf(canOpenWindow)("M-03: AIOS in a real window", () => {
  it("opens on first-run setup, with no Node in the page and only window.aios", async () => {
    const seen = await page.evaluate(() => ({
      aios: typeof (window as unknown as { aios?: unknown }).aios,
      require: typeof (window as unknown as { require?: unknown }).require,
      process: typeof (window as unknown as { process?: unknown }).process,
    }));
    expect(seen).toEqual({ aios: "object", require: "undefined", process: "undefined" });
    const status = await page.evaluate(() => window.aios.setup.status());
    expect(status.first_run_complete).toBe(false);
  });

  it("sets up, then asks a question and gets the answer, through preload, main and the backend", async () => {
    const answer = await page.evaluate(async () => {
      const created = await window.aios.setup.createStore();
      await window.aios.setup.complete();
      const project = await window.aios.projects.create({ name: "Window test", classification: "internal" });
      const conv = await window.aios.conversations.create(project.id);
      const exchange = await window.aios.conversations.send(conv.id, "hello from a real window");
      return { key: created.recovery_key.length > 0, text: exchange.assistant.content };
    });
    expect(answer.key).toBe(true);
    expect(answer.text).toContain("hello from a real window"); // the e2e backend repeats the question
  }, 60_000);

  it("after a reload the app shows the project it saved", async () => {
    await page.reload();
    await page.waitForLoadState("domcontentloaded");
    // Setup was finished through the bridge, not by clicking, so the window is still on the
    // setup route: open the app's start page now that the reloaded window knows setup is done.
    await page.locator("#root > *").first().waitFor(); // drawn once hydrate has loaded the status
    await page.evaluate(() => {
      location.hash = "#/";
    });
    await page.getByText("Window test").first().waitFor({ timeout: 30_000 });
  }, 60_000);

  it("loads everything it needs within its strict Content Security Policy", () => {
    expect(refused).toEqual([]);
  });

  it("talks to nothing outside this computer, in use and while idle (C-01, L-02 network capture)", async () => {
    await page.waitForTimeout(15_000); // idle: background services would show up here
    await launched!.app.close();
    const log = readFileSync(netLog(), "utf8");
    expect(log.length).toBeGreaterThan(0);
    expect(outsideAddresses(log)).toEqual([]);
  }, 90_000);
});
