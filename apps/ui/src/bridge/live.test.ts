import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AiosBridge, DownloadState, Exchange, Health, InstalledModel, Settings, SetupStatus } from "@aios/bridge-contract";
import { RECOVERY_KEY_LENGTH, api } from "@/lib/api";
import { ANSWER_POLL_MS, applySystemStatus, hydrate, refreshDownloads, refreshEvents, refreshHealth, refreshKnowledge, resetCaughtUpForTests, resetEngineMemory, stopWatchingDownloads, watchAnswer } from "./live";
import { useExtras } from "@/lib/extras";
import { selectRecommendedEntry, useStore } from "@/lib/store";

const STATUS: SetupStatus = {
  first_run_complete: false,
  store_created: false,
  stream_id: null,
  signing_key_id: null,
  package_id: null,
  default_project_id: null,
  completed_at: null,
  last_restore_at: null,
  recovery_package_present: false,
};

const SETTINGS: Settings = {
  update_check: true,
  catalogue_check: true,
  safe_mode_cpu: false,
  default_model_id: null,
  voice_languages: null,
  last_update_check: null,
  last_catalogue_check: null,
  update_available: null,
  app_version: "0.1.0",
  catalogue_version: null,
  schema_version: 3,
};

const PROVIDERS = { local_ready: false, company_enabled: false };
const EVIDENCE = { writer: "unavailable" as const, pending: 0 };
const HARDWARE = {
  cpu: "Test CPU",
  cores: 8,
  ram_gb: 16,
  gpu: null,
  free_disk_gb: 200,
  os: "Windows 11",
  recommended_tier: "medium" as const,
  checked_at: "2026-11-05T10:00:00Z",
};

const HEALTH: Health = {
  backend: "ok",
  database: "ok",
  engine: "not_started",
  engine_build: null,
  engine_model: null,
  engine_cpu_fallback: false,
  engine_idle_unloaded: false,
  evidence_writer: "not_started",
  version: "0.1.0",
};

const MODEL: InstalledModel = {
  id: "inst-1",
  catalogue_entry_id: "qwen3-4b-q4km",
  name: "Qwen3 4B",
  file_path: "C:\\Users\\a\\AppData\\Local\\AIOS\\models\\Qwen3-4B-Q4_K_M.gguf",
  artifact_digest: "7485fe6f",
  size_bytes: 2497280256,
  context_length: 32768,
  licence: "Apache-2.0",
  tier: "small",
  installed_at: "2026-11-06T10:00:00Z",
  source: "offline",
};

/** Methods this unit test does not call. */
const unused = <T>() => ({}) as T;

