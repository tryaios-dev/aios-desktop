/**
 * Network security in the browser preview: a sample computer, in the backend's shapes
 * (services/backend/aios_backend/apps/network_security). Nothing here reads a real computer.
 *
 * A check takes a few seconds and moves through its four parts. The sample findings are fixed: the
 * real ones come from the backend's rules. Addresses are from the documentation ranges only.
 */
import type { NetworkFinding, NetworkHistory, NetworkSnapshot, NetworkState } from "@aios/bridge-contract";

const PART_MS = 900;
const PARTS = ["connected", "listening", "firewall", "sharing"] as const;
const EXPLAIN_TICK_MS = 45;

const MS = { status: "named", name: "Microsoft Windows" } as const;
const SYSTEM32 = "C:\\Windows\\System32";
type Publisher = NonNullable<NetworkFinding["program"]>["publisher"];
const program = (key: string, name: string, path: string | null, publisher: Publisher, extra: object = {}) => ({
  key,
  name,
  path,
  services: [] as string[],
  publisher,
  first_seen: null as string | null,
  ...extra,
});

const UPDATER = program("c:\\programdata\\updater\\updater.exe", "updater.exe", "C:\\ProgramData\\Updater\\updater.exe", { status: "none" });
const SYSTEM = program("name:system", "System", null, { status: "unknown" });
const RDP = program(`${SYSTEM32}\\svchost.exe|termservice`.toLowerCase(), "svchost.exe", `${SYSTEM32}\\svchost.exe`, MS, { services: ["Remote Desktop Services"] });
const CLIENTS = { name: "Clients", path: "D:\\Shared\\Clients", share_access: null, file_access: [{ who: "Office staff", sid: "S-1-5-21-7-1104", rights: "change" as const }] };

function snapshot(at: string): NetworkSnapshot {
  const seen = (p: ReturnType<typeof program>) => ({ ...p, first_seen: p.first_seen ?? at });
  return {
    checked_at: at,
    connected: [
      { program: seen(program("c:\\program files (x86)\\microsoft\\edge\\application\\msedge.exe", "msedge.exe", "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe", { status: "named", name: "Microsoft Corporation" })), remotes: [{ address: "203.0.113.24", port: 443, place: "internet" }, { address: "198.51.100.7", port: 443, place: "internet" }] },
      { program: seen(program("c:\\program files\\microsoft onedrive\\onedrive.exe", "OneDrive.exe", "C:\\Program Files\\Microsoft OneDrive\\OneDrive.exe", { status: "named", name: "Microsoft Corporation" })), remotes: [{ address: "2001:db8:85a3::8a2e:370:7334", port: 443, place: "internet" }] },
      { program: seen(program("c:\\program files\\calder\\printassist\\printassist.exe", "PrintAssist.exe", "C:\\Program Files\\Calder\\PrintAssist\\PrintAssist.exe", { status: "named", name: "Calder Print Systems" })), remotes: [{ address: "192.168.1.60", port: 9100, place: "local_network" }] },
      { program: seen(UPDATER), remotes: [{ address: "203.0.113.142", port: 8443, place: "internet" }] },
    ],
    listening: [
      { program: seen(SYSTEM), port: 445, scope: "network" },
      { program: seen(RDP), port: 3389, scope: "network" },
      { program: seen(program("aios", "AIOS", null, { status: "unknown" }, { own: true })), port: 47321, scope: "this_computer" },
    ],
    firewall: { profiles: [{ kind: "domain", on: true }, { kind: "private", on: true }, { kind: "public", on: true }], others: [] },
    shares: [CLIENTS],
    unchecked: [{ part: "sharing", reason: "needs_administrator", item: "Clients" }],
  };
}

