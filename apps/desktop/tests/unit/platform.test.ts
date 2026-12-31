import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({}));

const SRC = path.join(import.meta.dirname, "../../src");
// The folder, with its separator: src/main/platformUtils.ts is not inside src/main/platform/.
const PLATFORM_DIR = path.join(SRC, "main", "platform") + path.sep;
// Reading the OS or naming Windows-, macOS- or Linux-only programs, variables and folders belongs
// in src/main/platform/ (R12). The preload passes on the id main gives it and never reads the OS.
const OS_SPECIFIC =
  /process\.platform|\.exe\b|SystemRoot|LOCALAPPDATA|taskkill|Scripts["/\\]|darwin|Contents\/|\/Library\/|XDG_|DBUS_|\.local["/]|setpriv|SIGKILL|process\.kill\(-|["/]bin["/]python|\/opt\/|\/etc\//;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? files(full) : [full];
  });
}

describe("platform layer", () => {
  it("ships for Windows; Linux waits for its security review (B14), macOS is being ported; others get the fallback", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    expect(platformFor("win32")).toMatchObject({ id: "windows", shipped: true, allowsTestBuilds: false, updates: true });
    expect(platformFor("linux")).toMatchObject({ id: "linux", shipped: false, allowsTestBuilds: false, updates: false });
    expect(platformFor("darwin")).toMatchObject({ id: "macos", shipped: false, allowsTestBuilds: true, updates: false });
    expect(platformFor("freebsd")).toMatchObject({ id: "generic", shipped: false, allowsTestBuilds: false });
  });

  it("b8: starts the installed Linux backend in its own process group with the short environment", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    const { linuxBackendEnv } = await import("../../src/main/platform/linux.js");
    const cmd = platformFor("linux").backendCommand({ packaged: true, resourcesPath: "R", repoRoot: "X" });
    expect(cmd.cmd).toBe(path.join("R", "backend", "backend"));
    expect(cmd.detached).toBe(true);
    const env = linuxBackendEnv({
      HOME: "/home/ana",
      XDG_DATA_HOME: "/home/ana/data",
      DBUS_SESSION_BUS_ADDRESS: "unix:path=/run/user/1000/bus",
      https_proxy: "http://proxy:3128",
      NO_PROXY: "localhost",
      PATH: "/usr/bin",
      DISPLAY: ":0",
      LLAMA_ARG_MODEL: "x",
      LD_PRELOAD: "evil.so",
    });
    expect(env).toEqual({
      HOME: "/home/ana",
      XDG_DATA_HOME: "/home/ana/data",
      DBUS_SESSION_BUS_ADDRESS: "unix:path=/run/user/1000/bus",
      HTTPS_PROXY: "http://proxy:3128",
      NO_PROXY: "localhost",
    });
    expect(linuxBackendEnv({ HOME: "/home/ana" })).toEqual({ HOME: "/home/ana" });
  });

  it("b8: stopping the Linux backend ends its whole process group", async () => {
    const { killGroup, linuxDataDir } = await import("../../src/main/platform/linux.js");
    const kill = vi.fn();
    expect(killGroup(4242, kill)).toBe(true);
    expect(kill).toHaveBeenCalledWith(-4242, "SIGKILL");
    expect(killGroup(4242, () => { throw new Error("ESRCH"); })).toBe(false);
    expect(linuxDataDir({ HOME: "/home/ana" })).toBe(path.join("/home/ana", ".local", "share", "aios"));
    expect(linuxDataDir({ HOME: "/home/ana", XDG_DATA_HOME: "relative" })).toBe(path.join("/home/ana", ".local", "share", "aios"));
    expect(linuxDataDir({ HOME: "/home/ana", XDG_DATA_HOME: "/data" })).toBe(path.join("/data", "aios"));
  });

  it("starts backend.exe with a minimal environment in the installed Windows app", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    const cmd = platformFor("win32").backendCommand({ packaged: true, resourcesPath: "R", repoRoot: "X" });
    expect(cmd.cmd).toBe(path.join("R", "backend", "backend.exe"));
    expect(Object.keys(cmd.env).sort()).toEqual(["LOCALAPPDATA", "SystemRoot"]);
  });

  it("keeps OS-specific code inside src/main/platform", () => {
    const offenders = files(SRC)
      .filter((f) => !f.startsWith(PLATFORM_DIR))
      .flatMap((f) =>
        readFileSync(f, "utf8")
          .split("\n")
          .map((line, i) => [line, i + 1] as const)
          .filter(([line]) => OS_SPECIFIC.test(line))
          .map(([, n]) => `${path.relative(SRC, f)}:${n}`),
      );
    expect(offenders).toEqual([]);
  });

  it("counts only files inside src/main/platform/ as the platform layer", () => {
    expect(path.join(SRC, "main", "platform", "macos.ts").startsWith(PLATFORM_DIR)).toBe(true);
    expect(path.join(SRC, "main", "platformUtils.ts").startsWith(PLATFORM_DIR)).toBe(false);
  });
});

describe("macOS platform layer (ADR 0024, not shipped)", () => {
  it("starts the bundled backend with only home and temp, in its own process group", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    const mac = platformFor("darwin");
    expect(mac).toMatchObject({ id: "macos", shipped: false, updates: false });
    const cmd = mac.backendCommand({ packaged: true, resourcesPath: "R", repoRoot: "X" });
    expect(cmd.cmd).toBe(path.join("R", "backend", "backend"));
    expect(Object.keys(cmd.env).sort()).toEqual(["HOME", "TMPDIR"]);
    expect(cmd.detached).toBe(true);
  });

  it("keeps Electron's folder out of the AIOS data folder, and logs where the backend does", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    const mac = platformFor("darwin");
    const logs = mac.logsDir(true)!;
    const data = path.dirname(logs);
    expect(mac.userDataDir()).toBe(path.join(data, "electron"));
    expect(mac.userDataDir()).not.toBe(data);
    expect(mac.logsDir(false)).toBeNull();
  });

  it("has a menu for copy and paste, and no developer tools in it", async () => {
    const { platformFor } = await import("../../src/main/platform/index.js");
    const roles = (platformFor("darwin").applicationMenu() ?? []).map((m) => m.role);
    expect(roles).toEqual(["appMenu", "editMenu", "windowMenu"]);
    expect(roles).not.toContain("viewMenu");
    expect(platformFor("win32").applicationMenu()).toBeNull(); // Windows keeps its menu as before
  });
});