/** A fake window.aios, as preload would expose it. Errors look like Electron's wrapped ones. */
function fakeBridge() {
  const remote = (code: string) => new Error(`Error invoking remote method 'aios:invoke': Error: ${code}`);
  const state = { status: { ...STATUS }, settings: { ...SETTINGS }, health: { ...HEALTH } };
  const bridge: AiosBridge = {
    system: { ...unused(), health: vi.fn(async () => state.health) },
    setup: {
      status: vi.fn(async () => state.status),
      createStore: vi.fn(async () => {
        if (state.status.store_created) throw remote("store_exists");
        state.status = { ...state.status, store_created: true, stream_id: "stream-1", signing_key_id: "key-1" };
        return {
          recovery_key: "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH",
          package_id: "p",
          stream_id: "stream-1",
          signing_key_id: "key-1",
        };
      }),
      createProject: vi.fn(async () => ({ default_project_id: "proj-1" })),
      complete: vi.fn(async () => {
        state.status = { ...state.status, first_run_complete: true, default_project_id: "proj-1" };
        return { default_project_id: "proj-1" };
      }),
      chooseBackupFolder: vi.fn(async () => null),
      chooseBackupLocation: vi.fn(async () => null),
      setBackupLocation: vi.fn(async () => state.status),
      newRecoveryKey: vi.fn(async () => ({ recovery_key: "AAAA-BBBB", package_id: "pkg-2", issued_at: "2026-11-15T07:00:00Z" })),
      saveRecoveryKey: vi.fn(async () => true),
      backup: vi.fn(async () => {
        throw remote("no_backup_location");
      }),
      restore: vi.fn(async () => {
        throw remote("r_unwrap");
      }),
    },
    settings: {
      ...unused(),
      get: vi.fn(async () => state.settings),
      update: vi.fn(async (patch) => (state.settings = { ...state.settings, ...patch })),
      network: vi.fn(async () => [
        {
          id: "model-mirror",
          host: "models.example.eu",
          port: 443,
          purpose: "Model mirror",
          kind: "fixed" as const,
          enabled: true,
        },
      ]),
      checkForUpdates: vi.fn(
        async () => (state.settings = { ...state.settings, last_update_check: "2026-11-05T10:00:00Z" }),
      ),
    },
    // An empty workspace: the full stack is covered by e2e/fullStack.e2e.ts.
    workspaces: { ...unused(), list: vi.fn(async () => []) },
    projects: { ...unused(), list: vi.fn(async () => []) },
    conversations: {
      ...unused(),
      list: vi.fn(async () => []),
      providers: vi.fn(async () => PROVIDERS),
      generation: vi.fn(async () => ({ generating: false, message_id: null, phase: null, provider: null, text: null })),
      summary: vi.fn(async () => null),
      stop: vi.fn(async () => {
        throw remote("not_generating");
      }),
      send: vi.fn(async () => ({}) as Exchange),
      messages: vi.fn(async () => []),
    },
    search: unused(),
    attachments: unused(),
    documents: unused(),
    knowledge: { ...unused(), list: vi.fn(async () => []), pathOf: vi.fn(() => "") },
    resources: { ...unused(), list: vi.fn(async () => []) },
    skills: { ...unused(), list: vi.fn(async () => ({ catalogue: [], installed: [] })) },
    networkSecurity: unused(),
    evidence: {
      ...unused(),
      list: vi.fn(async () => []),
      status: vi.fn(async () => EVIDENCE),
      checkpoints: vi.fn(async () => []),
    },
    models: {
      ...unused(),
      installed: vi.fn(async () => []),
      hardware: vi.fn(async () => HARDWARE),
    },
    voice: unused(),
    media: unused(),
  } as AiosBridge;
  return { bridge, state };
}

let fake: ReturnType<typeof fakeBridge>;

beforeEach(() => {
  useStore.getState().resetFirstRun();
  resetEngineMemory();
  resetCaughtUpForTests();
  fake = fakeBridge();
  window.aios = fake.bridge;
});
afterEach(() => {
  delete window.aios;
});

describe("desktop app: setup and settings come from the backend", () => {
  it("loads first-run state, settings and the allowlist before the first render", async () => {
    fake.state.status = { ...STATUS, first_run_complete: true, stream_id: "stream-9", signing_key_id: "key-9" };
    fake.state.settings = { ...SETTINGS, safe_mode_cpu: true, default_model_id: "qwen3-4b-q4km" };
    await hydrate();
    const s = useStore.getState();
    expect(s.ui.firstRunComplete).toBe(true);
    expect(s.stream.stream_id).toBe("stream-9");
    expect(s.settings.safe_mode_cpu).toBe(true);
    expect(s.settings.default_model_id).toBe("qwen3-4b-q4km");
    expect(s.live?.allowlist.map((e) => e.host)).toEqual(["models.example.eu"]);
  });

  it("saves a changed setting in the backend and shows what it stored", async () => {
    await api.settings.update({ update_check: false });
    expect(fake.bridge.settings.update).toHaveBeenCalledWith({ update_check: false });
    expect(useStore.getState().settings.update_check).toBe(false);
  });

  it("issues the recovery key once; once the store exists, a key is a new one that replaces it (D13)", async () => {
    const first = await api.firstRun.issueRecoveryKey();
    expect(first).toEqual({ ok: true, key: "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH" });
    expect(useStore.getState().recoveryKey).toBe(first.ok && first.key);
    expect(fake.bridge.setup.newRecoveryKey).not.toHaveBeenCalled();
    // The store is never created twice: the keys are wrapped again under a new key.
    const second = await api.firstRun.issueRecoveryKey();
    expect(second).toEqual({ ok: true, key: "AAAA-BBBB" });
    expect(fake.bridge.setup.newRecoveryKey).toHaveBeenCalledOnce();
    expect(useStore.getState().recoveryKey).toBe("AAAA-BBBB");
  });

  it("finishes first run in the backend before opening the app", async () => {
    await api.firstRun.issueRecoveryKey();
    expect(await api.firstRun.complete()).toBe(true);
    expect(fake.bridge.setup.complete).toHaveBeenCalledOnce();
    expect(useStore.getState().ui.firstRunComplete).toBe(true);
  });

  it("Save as a file hands the key to the system Save dialog and says it was saved (issue 10)", async () => {
    expect(await api.recoveryKey.saveAsFile("AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH")).toBe(true);
    expect(fake.bridge.setup.saveRecoveryKey).toHaveBeenCalledWith("AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH");
    expect(useStore.getState().toasts.map((t) => t.title)).toContain("Recovery key saved");
    vi.mocked(fake.bridge.setup.saveRecoveryKey).mockResolvedValueOnce(false); // cancelled: nothing said
    useStore.setState({ toasts: [] });
    expect(await api.recoveryKey.saveAsFile("AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH")).toBe(false);
    expect(useStore.getState().toasts).toEqual([]);
  });

  it("explains a failed restore in plain words", async () => {
    const r = await api.restore({ backup_path: "D:\\backup", recovery_key: "x" });
    expect(r).toEqual({ ok: false, error: expect.stringContaining("doesn't match this backup") });
    expect(RECOVERY_KEY_LENGTH).toBe(32); // 8 groups of 4 (test findings, issue 9)
  });
});