function findings(at: string, first: string): NetworkFinding[] {
  const base = { first_seen: first, last_seen: at };
  return [
    { id: "a1f0c3d2e4b5a6c7", kind: "unsigned_program_connected", label: "new", ...base, program: { ...UPDATER, first_seen: first }, remotes: [{ address: "203.0.113.142", port: 8443, place: "internet" }] },
    { id: "b2e1d4c3f5a6b7c8", kind: "listening_on_network", label: "listening", ...base, program: { ...SYSTEM, first_seen: first }, ports: [445] },
    { id: "c3d2e5f4a6b7c8d9", kind: "listening_on_network", label: "listening", ...base, program: { ...RDP, first_seen: first }, ports: [3389] },
    { id: "d4c3f6a5b7c8d9e0", kind: "share_unchecked", label: "unchecked", ...base, share: CLIENTS },
  ];
}

const EXPLANATION =
  "A program called updater.exe is talking to a computer on the internet, and it was not doing so at the check before. Programs with a name like this are usually the part of an app that fetches its new versions, which is normal. What makes this one worth a look is that the file does not say who made it. Start by finding out which app it belongs to: the folder it sits in is often the clue. If nothing you installed explains it, ask whoever looks after this computer.";

export class SimNetwork {
  private snapshot: NetworkSnapshot | null = null;
  private found: NetworkFinding[] = [];
  private running: NetworkState["running"] = null;
  private explaining: NetworkState["explaining"] = null;
  private explanations: NetworkState["explanations"] = [];
  private recheck: NetworkState["recheck"] = null;
  private unseen = false;
  private run = 0;
  private admin: NonNullable<NetworkState["admin"]> = { on: false, since: null, sources: {}, busy: null, problem: null };

  constructor(private readonly skill: () => { added: boolean; on: boolean }) {}

  state(): NetworkState {
    const { added, on } = this.skill();
    if (!added) this.forget();
    else if (!on) this.stop();
    else if (!this.snapshot && !this.running) this.start(null);
    return {
      added,
      on,
      running: this.running,
      last_check: this.snapshot,
      findings: this.found,
      explanations: this.explanations,
      explaining: this.explaining,
      unseen: this.unseen,
      failed_at: null,
      recheck: this.recheck,
      interval_s: 900,
      keep_days: 14,
      admin: this.admin,
    };
  }

  /** Administrator mode in the preview: the approval takes a moment, then a made-up burst of failed
   * sign-ins from a device on the network shows up (the proposal's own example). */
  setAdmin(on: boolean): NetworkState {
    if (this.admin.busy) throw new Error("busy");
    this.admin = { ...this.admin, busy: on ? "on" : "off", problem: null };
    setTimeout(() => {
      this.admin = on
        ? { on: true, since: new Date().toISOString(), sources: { sign_ins: "ready", activity_log: "ready" }, busy: null, problem: null, folders: ["desktop", "documents", "pictures"] }
        : { on: false, since: null, sources: {}, busy: null, problem: null };
      if (!on) return;
      const ended = new Date(Date.now() - 8 * 3600_000);
      const started = new Date(ended.getTime() - 10 * 60_000);
      this.found = [
        {
          id: "f7a0000000000001",
          kind: "failed_sign_ins",
          label: "new",
          first_seen: started.toISOString(),
          last_seen: ended.toISOString(),
          burst: { source: "192.168.1.23", place: "local_network", workstation: "KALI", count: 41, started_at: started.toISOString(), ended_at: ended.toISOString(), minutes: 10, logon_types: [3], unknown_accounts: 30 },
        },
        {
          id: "f9a0000000000001",
          kind: "folder_burst",
          label: "new",
          first_seen: started.toISOString(),
          last_seen: ended.toISOString(),
          file_burst: { program_name: "invoice.exe", program_path: "C:\\Users\\Sam\\Downloads\\invoice.exe", folders: ["documents"], made: 156, deleted: 156, count: 312, started_at: started.toISOString(), ended_at: ended.toISOString(), minutes: 2 },
        },
        {
          id: "f10a000000000001",
          kind: "known_pattern",
          label: "new",
          first_seen: ended.toISOString(),
          last_seen: ended.toISOString(),
          pattern: {
            rule_id: "ed74fe75-7594-4b4b-ae38-e38e3fd2eb23",
            title: "Outbound RDP Connections Over Non-Standard Tools",
            author: "Markus Neis",
            url: "https://github.com/SigmaHQ/sigma/blob/97a340da810a1dc0a0f937caf462c912a9923528/rules/windows/network_connection/net_connection_win_rdp_outbound_over_non_standard_tools.yml",
            level: "high",
            group: "remote_desktop",
            program_name: "helper.exe",
            program_path: "C:\\Users\\Public\\helper.exe",
            address: "198.51.100.9",
            port: 3389,
            count: 4,
          },
        },
        ...this.found.filter((f) => !["failed_sign_ins", "folder_burst", "known_pattern"].includes(f.kind)),
      ];
      this.unseen = true;
    }, 1500);
    return this.state();
  }

