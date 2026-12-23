import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const SRC = path.resolve(import.meta.dirname, "../src");
// Sample data of the browser simulation describes a sample Windows machine; that is fine.
// Folders, with their separator: src/lib/platformText.ts is not inside src/lib/platform/.
const ALLOWED = [path.join(SRC, "lib", "platform"), path.join(SRC, "bridge", "sim")].map((d) => d + path.sep);
const allowed = (file: string) => ALLOWED.some((dir) => file.startsWith(dir));
// Windows, macOS and Linux words, and shortcuts (R12): they belong in lib/platform/.
const OS_WORDING = new RegExp(
  [
    /Credential Manager|LOCALAPPDATA|BitLocker|Setup\.exe|["`]Windows|Windows (user|account|sign-in|settings|build)\b/,
    /Keychain|FileVault|Finder\b|System Settings|Application Support|GNOME Keyring|KWallet|Secret Service|⌘|["'`]Ctrl [A-Z,\\]/,
    /login keyring|\.local\/share|LUKS|\.deb\b|["`]Ubuntu|Ubuntu (2\d\.04|user|account|login|Settings)\b/,
    /Task Manager|Digital Signatures|Open file location|System Monitor|App Center|Activity Monitor/,
  ]
    .map((r) => r.source)
    .join("|"),
);

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) return files(full);
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [full] : [];
  });
}

/** Runs outside src/: the renderer may not import Node modules (eslint), this test must. */
describe("platform wording", () => {
  it("keeps OS wording in src/lib/platform/", () => {
    const offenders = files(SRC)
      .filter((f) => !allowed(f))
      .flatMap((f) =>
        readFileSync(f, "utf8")
          .split(/\r?\n/)
          .flatMap((line, i) => (OS_WORDING.test(line) ? [`${path.relative(SRC, f)}:${i + 1}`] : [])),
      );
    expect(offenders).toEqual([]);
  });

  it("allows only what is inside the folders, not files whose names start the same", () => {
    expect(allowed(path.join(SRC, "lib", "platform", "macos.ts"))).toBe(true);
    expect(allowed(path.join(SRC, "lib", "platformText.ts"))).toBe(false);
    expect(allowed(path.join(SRC, "bridge", "simulated.ts"))).toBe(false);
  });
});