describe("desktop app: engine state comes from the backend's /health (D-06)", () => {
  const ready = async (health: Partial<Health>) => {
    fake.state.status = { ...STATUS, first_run_complete: true };
    fake.state.health = { ...HEALTH, ...health };
    await hydrate();
  };

  it("shows the real engine state, build and loaded model", async () => {
    vi.mocked(fake.bridge.models.installed).mockResolvedValue([MODEL]);
    await ready({ engine: "ok", engine_build: "vulkan", engine_model: "Qwen3-4B-Q4_K_M.gguf" });
    const h = useStore.getState().health;
    expect(h.engine).toBe("ready");
    expect(h.engine_build).toBe("vulkan");
    expect(h.loaded_model_id).toBe("inst-1");
  });

  it("maps starting, idle unload and failure", async () => {
    vi.mocked(fake.bridge.models.installed).mockResolvedValue([MODEL]);
    await ready({ engine: "starting", engine_build: "cpu" });
    expect(useStore.getState().health.engine).toBe("loading");
    fake.state.health = { ...HEALTH, engine_idle_unloaded: true };
    await refreshHealth();
    expect(useStore.getState().health.engine).toBe("idle_unloaded");
    fake.state.health = { ...HEALTH, engine: "failed" };
    await refreshHealth();
    expect(useStore.getState().health.engine).toBe("failed");
  });

  it("raises the shared fallback notice when the backend fell back to CPU", async () => {
    await ready({ engine: "ok", engine_build: "cpu", engine_cpu_fallback: true });
    expect(useStore.getState().fallbackNotice).toEqual({ at: expect.any(String), dismissed: false });
    expect(useStore.getState().health.engine_build).toBe("cpu");
  });

  it("keeps a dismissed notice hidden on later polls", async () => {
    await ready({ engine: "ok", engine_build: "cpu", engine_cpu_fallback: true });
    api.system.dismissFallbackNotice();
    await refreshHealth();
    await refreshHealth();
    expect(useStore.getState().fallbackNotice?.dismissed).toBe(true);
  });

  it("checks /health right after an answer, so the notice comes with that answer", async () => {
    await ready({});
    fake.state.health = { ...HEALTH, engine: "ok", engine_build: "cpu", engine_cpu_fallback: true };
    await api.conversations.send("conv-1", "hello");
    expect(useStore.getState().fallbackNotice?.dismissed).toBe(false);
  });

  it("with Safe mode on and no engine running, shows the CPU build", async () => {
    fake.state.settings = { ...SETTINGS, safe_mode_cpu: true };
    await ready({ engine_build: null });
    expect(useStore.getState().health.engine_build).toBe("cpu");
  });

  it("without a usable graphics card and no engine running, shows the CPU build", async () => {
    await ready({ engine_build: null }); // the fake hardware has no GPU
    expect(useStore.getState().health.engine_build).toBe("cpu");
  });

  it("a virtual display adapter without its own memory does not count as a GPU", async () => {
    vi.mocked(fake.bridge.models.hardware).mockResolvedValue({
      ...HARDWARE,
      gpu: { name: "Red Hat QXL controller", vram_gb: 0, driver_ok: true },
    });
    await ready({ engine_build: null });
    expect(useStore.getState().health.engine_build).toBe("cpu");
  });

  it("with a working graphics card and no engine running, shows the GPU build", async () => {
    vi.mocked(fake.bridge.models.hardware).mockResolvedValue({
      ...HARDWARE,
      gpu: { name: "RTX", vram_gb: 16, driver_ok: true },
    });
    await ready({ engine_build: null });
    expect(useStore.getState().health.engine_build).toBe("vulkan");
  });

  it("after the engine has run, keeps showing the build it used", async () => {
    await ready({ engine: "ok", engine_build: "vulkan" });
    fake.state.health = { ...HEALTH, engine_idle_unloaded: true };
    await refreshHealth();
    expect(useStore.getState().health.engine_build).toBe("vulkan");
  });

  it("an answer still counts as sent when reading /health fails", async () => {
    await ready({});
    vi.mocked(fake.bridge.system.health).mockRejectedValueOnce(new Error("backend_503"));
    expect(await api.conversations.send("conv-1", "hello")).toEqual({ ok: true });
  });

  it("turning Safe mode off on a machine without a usable GPU still shows the CPU build", async () => {
    fake.state.settings = { ...SETTINGS, safe_mode_cpu: true };
    await ready({ engine_build: null });
    await api.settings.update({ safe_mode_cpu: false });
    expect(useStore.getState().settings.safe_mode_cpu).toBe(false);
    expect(useStore.getState().health.engine_build).toBe("cpu");
  });
});

