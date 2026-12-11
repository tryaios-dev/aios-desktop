import { describe, expect, it } from "vitest";
import { PLATFORM_TEXT, platform, platformText } from "./platform";

describe("platform wording", () => {
  it("has wording for Windows and Linux, chosen by the platform id from the bridge (B9)", () => {
    expect(Object.keys(PLATFORM_TEXT).sort()).toEqual(["linux", "windows"]);
    expect(platformText("linux").keyStore).toBe("your login keyring");
    expect(platformText("windows").keyStore).toBe("Windows Credential Manager");
    expect(platformText(undefined).id).toBe("windows"); // browser preview
    expect(platformText("generic").id).toBe("windows");
    expect(platform.id).toBe("windows"); // tests run without Electron
  });

  it("every folder sits under the data root", () => {
    for (const text of Object.values(PLATFORM_TEXT))
      for (const folder of Object.values(text.folders)) expect(folder.startsWith(text.folders.root)).toBe(true);
  });

  it("the steps to find a program name each OS's own tools, with the file in the first step", () => {
    const windows = PLATFORM_TEXT.windows!.network.findProgram("evil.exe").join(" ");
    const linux = PLATFORM_TEXT.linux!.network.findProgram("evil").join(" ");
    expect(windows).toMatch(/Task Manager.*evil\.exe/);
    expect(linux).toMatch(/System Monitor.*evil/);
    expect(linux).not.toMatch(/Task Manager|Digital Signatures|Open file location|File Explorer|Windows/);
  });

  it("only Linux updates by hand (P6)", () => {
    expect(PLATFORM_TEXT.windows!.manualUpdate).toBeNull();
    expect(PLATFORM_TEXT.linux!.manualUpdate).toMatch(/\.deb/);
  });
});
