import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({
  app: { isPackaged: false, getVersion: () => "0.1.0" },
  ipcMain: { handle: vi.fn() },
  BrowserWindow: { getFocusedWindow: () => null, getAllWindows: () => [] },
  dialog: { showOpenDialog: vi.fn() },
}));
vi.mock("electron-updater", () => ({ default: { autoUpdater: { on: vi.fn(), checkForUpdates: vi.fn() } } }));

const preload = readFileSync(path.join(import.meta.dirname, "../../src/preload/index.cts"), "utf8");

describe("ipc registry", () => {
  it("registers exactly the methods preload exposes", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const exposed = [...preload.matchAll(/invoke\("([a-zA-Z.]+)"/g)].map((m) => m[1]).sort();
    expect(Object.keys(handlers).sort()).toEqual(exposed);
  });

  it("rejects a settings patch with unknown fields before it reaches the backend", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn();
    const backend = { apiPort: 1, client: { request } } as never;
    await expect(handlers["settings.update"]!(backend, { theme: "dark" })).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
  });
});

describe("workspaces", () => {
  const WORKSPACE = {
    id: "w1",
    name: "Clients",
    created_at: "2026-11-30T10:00:00Z",
    updated_at: "2026-11-30T10:00:00Z",
  };
  const PROJECT = {
    id: "p1",
    workspace_id: "w1",
    name: "Acme",
    classification: "restricted",
    classification_source: "project",
    derived_from_project_id: null,
    company_ai_enabled: false,
    archived: false,
    created_at: "2026-11-30T10:00:00Z",
    updated_at: "2026-11-30T10:00:00Z",
  };
  const backendWith = (answer: unknown) => {
    const request = vi.fn(async () => answer);
    return { request, backend: { apiPort: 1, client: { request } } as never };
  };

  it("creates a workspace with both names, and refuses a missing one before the backend", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const { request, backend } = backendWith({ workspace: WORKSPACE, project: PROJECT });
    const input = { name: "Clients", first_project_name: "Acme" };
    await expect(handlers["workspaces.create"]!(backend, input)).resolves.toEqual({
      workspace: WORKSPACE,
      project: PROJECT,
    });
    expect(request).toHaveBeenCalledWith("POST", "/workspaces", input);
    request.mockClear();
    for (const bad of [{ name: "  ", first_project_name: "Acme" }, { name: "Clients" }, { ...input, extra: 1 }]) {
      await expect(handlers["workspaces.create"]!(backend, bad)).rejects.toThrow();
    }
    expect(request).not.toHaveBeenCalled();
  });

  it("asks for one workspace's projects, and never with an id that could change the path", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const { request, backend } = backendWith([PROJECT]);
    await handlers["projects.list"]!(backend, "w1");
    expect(request).toHaveBeenCalledWith("GET", "/projects?workspace_id=w1");
    await handlers["projects.list"]!(backend);
    expect(request).toHaveBeenLastCalledWith("GET", "/projects");
    request.mockClear();
    await expect(handlers["projects.list"]!(backend, "w1&archived=true")).rejects.toThrow();
    await expect(handlers["workspaces.rename"]!(backend, "../x", { name: "N" })).rejects.toThrow();
    await expect(handlers["search.query"]!(backend, "lease", "w1/../")).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
  });

  it("searches and imports inside the workspace it is given", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const { request, backend } = backendWith([]);
    await handlers["search.query"]!(backend, "lease terms", "w1");
    expect(request).toHaveBeenCalledWith("GET", "/search?q=lease%20terms&workspace_id=w1");
    request.mockResolvedValueOnce({
      project_id: "p2",
      project_name: "P",
      conversations: 0,
      messages: 0,
      summaries: 0,
      warnings: [],
      remapped: false,
    });
    await handlers["projects.importPackage"]!(backend, "C:\\pkg.aiosproj", "w1");
    expect(request).toHaveBeenLastCalledWith("POST", "/projects/import", {
      path: "C:\\pkg.aiosproj",
      workspace_id: "w1",
    });
  });
});

describe("network security", () => {
  it("passes only a finding id shaped like the backend's, so it cannot change the path", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn().mockResolvedValue(undefined);
    const backend = { apiPort: 1, client: { request } } as never;
    await expect(handlers["networkSecurity.explain"]!(backend, "../../skills/x")).rejects.toThrow();
    await expect(handlers["networkSecurity.check"]!(backend, "nope")).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
    await handlers["networkSecurity.deleteFindings"]!(backend);
    expect(request).toHaveBeenCalledWith("DELETE", "/network-security/findings");
  });
});

