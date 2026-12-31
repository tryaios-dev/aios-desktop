/**
 * Every operating-system word the screens show, in one place. One file per OS (same ids as
 * `apps/desktop/src/main/platform` and `aios_common.platforms`); the screens stay unchanged. A UI
 * test fails if OS wording appears anywhere else.
 *
 * The entry is chosen when this module loads, from the platform id the bridge passes.
 */
import { platformId } from "@/bridge";
import { LINUX } from "./linux";
import { MACOS } from "./macos";
import type { PlatformText } from "./types";
import { WINDOWS } from "./windows";

export type { NetworkText, PlatformText } from "./types";

/** The wording of each OS that has its own, by id. Add an entry when another OS is ported. */
export const PLATFORM_TEXT: Record<string, PlatformText> = { windows: WINDOWS, macos: MACOS, linux: LINUX };

/** The wording for `id`; Windows when the id is unknown or absent (the browser preview). */
export function platformText(id: string | undefined): PlatformText {
  return (id !== undefined && PLATFORM_TEXT[id]) || WINDOWS;
}

/** The browser preview shows another OS's wording with `?platform=macos` or `?platform=linux`. */
const previewId = (): string | undefined =>
  typeof window === "undefined" ? undefined : (new URLSearchParams(window.location.search).get("platform") ?? undefined);

/** The wording for this installation, from the platform id the bridge passes (B9). */
export const platform: PlatformText = platformText(platformId() ?? previewId());