describe("desktop app: Settings read the backend, not the simulation", () => {
  const SYSTEM_STATUS = {
    backend: "ok",
    database: "ok",
    version: "0.1.0",
    engine: { state: "no_model", build: null, loaded_model_id: null },
    writer: { state: "unavailable" as const, pending: 7 },
    company: { enabled: true, reachable: false, base_url: "https://ai.example.org", model_name: "company-model" },
    generating_conversation_id: null,
  };
  const INFO = {
    app_version: "0.1.0",
    profile: "desktop" as const,
    schema_version: 6,
    data_paths: {
      root: "C:\data",
      chats_db: "C:\data\chats.db",
      recovery_package: "C:\data\recovery.pkg",
      models: "C:\models",
      logs: "C:\logs",
      backups: "C:\data\backups",
    },
    licences: [{ name: "Catalogue Model", role: "Model weights (Small)", licence: "MIT" }],
  };
  const STREAM = {
    stream_id: "stream-live",
    device_id: null,
    epoch: 3,
    signer_key_id: "signer-live",
    prior_tip_hash: "tip",
    created_at: "2026-11-01T10:00:00Z",
  };

  beforeEach(() => {
    const b = fake.bridge;
    b.system.status = vi.fn(async () => SYSTEM_STATUS);
    b.system.info = vi.fn(async () => INFO);
    b.system.supportBundle = vi.fn(async () => ({
      file_name: "aios-support-bundle-1.zip",
      path: "C:\Users\a\Documents\aios-support-bundle-1.zip",
      size_bytes: 10,
      file_count: 1,
      created_at: "2026-11-11T10:00:00Z",
    }));
    b.evidence.stream = vi.fn(async () => STREAM);
    b.models.catalogue = vi.fn(async () => ({ version: "2026-11-10", signed: false, entries: [] }));
    b.settings.checkCatalogue = vi.fn(async () => {
      throw new Error("Error invoking remote method 'aios:invoke': Error: mirror_unavailable");
    });
    fake.state.status = { ...STATUS, first_run_complete: true };
  });

  it("loads the evidence stream, Company AI, licences and log folder", async () => {
    await hydrate();
    const s = useStore.getState();
    expect(s.stream).toMatchObject({ stream_id: "stream-live", epoch: 3, prior_tip_hash: "tip" });
    expect(s.health.company).toEqual({
      enabled: true,
      reachable: false,
      base_url: "https://ai.example.org",
      model_name: "company-model",
    });
    expect(s.health.evidence_pending).toBe(7);
    expect(s.live?.licences.map((l) => l.name)).toEqual(["Catalogue Model"]);
  });

  it("loads the writer's signed checkpoints for the Activity record (K-08)", async () => {
    const checkpoint = {
      id: "cp-1",
      stream_id: "stream-live",
      epoch: 3,
      seq_from: 1,
      seq_to: 8,
      root_hash: "a".repeat(64),
      signer_key_id: "key-1",
      signature: "sig",
      created_at: "2026-11-11T10:00:00Z",
    };
    fake.bridge.evidence.checkpoints = vi.fn(async () => [checkpoint]);
    await hydrate();
    expect(useStore.getState().checkpoints).toEqual([checkpoint]);
  });

  it("a refresh overtaken by a background one returns only once the record is shown", async () => {
    const event = (id: number) => ({ id, seq: id, ts: "2026-11-26T09:00:00Z", event_type: "knowledge_added", actor: "user", project_id: null, conversation_id: null, payload: {}, pending: false });
    let release = () => {};
    const later = new Promise<void>((resolve) => (release = resolve));
    const answers = [async () => [event(1), event(2)], async () => (await later, [event(1), event(2)])];
    fake.bridge.evidence.list = vi.fn(() => answers.shift()!()) as never;
    const mine = refreshEvents();
    const background = refreshEvents(); // started after mine, answers after it
    let done = false;
    void mine.then(() => (done = true));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(done).toBe(false); // waits for the newer refresh instead of returning with nothing shown
    release();
    await Promise.all([mine, background]);
    expect(useStore.getState().events.map((e) => e.seq)).toEqual([1, 2]);
  });

  it("shows the bundled catalogue version and the backend's last check, never simulated ones", async () => {
    await hydrate();
    const { settings } = useStore.getState();
    expect(settings.catalogue_version).toBe("2026-11-10");
    expect(settings.last_catalogue_check).toBeNull();
  });

  it("shows the backend's benchmark, or none, instead of a simulated one", async () => {
    fake.bridge.models.hardware = vi.fn(async () => ({ ...HARDWARE, benchmark: null }));
    await hydrate();
    expect(useStore.getState().hardware.benchmark).toBeUndefined();
  });

  it("creates a real support bundle where the user chose", async () => {
    const r = await api.system.supportBundle();
    expect(fake.bridge.system.supportBundle).toHaveBeenCalledOnce();
    expect(r).toEqual({ ok: true, file_name: "aios-support-bundle-1.zip", path: expect.stringContaining("Documents") });
  });

  it("a cancelled save dialog creates nothing and is not an error", async () => {
    fake.bridge.system.supportBundle = vi.fn(async () => null);
    expect(await api.system.supportBundle()).toEqual({ ok: false, cancelled: true, error: "" });
  });

  it("explains a catalogue check that this build cannot run", async () => {
    const r = await api.settings.checkCatalogue();
    expect(r).toEqual({ ok: false, error: expect.stringContaining("can’t be checked in this build yet") });
  });
});