  /** A sample history: the updater from the sample findings, every 5 minutes for 3 days. */
  history(): NetworkHistory {
    const day = (n: number) => new Date(Date.now() - n * 86400_000).toISOString().slice(0, 10);
    const days: Record<string, number> = {};
    for (let n = 0; n < 3; n++) days[day(n)] = 288;
    return {
      programs: [
        {
          key: "c:\\users\\sam\\appdata\\local\\updater.exe",
          name: "updater.exe",
          path: "C:\\Users\\Sam\\AppData\\Local\\updater.exe",
          destinations: [
            { address: "203.0.113.7", port: 443, place: "internet", names: ["updates.example"], first_seen: new Date(Date.now() - 3 * 86400_000).toISOString(), last_seen: new Date().toISOString(), days, night: 216 },
          ],
        },
      ],
      activity_log: this.admin.on,
      keep_days: 14,
    };
  }

  check(findingId?: string): NetworkState {
    const { added, on } = this.skill();
    if (!added) throw new Error("skill_not_added");
    if (!on) throw new Error("skill_off");
    if (!this.running) this.start(findingId ?? null);
    return this.state();
  }

  seen(): void {
    this.unseen = false;
  }

  explain(findingId: string): NetworkState {
    if (!this.found.some((f) => f.id === findingId)) throw new Error("finding_not_found");
    if (this.explaining) throw new Error("busy");
    const words = EXPLANATION.split(" ");
    let shown = 0;
    this.explaining = { finding_id: findingId, text: "" };
    const tick = () => {
      if (!this.explaining) return;
      shown = Math.min(words.length, shown + 2);
      this.explaining = { finding_id: findingId, text: words.slice(0, shown).join(" ") };
      if (shown < words.length) setTimeout(tick, EXPLAIN_TICK_MS);
      else {
        this.explanations = [...this.explanations.filter((e) => e.finding_id !== findingId), { finding_id: findingId, text: this.explaining.text, model_id: "qwen3-8b-q4km", made_at: new Date().toISOString() }];
        this.explaining = null;
      }
    };
    setTimeout(tick, 900);
    return this.state();
  }

  deleteFindings(): void {
    this.forget();
  }

  private start(findingId: string | null): void {
    const mine = ++this.run;
    const at = new Date().toISOString();
    this.running = { started_at: at, part: PARTS[0], parts: [...PARTS], finding_id: findingId };
    PARTS.forEach((part, i) =>
      setTimeout(() => {
        if (this.run !== mine || !this.running) return;
        this.running = { ...this.running, part };
      }, i * PART_MS),
    );
    setTimeout(() => {
      if (this.run !== mine) return;
      const now = new Date().toISOString();
      const first = this.found[0]?.first_seen ?? now;
      const isNew = this.found.length === 0;
      this.snapshot = snapshot(now);
      this.found = findings(now, first);
      if (isNew) this.unseen = true;
      if (findingId) this.recheck = { finding_id: findingId, result: this.found.some((f) => f.id === findingId) ? "still" : "gone", at: now };
      this.running = null;
    }, PARTS.length * PART_MS);
  }

  private stop(): void {
    this.run += 1;
    this.running = null;
  }

  private forget(): void {
    this.stop();
    this.snapshot = null;
    this.found = [];
    this.explanations = [];
    this.explaining = null;
    this.recheck = null;
    this.unseen = false;
  }
}
