import { afterEach, describe, expect, it, vi } from "vitest";
import { PLATFORM_TEXT, platform, platformText } from ".";

/** The wording chosen when the module loads again, as in a new window. */
async function wordingOnLoad() {
  vi.resetModules();
  return (await import(".")).platform;
}

afterEach(() => {
  delete (window as { aios?: unknown }).aios;
  window.history.replaceState(null, "", "/");
  vi.resetModules();
});

describe("platform wording", () => {
  it("has wording for Windows, macOS and Linux; Windows until the OS is chosen (B9)", () => {
    expect(Object.keys(PLATFORM_TEXT)).toEqual(["windows", "macos", "linux"]);
    expect(platform.id).toBe("windows"); // tests run without Electron
    expect(platformText("linux").keyStore).toBe("your login keyring");
    expect(platformText("windows").keyStore).toBe("Windows Credential Manager");
    expect(platformText(undefined).id).toBe("windows"); // browser preview
    expect(platformText("generic").id).toBe("windows");
  });

  it("the steps to find a program name each OS's own tools, with the file in the first step", () => {
    const windows = PLATFORM_TEXT.windows!.network.findProgram("evil.exe").join(" ");
    const linux = PLATFORM_TEXT.linux!.network.findProgram("evil").join(" ");
    const mac = PLATFORM_TEXT.macos!.network.findProgram("evil").join(" ");
    expect(windows).toMatch(/Task Manager.*evil\.exe/);
    expect(linux).toMatch(/System Monitor.*evil/);
    expect(mac).toMatch(/Activity Monitor.*evil/);
    for (const other of [linux, mac])
      expect(other).not.toMatch(/Task Manager|Digital Signatures|Open file location|File Explorer|Windows/);
  });

  it("only Windows updates itself (P6; macOS until its builds are signed, ADR 0023 D2)", () => {
    expect(PLATFORM_TEXT.windows!.manualUpdate).toBeNull();
    expect(PLATFORM_TEXT.linux!.manualUpdate).toMatch(/\.deb/);
    expect(PLATFORM_TEXT.macos!.manualUpdate).toMatch(/AIOS\.dmg/);
  });

  it("every folder sits under the data root, with the OS's own separator", () => {
    for (const text of Object.values(PLATFORM_TEXT)) {
      for (const folder of Object.values(text.folders)) expect(folder.startsWith(text.folders.root)).toBe(true);
      expect(text.folders.root.endsWith(text.sep)).toBe(true);
    }
  });

  it("every OS names the same things", () => {
    const keys = (o: object) => Object.keys(o).sort();
    for (const text of Object.values(PLATFORM_TEXT)) {
      expect(keys(text)).toEqual(keys(PLATFORM_TEXT.windows!));
      expect(keys(text.folders)).toEqual(keys(PLATFORM_TEXT.windows!.folders));
    }
  });

  it("macOS: Keychain, FileVault, the Command key and Metal", () => {
    const mac = PLATFORM_TEXT.macos!;
    expect([mac.keyStore, mac.diskEncryption, mac.keys.search, mac.gpuBuild]).toEqual([
      "the login Keychain",
      "FileVault",
      "⌘K",
      "metal",
    ]);
  });

  it("is the OS Electron main named, before any screen module loads", async () => {
    // The preload passes it as window.aios.platform (main's --aios-platform launch argument).
    (window as { aios?: unknown }).aios = { platform: "macos" };
    expect((await wordingOnLoad()).network.fileExplorer).toBe("Finder");
  });

  it("the browser preview shows another OS with ?platform=, else Windows", async () => {
    expect((await wordingOnLoad()).id).toBe("windows");
    window.history.replaceState(null, "", "/?platform=linux");
    expect((await wordingOnLoad()).id).toBe("linux");
    window.history.replaceState(null, "", "/?platform=beos");
    expect((await wordingOnLoad()).id).toBe("windows");
  });

  it("the verifier command is one a person can run", () => {
    // macOS puts nothing on PATH, so the command names the script inside the installed app.
    expect(PLATFORM_TEXT.macos!.verifyCommand).toMatch(/^\/Applications\/AIOS\.app\/.*\/aios-verify\.sh$/);
  });

  it("names the shortcuts, the verifier command and the GPU build", () => {
    expect(platform.keys.search).toBe("Ctrl K");
    expect(platform.verifyCommand).toBe("aios-verify");
    expect(platform.gpuBuild).toBe("vulkan");
  });
});