describe("desktop app: the suggested model downloads from Hugging Face (ac-02)", () => {
  const ENTRY = "minicpm5-2b-q4_k_m-openbmb-gguf";
  const state = (status: DownloadState["status"], received: number): DownloadState => ({
    entry_id: ENTRY,
    status,
    received_bytes: received,
    total_bytes: 1_561_318_368,
    speed_bps: status === "downloading" ? 1_000_000 : 0,
    error: null,
    started_at: "2026-11-12T13:00:00Z",
  });

  it("ac-02 shows the one model the backend suggests for this computer", async () => {
    fake.bridge.models.hardware = vi.fn(async () => ({ ...HARDWARE, recommended_entry_id: ENTRY }));
    await hydrate();
    expect(selectRecommendedEntry(useStore.getState())).toBe(ENTRY);
  });

  it("ac-02 shows progress, pauses, resumes and installs the finished download", async () => {
    let current = state("downloading", 100);
    fake.bridge.models.download = vi.fn(async () => undefined);
    fake.bridge.models.downloads = vi.fn(async () => [current]);
    fake.bridge.models.pauseDownload = vi.fn(async () => (current = state("paused", 200)));
    fake.bridge.models.resumeDownload = vi.fn(async () => (current = state("downloading", 200)));

    api.models.download(ENTRY);
    await vi.waitFor(() => expect(useStore.getState().downloads[ENTRY]?.received_bytes).toBe(100));
    api.models.pause(ENTRY);
    await vi.waitFor(() => expect(useStore.getState().downloads[ENTRY]?.status).toBe("paused"));
    api.models.resume(ENTRY);
    await vi.waitFor(() => expect(useStore.getState().downloads[ENTRY]?.status).toBe("downloading"));

    current = state("done", 1_561_318_368);
    fake.bridge.models.installed = vi.fn(async () => [{ ...MODEL, id: ENTRY, catalogue_entry_id: ENTRY }]);
    await refreshDownloads();
    const s = useStore.getState();
    expect(s.downloads[ENTRY]).toBeUndefined(); // done: it is now an installed model
    expect(s.installedModels.map((m) => m.id)).toContain(ENTRY);
    stopWatchingDownloads();
  });

  it("ac-02 explains a download that stopped", async () => {
    fake.bridge.models.downloads = vi.fn(async () => [{ ...state("failed", 300), error: "mirror_unreachable" }]);
    await refreshDownloads();
    expect(useStore.getState().downloads[ENTRY]?.error).toMatch(/publisher could not be reached/);
    expect(useStore.getState().downloads[ENTRY]?.error_kind).toBe("connection");
  });

  it("a file that did not pass its check is told as damaged, not as a dropped connection (checklist 4)", async () => {
    fake.bridge.models.downloads = vi.fn(async () => [{ ...state("failed", 0), error: "digest_mismatch" }]);
    await refreshDownloads();
    expect(useStore.getState().downloads[ENTRY]?.error_kind).toBe("damaged");
  });

  it("says at once that the publisher cannot be reached while AIOS keeps asking (checklist 1-2)", async () => {
    fake.bridge.models.downloads = vi.fn(async () => [{ ...state("downloading", 0), retrying: true }]);
    await refreshDownloads();
    expect(useStore.getState().downloads[ENTRY]).toMatchObject({ status: "downloading", retrying: true });
    stopWatchingDownloads();
  });
});

