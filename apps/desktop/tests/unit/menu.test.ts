import { describe, expect, it } from "vitest";
import { menuTemplate, nextZoomLevel, zoomStep } from "../../src/main/menu.js";
import { generic } from "../../src/main/platform/generic.js";
import { linux } from "../../src/main/platform/linux.js";
import { windows } from "../../src/main/platform/windows.js";

const key = (k: string, mods: Partial<{ control: boolean; meta: boolean; alt: boolean }> = {}) => ({
  type: "keyDown",
  key: k,
  control: false,
  meta: false,
  alt: false,
  ...mods,
});

describe("ready for testing s8: the application menu", () => {
  it("sets no menu on the shipped systems, and only the Edit menu where copy and paste need it", () => {
    expect(menuTemplate(windows.menu)).toBeNull();
    expect(menuTemplate(linux.menu)).toBeNull();
    expect(menuTemplate(generic.menu)).toEqual([{ role: "appMenu" }, { role: "editMenu" }]);
  });

  it("keeps the zoom keys the default menu gave", () => {
    expect(zoomStep(key("=", { control: true }))).toBe("in");
    expect(zoomStep(key("+", { control: true }))).toBe("in");
    expect(zoomStep(key("-", { control: true }))).toBe("out");
    expect(zoomStep(key("0", { control: true }))).toBe("reset");
    expect(zoomStep(key("=", { meta: true }))).toBe("in");
    expect(zoomStep(key("="))).toBeNull(); // typing an equals sign
    expect(zoomStep(key("0", { control: true, alt: true }))).toBeNull();
    expect(zoomStep({ ...key("=", { control: true }), type: "keyUp" })).toBeNull();
  });

  it("zooms in half steps between the default menu's limits, and back to normal", () => {
    expect(nextZoomLevel(0, "in")).toBe(0.5);
    expect(nextZoomLevel(0, "out")).toBe(-0.5);
    expect(nextZoomLevel(3, "in")).toBe(3);
    expect(nextZoomLevel(-3, "out")).toBe(-3);
    expect(nextZoomLevel(2, "reset")).toBe(0);
  });
});
