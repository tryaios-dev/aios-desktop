import type { MenuItemConstructorOptions } from "electron";

/**
 * The application menu (Ready for testing S8; finding 12 of the Windows 0.1.0 tests). Without one
 * set, Electron builds its default File, Edit, View, Window and Help menu. AIOS sets none where
 * copy and paste work without a menu, and only the app and Edit menus on a system where they come
 * from the Edit menu. Which applies is the platform's choice (`DesktopPlatform.menu`).
 */
export type MenuKind = "none" | "edit";

export function menuTemplate(kind: MenuKind): MenuItemConstructorOptions[] | null {
  return kind === "none" ? null : [{ role: "appMenu" }, { role: "editMenu" }];
}

export type ZoomStep = "in" | "out" | "reset";
/** The zoom steps of Electron's own View menu: half a level, from -3 to +3. */
export const ZOOM_STEP = 0.5;
export const ZOOM_LIMIT = 3;

/** The zoom keys the default View menu gave (Ctrl, or Cmd, with + - 0), kept without the menu. */
export function zoomStep(input: { type: string; key: string; control: boolean; meta: boolean; alt: boolean }): ZoomStep | null {
  if (input.type !== "keyDown" || input.alt || !(input.control || input.meta)) return null;
  if (input.key === "=" || input.key === "+") return "in";
  if (input.key === "-" || input.key === "_") return "out";
  if (input.key === "0") return "reset";
  return null;
}

export function nextZoomLevel(level: number, step: ZoomStep): number {
  if (step === "reset") return 0;
  const next = level + (step === "in" ? ZOOM_STEP : -ZOOM_STEP);
  return Math.max(-ZOOM_LIMIT, Math.min(ZOOM_LIMIT, next));
}