describe("desktop app: the company server (checklist 6-7)", () => {
  const remote = (code: string) => new Error(`Error invoking remote method 'aios:invoke': Error: ${code}`);

  it("a company server that cannot be reached asks whether to carry on here, keeping the message", async () => {
    fake.bridge.conversations.send = vi.fn(async () => {
      throw remote("company_unreachable");
    });
    const result = await api.conversations.send("conv-1", "hello");
    expect(result).toMatchObject({ ok: false, reason: "company_unreachable" });
    expect(useStore.getState().continueLocally).toEqual({ conversation_id: "conv-1", pending_text: "hello" });
  });

  it("an answer cut off by the company server is offered to carry on here", async () => {
    fake.bridge.conversations.send = vi.fn(
      async () => ({ user: null, assistant: { id: "m-9", status: "partial", provider: "company" } }) as unknown as Exchange,
    );
    expect(await api.conversations.send("conv-1", "hello")).toEqual({ ok: true });
    expect(useStore.getState().continueLocally).toEqual({ conversation_id: "conv-1", partial_message_id: "m-9" });
    expect(useStore.getState().toasts.at(-1)?.title).toBe("The connection to the company server dropped");
  });

  it("Continue on this computer moves the conversation here and carries on", async () => {
    fake.bridge.conversations.continueLocally = vi.fn(async () => ({}) as never);
    useStore.setState({ continueLocally: { conversation_id: "conv-1", partial_message_id: "m-9" } });
    expect(await api.conversations.continueLocally("conv-1", { partialMessageId: "m-9" })).toBe(true);
    expect(fake.bridge.conversations.continueLocally).toHaveBeenCalledWith("conv-1", { partialMessageId: "m-9" });
    expect(useStore.getState().continueLocally).toBeNull();
  });
});