describe("backend client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("throws the backend's error code", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ error: "store_exists" }), { status: 409 }));
    const { BackendClient } = await import("../../src/main/backend/client.js");
    await expect(new BackendClient(1, "t").request("POST", "/setup/store")).rejects.toThrow(/^store_exists$/);
  });

  it("falls back to the status when the body has no code", async () => {
    vi.stubGlobal("fetch", async () => new Response("oops", { status: 500 }));
    const { BackendClient } = await import("../../src/main/backend/client.js");
    await expect(new BackendClient(1, "t").request("GET", "/settings")).rejects.toThrow(/^backend_500$/);
  });
});

describe("Save to my knowledge", () => {
  const DRAFT = {
    kind: "conversation",
    conversation_id: "c1",
    message_id: null,
    title: "Notice periods",
    summary: { asked: "A", concluded: "B", decided: "", still_open: "" },
    summary_state: "written",
    flagged: [],
    answers: [],
    sources: [],
    messages: 200,
    project_name: "Contracts",
    saved: null,
  };

  it("waits for the summary as long as the AI works (found in T25: 200 messages, ~6 minutes)", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn();
    const requestLong = vi.fn(async () => DRAFT);
    const backend = { apiPort: 1, client: { request, requestLong } } as never;
    await expect(handlers["knowledge.savedDraft"]!(backend, "c1")).resolves.toMatchObject({ messages: 200 });
    expect(requestLong).toHaveBeenCalledWith("POST", "/knowledge/saved/draft", { conversation_id: "c1", message_id: null });
    expect(request).not.toHaveBeenCalled();
  });

  it("refuses an id that could change the path before the backend", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const requestLong = vi.fn();
    const backend = { apiPort: 1, client: { request: vi.fn(), requestLong } } as never;
    await expect(handlers["knowledge.savedDraft"]!(backend, "../settings")).rejects.toThrow();
    expect(requestLong).not.toHaveBeenCalled();
  });
});

describe("Files in a conversation", () => {
  const FILE = {
    id: "f1",
    conversation_id: "c1",
    name: "Supply contract.pdf",
    kind: "PDF",
    size_bytes: 1000,
    pages: 42,
    status: "reading",
    problem: null,
    has_secret: false,
    kept: false,
    added_at: "2026-12-15T10:00:00Z",
  };

  it("t3: the picker runs in main and the window gives no path", async () => {
    const electron = await import("electron");
    vi.mocked(electron.dialog.showOpenDialog).mockResolvedValueOnce({
      canceled: false,
      filePaths: ["C:/docs/Supply contract.pdf"],
    } as never);
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn(async () => ({ files: [FILE], refused: [] }));
    const backend = { apiPort: 1, client: { request } } as never;
    await expect(handlers["attachments.pick"]!(backend, "c1")).resolves.toMatchObject({ files: [{ id: "f1" }] });
    expect(request).toHaveBeenCalledWith("POST", "/conversations/c1/files", { paths: ["C:/docs/Supply contract.pdf"] });
  });

  it("t3: a drop or a paste gives the preload's paths; nothing else reaches the backend", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn();
    const backend = { apiPort: 1, client: { request } } as never;
    await expect(handlers["attachments.addPaths"]!(backend, "c1", "C:/not/a/list")).rejects.toThrow();
    await expect(handlers["attachments.addPaths"]!(backend, "../c1", ["C:/a.txt"])).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
    // the preload works the paths out with webUtils; the window has no way to pass a path string
    expect(preload).toMatch(/attachments: \{[\s\S]*webUtils\.getPathForFile\(file as File\)/);
    expect(preload).not.toMatch(/invoke\("attachments\.addPaths", conversationId, files\)/);
  });

  it("f10: keep adds the file with the library's own add into Added one by one (B13)", async () => {
    const { handlers } = await import("../../src/main/ipc/index.js");
    const request = vi.fn(async (method: string, url: string) => {
      if (url.endsWith("/path")) return { path: "C:/docs/Supply contract.pdf" };
      if (url === "/knowledge")
        return [{ id: "d1", name: "Supply contract.pdf", kind: "PDF", status: "waiting", size_bytes: 1, added_at: "x" }];
      return { ...FILE, status: "ready", kept: true };
    });
    const backend = { apiPort: 1, client: { request } } as never;
    await handlers["attachments.keep"]!(backend, "c1", "f1").catch(() => undefined);
    expect(request).toHaveBeenCalledWith("GET", "/conversations/c1/files/f1/path");
    expect(request).toHaveBeenCalledWith("POST", "/knowledge", {
      paths: ["C:/docs/Supply contract.pdf"],
      collection: "Added one by one",
    });
  });
});
