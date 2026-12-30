/**
 * The whole app used as a person uses it: the real window, preload, main and backend, driven by
 * clicks and typing. The e2e backend (``serve-e2e --echo``) stands in for what would leave this
 * computer: the linked cloud model repeats what it received, a key is kept in memory and checked
 * by its form only, every outside address is refused, and the names finder knows Marco Rossi.
 * Only setup is done through window.aios: its AI model step downloads from the internet.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import type { Page } from "playwright-core";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { canOpenWindow, close, launch, LAUNCH_TIMEOUT_MS, outsideAddresses, type Launched } from "./launch";

const KEY = "sk-ant-e2e-not-a-real-key-0000"; // made up; the e2e backend checks its form only
let launched: Launched | undefined;
let page: Page;

beforeAll(async () => {
  if (!canOpenWindow) return;
  launched = await launch((data) => [`--log-net-log=${path.join(data, "net-log.json")}`]);
  page = launched.page;
  await page.evaluate(async () => {
    await window.aios.setup.createStore();
    await window.aios.setup.complete();
    await window.aios.projects.create({ name: "Lease", classification: "internal" });
  });
  await page.reload();
  await page.locator("#root > *").first().waitFor();
  await page.evaluate(() => {
    location.hash = "#/";
  });
}, LAUNCH_TIMEOUT_MS);

afterAll(() => close(launched));

describe.runIf(canOpenWindow)("Whole app: a name sent to a linked cloud model", () => {
  it("links Claude on Add resources to my AI with the key the person copied", async () => {
    await page.getByRole("link", { name: "Add resources to my AI" }).click();
    // Main reads the key from the clipboard and then empties it: keep what was there, in main.
    await launched!.app.evaluate(({ clipboard }, key) => {
      (globalThis as { savedClipboard?: string }).savedClipboard = clipboard.readText();
      clipboard.writeText(key);
    }, KEY);
    try {
      await page.getByRole("button", { name: "Link Claude" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByRole("button", { name: /Next: your API key/ }).click();
      await dialog.getByRole("button", { name: "Link with the key I copied" }).click();
      await page.getByRole("button", { name: "Change limit" }).first().waitFor({ timeout: 30_000 });
    } finally {
      await launched!.app.evaluate(({ clipboard }) => {
        const saved = (globalThis as { savedClipboard?: string }).savedClipboard;
        if (saved) clipboard.writeText(saved);
      });
    }
  }, 60_000);

  it("moves a new conversation to Claude, asking first", async () => {
    await page.getByRole("link", { name: "Lease" }).first().click();
    await page.getByRole("button", { name: "New conversation" }).first().click();
    await page.getByRole("button", { name: /^Where this conversation runs: This computer/ }).click();
    await page.getByRole("menuitem", { name: /Move to Claude/ }).click();
    await page.getByRole("button", { name: "Send and move" }).click();
    await page.getByRole("button", { name: /^Where this conversation runs: Claude/ }).waitFor({ timeout: 30_000 });
  }, 60_000);

  it("hides the name before it leaves, and shows what Claude received", async () => {
    await page.getByRole("textbox", { name: "Message" }).fill("Marco Rossi signed the lease. Can you check the deposit?");
    await page.getByRole("button", { name: "Send message" }).click();
    await page.getByRole("button", { name: "Allow once" }).click({ timeout: 30_000 });

    await page.getByRole("button", { name: /hidden from Claude/ }).first().click({ timeout: 60_000 });
    const record = page.getByRole("dialog", { name: "What Claude received" });
    const received = record.locator("section").filter({ hasText: "The message as Claude received it" });
    expect(await received.textContent()).toContain("[PERSON_1] signed the lease. Can you check the deposit?");
    expect(await received.textContent()).not.toMatch(/rossi/i);
  }, 120_000);

  it("talked to nothing outside this computer (C-01)", async () => {
    await launched!.app.close();
    expect(outsideAddresses(readFileSync(path.join(launched!.data, "net-log.json"), "utf8"))).toEqual([]);
  }, 60_000);
});