describe("desktop app: live answers and Stop", () => {
  it("shows the answer as it is written, then hands over to the stored messages", async () => {
    vi.useFakeTimers();
    try {
      const conv = {
        id: "c-1",
        project_id: "p-1",
        title: "Prices",
        classification_effective: "internal" as const,
        classification_source: "project" as const,
        provider_mode: "local" as const,
        current_provider: "local" as const,
        model_id: null,
        archived: false,
        created_at: "2026-11-16T09:00:00Z",
        updated_at: "2026-11-16T09:00:00Z",
      };
      useStore.setState({ conversations: [conv], messages: [], generation: null });
      fake.bridge.conversations.generation = vi.fn(async () => ({
        generating: true,
        message_id: "m-live",
        phase: "streaming" as const,
        provider: "local" as const,
        text: "The first words",
      }));
      const end = watchAnswer("c-1", "Where is the price list?");
      expect(useStore.getState().messages.map((m) => m.content)).toEqual(["Where is the price list?"]);
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      const s = useStore.getState();
      expect(s.generation).toEqual({ conversation_id: "c-1", message_id: "m-live", phase: "streaming", provider: "local" });
      expect(s.messages.find((m) => m.id === "m-live")).toMatchObject({ status: "streaming", content: "The first words" });

      end();
      expect(useStore.getState().generation).toBeNull();
      expect(useStore.getState().messages.some((m) => m.content === "Where is the price list?")).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("ready for testing s5: a poll with no new words changes nothing, so nothing is drawn again", async () => {
    vi.useFakeTimers();
    try {
      const conv = {
        id: "c-1",
        project_id: "p-1",
        title: "Prices",
        classification_effective: "internal" as const,
        classification_source: "project" as const,
        provider_mode: "local" as const,
        current_provider: "local" as const,
        model_id: null,
        archived: false,
        created_at: "2026-11-16T09:00:00Z",
        updated_at: "2026-11-16T09:00:00Z",
      };
      useStore.setState({ conversations: [conv], messages: [], generation: null });
      let text = "The first words";
      // Each poll brings new objects, as the bridge does, with the same sources in them.
      fake.bridge.conversations.generation = vi.fn(async () => ({ generating: true, message_id: "m-live", phase: "streaming" as const, provider: "local" as const, text, sources: [{ name: "prices.pdf" }] as never }));
      const end = watchAnswer("c-1", "Where is the price list?");
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      const before = useStore.getState();
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS); // the same words again
      expect(useStore.getState().messages).toBe(before.messages);
      expect(useStore.getState().generation).toBe(before.generation);
      text = "The first words and more";
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      expect(useStore.getState().messages.find((m) => m.id === "m-live")?.content).toBe("The first words and more");
      end();
    } finally {
      vi.useRealTimers();
    }
  });

  it("ready for testing s6: reading the library again keeps a document that did not change, so its row is not drawn again", async () => {
    const raw = (status: string) => [
      { id: "d1", name: "Prices.pdf", kind: "PDF", size_bytes: 10, collection: "Folder", origin: "C:/x", added_at: "2026-12-01T09:00:00Z", status },
      { id: "d2", name: "Plan.docx", kind: "Word", size_bytes: 20, collection: "Folder", origin: "C:/x", added_at: "2026-12-01T09:00:00Z", status: "ready" },
    ];
    let status = "reading";
    // Each read brings new objects, as the bridge does.
    fake.bridge.knowledge.list = vi.fn(async () => raw(status) as never);
    await refreshKnowledge();
    const [d1, d2] = useExtras.getState().knowledge;
    status = "ready";
    await refreshKnowledge();
    const [n1, n2] = useExtras.getState().knowledge;
    expect(n2).toBe(d2);
    expect(n1).not.toBe(d1);
    expect(n1?.status).toBe("ready");
  });

  it("Ask again clears the earlier answer at once, not when the new one starts arriving", async () => {
    vi.useFakeTimers();
    try {
      const conv = {
        id: "c-1",
        project_id: "p-1",
        title: "Prices",
        classification_effective: "internal" as const,
        classification_source: "project" as const,
        provider_mode: "local" as const,
        current_provider: "local" as const,
        model_id: null,
        archived: false,
        created_at: "2026-11-16T09:00:00Z",
        updated_at: "2026-11-16T09:00:00Z",
      };
      const message = { conversation_id: "c-1", classification_effective: "internal" as const, classification_source: "project" as const, status: "complete" as const, provider: "local" as const, model_id: null, prompt_tokens: 0, completion_tokens: 0, created_at: "2026-11-16T09:00:00Z" };
      useStore.setState({
        conversations: [conv],
        generation: null,
        messages: [
          { ...message, id: "m-q", role: "user", content: "Where is the price list?" },
          { ...message, id: "m-a", role: "assistant", content: "The earlier answer", sources: [{ name: "prices.pdf" }] as never },
        ],
      });
      let text = "";
      fake.bridge.conversations.generation = vi.fn(async () => ({ generating: true, message_id: "m-a", phase: "preparing" as const, provider: "local" as const, text }));
      const end = watchAnswer("c-1", null, true);
      const answer = () => useStore.getState().messages.find((m) => m.id === "m-a");
      expect(answer()).toMatchObject({ content: "", status: "streaming" });
      expect(answer()?.sources).toBeUndefined();
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      expect(answer()?.content).toBe(""); // no words yet: still not the earlier answer
      text = "The new";
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      expect(answer()?.content).toBe("The new");
      end();
    } finally {
      vi.useRealTimers();
    }
  });

  it("Carrying on here after a cut-off answer keeps that answer; the new one is written below it", async () => {
    vi.useFakeTimers();
    try {
      const conv = {
        id: "c-1",
        project_id: "p-1",
        title: "Prices",
        classification_effective: "internal" as const,
        classification_source: "project" as const,
        provider_mode: "company" as const,
        current_provider: "company" as const,
        model_id: null,
        archived: false,
        created_at: "2026-11-16T09:00:00Z",
        updated_at: "2026-11-16T09:00:00Z",
      };
      const message = { conversation_id: "c-1", classification_effective: "internal" as const, classification_source: "project" as const, provider: "company" as const, model_id: null, prompt_tokens: 0, completion_tokens: 0, created_at: "2026-11-16T09:00:00Z" };
      useStore.setState({
        conversations: [conv],
        generation: null,
        messages: [
          { ...message, id: "m-q", role: "user", status: "complete" as const, content: "Where is the price list?" },
          { ...message, id: "m-cut", role: "assistant", status: "partial" as const, content: "The price list is in" },
        ],
      });
      fake.bridge.conversations.generation = vi.fn(async () => ({ generating: true, message_id: "m-on", phase: "streaming" as const, provider: "local" as const, text: "the shared folder." }));
      const end = watchAnswer("c-1", null);
      const cut = () => useStore.getState().messages.find((m) => m.id === "m-cut");
      expect(cut()).toMatchObject({ content: "The price list is in", status: "partial" });
      await vi.advanceTimersByTimeAsync(ANSWER_POLL_MS);
      expect(cut()).toMatchObject({ content: "The price list is in", status: "partial" });
      expect(useStore.getState().messages.find((m) => m.id === "m-on")).toMatchObject({ content: "the shared folder.", status: "streaming" });
      end();
    } finally {
      vi.useRealTimers();
    }
  });

  it("Stop asks the backend to end the answer being written", async () => {
    useStore.setState({ generation: { conversation_id: "c-1", message_id: "m-live", phase: "streaming", provider: "local" } });
    api.conversations.stop();
    await vi.waitFor(() => expect(fake.bridge.conversations.stop).toHaveBeenCalledWith("c-1"));
  });
});

describe("activity recording caught up (error messages vs design, situation 2)", () => {
  const status = (caught_up_at: string | null, state: "ok" | "unavailable" = "ok") => ({
    backend: "ok",
    database: "ok",
    version: "0.1.0",
    engine: { state: "no_model", build: null, loaded_model_id: null },
    writer: { state, pending: 0, caught_up_at },
    company: { enabled: false, reachable: false, base_url: null, model_name: null },
    generating_conversation_id: null,
  });
  const caughtUp = () => useStore.getState().toasts.filter((t) => t.title === "Activity recording has caught up");
  beforeEach(() => useStore.setState({ toasts: [] }));

  it("says so once when the backend has recorded what waited while AIOS runs", () => {
    applySystemStatus(status(null, "unavailable"));
    expect(caughtUp()).toHaveLength(0);
    const at = new Date().toISOString();
    applySystemStatus(status(at));
    applySystemStatus(status(at));
    expect(caughtUp()).toHaveLength(1);
    expect(caughtUp()[0].description).toBe("Everything that happened while it was paused is now in the record.");
  });

  it("says so after AIOS was started again and caught up before the window first looked", () => {
    applySystemStatus(status(new Date(Date.now() - 5_000).toISOString()));
    expect(caughtUp()).toHaveLength(1);
  });

  it("says nothing on an ordinary start, nor for an old catch-up when the window opens later", () => {
    applySystemStatus(status(null, "unavailable"));
    applySystemStatus(status(null));
    expect(caughtUp()).toHaveLength(0);
    resetCaughtUpForTests();
    applySystemStatus(status(new Date(Date.now() - 10 * 60_000).toISOString()));
    expect(caughtUp()).toHaveLength(0);
  });
});