/**
 * Browser preview only (`pnpm dev:ui`): a simulated backend behind the same `AiosBridge` interface as
 * the desktop app's `window.aios`. The screens, `@/lib/api` and `@/bridge/live` run unchanged; only
 * the data source differs. Everything here is sample data from the design handover, kept in memory
 * (a reload starts again). It is never used when `window.aios` exists, so the desktop app only ever
 * shows what the real backend holds.
 */
import type {
  AiosBridge,
  CatalogueEntry as LiveCatalogueEntry,
  Conversation as LiveConversation,
  DownloadState as LiveDownload,
  EvidenceEvent as LiveEvent,
  InstalledModel as LiveModel,
  InstalledSkill as LiveInstalledSkill,
  KnowledgeDoc as LiveKnowledgeDoc,
  MediaItem as LiveMediaItem,
  SkillEntry as LiveSkillEntry,
  Message as LiveMessage,
  Project as LiveProject,
  SavedDraft as LiveSavedDraft,
  SavedResult as LiveSavedResult,
  SavedSummary as LiveSavedSummary,
  SecurityLevel,
  Settings as LiveSettings,
} from "@aios/bridge-contract";
import type { Conversation, EvidenceEvent, Message, Project } from "@/lib/types";
import { kindOf, unreadableReason } from "@/data/knowledge";
import { pickAnswer } from "./answers";
import { SimNetwork } from "./networkSecurity";
import { SimDevices } from "./devices";
import { simDocuments } from "./documents";
import { SIM_SEARCH_SERVICES } from "./searchServices";
import { SIM_CATALOGUE, SIM_HARDWARE } from "./catalogue";
import {
  SEED_CHECKPOINTS,
  SEED_CONVERSATIONS,
  SEED_DEFAULT_PROJECT_ID,
  SEED_EVENTS,
  SEED_INSTALLED_MODELS,
  SEED_MESSAGES,
  SEED_PROJECTS,
  SEED_WORKSPACES,
  SEED_STREAM,
} from "./seed";

/** Prompt masking in the browser preview: Settings as a new install has them. */
const MASK_GROUP: Record<string, "always_hidden" | "default" | "off"> = { PASSWORD: "always_hidden", SECRET: "always_hidden", COMPANY: "off", PLACE: "off", HEALTH: "off", AGE: "off" };
const simMasking = {
  categories: ["SECRET", "PASSWORD", "CARD", "IBAN", "BANK_ACCOUNT", "ID_NUMBER", "EMAIL", "PHONE", "URL", "IP_ADDRESS", "DATE_OF_BIRTH", "ADDRESS", "TERM", "PERSON", "COMPANY", "PLACE", "HEALTH", "AGE"].map((id) => ({
    id,
    on: MASK_GROUP[id] !== "off",
    locked: MASK_GROUP[id] === "always_hidden",
    group: MASK_GROUP[id] ?? ("default" as const),
    by_organisation: false,
  })),
  health_check: "off" as const,
  enabled: true,
  organisation_hide: [] as string[],
};
const simTerms: Array<{ id: string; workspace_id: string; term: string; kind: "hide" | "allow"; created_at: string }> = [];

/** The price list the browser preview shows (the desktop app gets it from the backend). */
const SIM_PRICES = {
  checked: "2026-12-02",
  stale: false,
  providers: [
    { id: "claude", provider: "Anthropic", prices_url: "https://www.anthropic.com/pricing", keys_url: "https://platform.claude.com/settings/keys", keys_site: "platform.claude.com", headline: "claude-sonnet-5-5", note: null, models: [
      { id: "claude-fable-5-2", name: "Claude Fable 5.2", price_in: 8, price_out: 40 },
      { id: "claude-opus-5-5", name: "Claude Opus 5.5", price_in: 4, price_out: 20 },
      { id: "claude-sonnet-5-5", name: "Claude Sonnet 5.5", price_in: 2, price_out: 10 },
      { id: "claude-haiku-5-5", name: "Claude Haiku 5.5", price_in: 0.1, price_out: 0.5 },
    ] },
    { id: "chatgpt", provider: "OpenAI", prices_url: "https://openai.com/api/pricing", keys_url: "https://platform.openai.com/api-keys", keys_site: "platform.openai.com", headline: "gpt-6.2-sol", note: null, models: [{ id: "gpt-6.2-sol", name: "GPT-6.2 Sol", price_in: 2, price_out: 10 }] },
    { id: "gemini-3-pro", provider: "Google", prices_url: "https://ai.google.dev/gemini-api/docs/pricing", keys_url: "https://aistudio.google.com/app/apikey", keys_site: "aistudio.google.com", headline: "gemini-3.1-pro-preview", note: "More for prompts over 200,000 tokens.", models: [{ id: "gemini-3.1-pro-preview", name: "Gemini 3.1 Pro", price_in: 2, price_out: 12 }] },
    { id: "mistral", provider: "Mistral AI", prices_url: "https://mistral.ai/pricing", keys_url: "https://console.mistral.ai/api-keys", keys_site: "console.mistral.ai", headline: "mistral-large-latest", note: null, models: [{ id: "mistral-large-latest", name: "Mistral Large 4", price_in: 0.7, price_out: 2.1 }] },
    { id: "deepseek-v4", provider: "DeepSeek", prices_url: "https://api-docs.deepseek.com/quick_start/pricing", keys_url: "https://platform.deepseek.com/api_keys", keys_site: "platform.deepseek.com", headline: "deepseek-v4-pro", note: "Double at DeepSeek’s busy hours.", models: [{ id: "deepseek-v4-pro", name: "DeepSeek V4", price_in: 0.66, price_out: 1.98 }] },
    { id: "kimi-k2", provider: "Moonshot AI", prices_url: "https://platform.moonshot.ai/docs/pricing/chat", keys_url: "https://platform.moonshot.ai/console/api-keys", keys_site: "platform.moonshot.ai", headline: "kimi-k3", note: null, models: [{ id: "kimi-k3", name: "Kimi K3", price_in: 3, price_out: 15 }] },
    { id: "perplexity", provider: "Perplexity AI", prices_url: "https://docs.perplexity.ai/getting-started/pricing", keys_url: "https://www.perplexity.ai/account/api/keys", keys_site: "perplexity.ai", headline: null, note: "Charged per token and per web search.", models: [] },
  ],
};

const APP_VERSION = "0.1.0";
const CATALOGUE_VERSION = "2026-11-12";
/** A message longer than this is refused as too large for the model, as the backend does. */
const MAX_MESSAGE_CHARS = 60_000;

const now = () => new Date().toISOString();
const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
let counter = 0;
const newId = () => {
  counter += 1;
  const hex = (Date.now().toString(16) + counter.toString(16).padStart(6, "0")).padStart(32, "0").slice(-32);
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-8${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
};
const fail = (code: string): never => {
  throw new Error(code);
};

/* ------------------------------------------------------------------ voice */
const SIM_VOICE_WORDS = "Summarise this document in three bullet points, please".split(" ");
const simVoice: { bytes: number; modelAt: number | null } = { bytes: 0, modelAt: 0 };
const SIM_VOICE_MODEL_BYTES = 190_085_487;
/** The speech model "downloads" in about 8 s once asked for; it is there from the start otherwise. */
const simVoiceModel = () => {
  const elapsed = simVoice.modelAt === null ? 0 : Date.now() - simVoice.modelAt;
  const received =
    simVoice.modelAt === 0
      ? SIM_VOICE_MODEL_BYTES
      : Math.min(SIM_VOICE_MODEL_BYTES, Math.round((elapsed / 8000) * SIM_VOICE_MODEL_BYTES));
  const status = simVoice.modelAt === null ? "missing" : received < SIM_VOICE_MODEL_BYTES ? "downloading" : "ready";
  return {
    status,
    received_bytes: status === "missing" ? 0 : received,
    total_bytes: SIM_VOICE_MODEL_BYTES,
    error: null,
  } as const;
};
const simRecording: { total: number; received: number; state: "working" | "done" | "stopped" } = {
  total: 0,
  received: 0,
  state: "working",
};
const simRecordingNow = () => ({
  recording_id: "7e".repeat(16),
  state: simRecording.state,
  total_s: simRecording.total,
  done_s: simRecording.state === "done" ? simRecording.total : simRecording.received,
  waiting_s: 0,
  backlog_s: 60,
  text: Array.from({ length: Math.ceil(simRecording.received / 30) }, () => SIM_VOICE_WORDS.join(" ") + ".").join(" "),
});
/** One more word for every 0.6 s of sound (16 kHz, 16-bit). */
const simVoiceText = () => SIM_VOICE_WORDS.slice(0, Math.floor(simVoice.bytes / 19_200)).join(" ");

/* ------------------------------------------------------------------ conversion */
const toProject = (p: Project): LiveProject => ({ ...p, derived_from_project_id: p.derived_from_project_id ?? null });
const toConversation = (c: Conversation): LiveConversation => ({
  ...c,
  last_message_preview: c.last_message_preview ?? null,
  moves: c.moves ?? [],
});
const toMessage = (m: Message): LiveMessage => ({
  id: m.id,
  conversation_id: m.conversation_id,
  role: m.role,
  content: m.content,
  classification_effective: m.classification_effective,
  classification_source: m.classification_source,
  status:
    m.status === "complete" || m.status === "partial" || m.status === "error" || m.status === "stopped"
      ? m.status
      : "complete",
  provider: m.provider,
  model_id: m.model_id,
  prompt_tokens: m.prompt_tokens,
  completion_tokens: m.completion_tokens,
  created_at: m.created_at,
  evidence_pending: m.evidence_pending ?? false,
  evidence_seq: m.evidence_seq ?? null,
  previous_versions: m.previous_versions ?? [],
  continued_from: m.continued_from ?? null,
});
const toEvent = (e: EvidenceEvent): LiveEvent => ({
  id: e.seq,
  event_id: `${e.stream_id}-${e.seq}`,
  event_type: e.event_type,
  actor: e.actor,
  ts: e.ts,
  project_id: e.project_id ?? null,
  conversation_id: e.conversation_id ?? null,
  payload: {
    ...(e.payload ?? {}),
    ...(e.provider ? { provider: e.provider } : {}),
    ...(e.model_digest ? { model_digest: e.model_digest } : {}),
  },
  seq: e.seq,
  pending: e.pending ?? false,
});
const toCatalogueEntry = (e: (typeof SIM_CATALOGUE)[number]): LiveCatalogueEntry => ({
  ...e,
  deviation_approval: e.deviation_approval ?? null,
});

/* ------------------------------------------------------------------ state */
const state = {
  firstRunComplete: true,
  backupLocation: null as string | null,
  lastBackupAt: null as string | null,
  lastBackupSize: null as number | null,
  workspaces: SEED_WORKSPACES.map((w) => ({ ...w })),
  projects: SEED_PROJECTS.map(toProject),
  conversations: SEED_CONVERSATIONS.map(toConversation),
  messages: SEED_MESSAGES.map(toMessage),
  events: SEED_EVENTS.map(toEvent),
  models: SEED_INSTALLED_MODELS.map((m) => ({ ...m })) as LiveModel[],
  downloads: new Map<string, LiveDownload>(),
  knowledge: [] as LiveKnowledgeDoc[],
  /** Collections left out of automatic use (whole-library spec R11). */
  offCollections: new Set<string>(),
  // Security levels (v1.0): a collection's level and a document's own level; none is SECRET.
  collectionLevels: new Map<string, SecurityLevel>(),
  docLevels: new Map<string, SecurityLevel>(),
  /** Saved results (v1.1): the preview keeps them in memory, with the documents they are. */
  saved: new Map<string, LiveSavedResult>(),
  skills: [] as LiveInstalledSkill[],
  settings: {
    update_check: true,
    catalogue_check: true,
    safe_mode_cpu: false,
    allow_web_search: true,
    default_model_id: SEED_INSTALLED_MODELS[0]?.id ?? null,
    voice_languages: null,
    knowledge_auto: true,
    last_update_check: new Date(Date.now() - 3 * 3_600_000).toISOString(),
    last_catalogue_check: null,
    update_available: null,
    app_version: APP_VERSION,
    catalogue_version: CATALOGUE_VERSION,
    schema_version: 4,
  } as LiveSettings,
};

const SIM_CHAT_FILES = new Map<string, import("@aios/bridge-contract").ChatFile[]>();
function simFiles(conversationId: string) {
  return SIM_CHAT_FILES.get(conversationId) ?? [];
}
function simAddFiles(conversationId: string, picked: Array<{ name: string; size: number }>) {
  const now = simFiles(conversationId);
  const files: import("@aios/bridge-contract").ChatFile[] = [];
  const refused: Array<{ name: string; reason: string }> = [];
  for (const p of picked) {
    const reason = unreadableReason(p.name);
    if (reason) refused.push({ name: p.name, reason });
    else if (now.length + files.length >= 10) refused.push({ name: p.name, reason: "A conversation can use 10 files at once. Remove one to add another." });
    else
      files.push({
        id: `file-${Math.random().toString(36).slice(2, 10)}`,
        conversation_id: conversationId,
        name: p.name,
        kind: kindOf(p.name),
        size_bytes: p.size,
        pages: p.name.endsWith(".pdf") ? 42 : null,
        status: "reading",
        problem: null,
        has_secret: false,
        kept: false,
        added_at: new Date().toISOString(),
      });
  }
  SIM_CHAT_FILES.set(conversationId, [...now, ...files]);
  setTimeout(() => {
    for (const f of files) f.status = "ready";
  }, 1200);
  if (files.length || refused.length) record("file_added", { actor: "user", payload: { files: files.length, refused: refused.length } });
  return { files: files.map((f) => ({ ...f })), refused };
}

function record(
  event_type: string,
  fields: {
    project_id?: string | null;
    conversation_id?: string | null;
    actor?: LiveEvent["actor"];
    payload?: LiveEvent["payload"];
  } = {},
): number {
  const seq = (state.events.at(-1)?.seq ?? 0) + 1;
  state.events.push({
    id: seq,
    event_id: newId(),
    event_type,
    actor: fields.actor ?? "user",
    ts: now(),
    project_id: fields.project_id ?? null,
    conversation_id: fields.conversation_id ?? null,
    payload: fields.payload ?? {},
    seq,
    pending: false,
  });
  return seq;
}

/* ------------------------------------------------------------------ pictures (R-7) */
const simMedia: LiveMediaItem[] = [];
/** A 1×1 picture: the preview has no GPU server, only the flow. */
const SIM_PICTURE = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
const SIM_PICTURE_MS = 5000;
const simMediaItem = (id: string) => simMedia.find((m) => m.id === id) ?? fail("media_not_found");
/** Moves a simulated job along by the time since it started: waiting, then making, then done. */
function simMediaNow(item: LiveMediaItem): LiveMediaItem {
  if (item.status === "queued" || item.status === "running") {
    const elapsed = Date.now() - Date.parse(item.created_at);
    if (elapsed >= SIM_PICTURE_MS) {
      Object.assign(item, {
        status: "done",
        progress: 1,
        position: null,
        mime: "image/png",
        size_bytes: 68,
        finished_at: now(),
      });
      record("media_completed", {
        project_id: item.project_id,
        actor: "app",
        payload: { kind: "image", status: "done", size_bytes: 68 },
      });
    } else if (elapsed >= 1000) {
      Object.assign(item, {
        status: "running",
        position: null,
        progress: Math.min(0.95, (elapsed - 1000) / (SIM_PICTURE_MS - 1000)),
      });
    }
  }
  return { ...item };
}

const CONVERSATION = "The conversation you are in";
/** The same skills the backend lists (services/backend/aios_backend/apps/skills/catalogue.py). */
const SIM_SKILLS: LiveSkillEntry[] = [
  [
    "write",
    "Write and summarise",
    "Draft, rewrite and shorten. The everyday work.",
    "Writing",
    "Draft a short, friendly email to our landlord about the heating.",
    true,
  ],
  [
    "read-documents",
    "Read my documents",
    "Answer from what is in My secure knowledge.",
    "Documents",
    "What notice period does the lease give us?",
    true,
  ],
  [
    "minutes",
    "Meeting minutes",
    "Turn rough notes or a transcript into minutes with actions.",
    "Writing",
    "Write minutes from these notes, with an action list.",
    false,
  ],
  [
    "spreadsheets",
    "Spreadsheet analyst",
    "Ask questions of a table and get figures back.",
    "Numbers",
    "Which supplier was cheapest over the year, and by how much?",
    false,
  ],
  [
    "contracts",
    "Contract checker",
    "Flag unusual clauses and missing terms in an agreement.",
    "Documents",
    "Check this lease for anything unusual before I sign.",
    false,
  ],
  [
    "translate",
    "Translator",
    "Translate between languages without going online.",
    "Languages",
    "Translate this letter into German and keep it formal.",
    false,
  ],
  [
    "voice",
    "Voice notes",
    "Turn a recording of a meeting or a voice note into text.",
    "Voice",
    "Turn this recording of Tuesday’s call into text.",
    false,
  ],
  [
    "charts",
    "Chart maker",
    "Turn figures into a clear chart you can paste into a report.",
    "Images",
    "Make a bar chart of monthly sales from this table.",
    false,
  ],
].map(([id, name, line, category, example, included]) => ({
  id: id as string,
  name: name as string,
  line: line as string,
  detail: line as string,
  category: category as LiveSkillEntry["category"],
  publisher: "AIOS",
  licence: included ? "Included" : "Apache-2.0",
  open_source: !included,
  size_bytes: included ? 0 : 420,
  version: "1.0",
  uses: [CONVERSATION],
  example: example as string,
  included: included as boolean,
  ...(id === "voice"
    ? {
        publisher: "Whisper community build",
        licence: "MIT",
        version: "1.9.5",
        size_bytes: 190_085_487,
        uses: ["Recordings you choose"],
      }
    : {}),
}));

SIM_SKILLS.push({
  id: "network-security",
  name: "Network security",
  line: "See what on this computer is talking to the internet, and what is listening on your network.",
  detail:
    "Shows, in plain words, what on this computer is talking to the internet, what is listening on the network and what has changed. It explains each finding and gives the steps to fix it. It changes nothing by itself.",
  category: "Security",
  publisher: "AIOS",
  licence: "Apache-2.0",
  open_source: true,
  size_bytes: 0,
  version: "1.0",
  uses: [
    "The programs on this computer that are connected to the internet or your network (name, publisher, folder, address and port)",
    "The programs that are waiting for connections, and on which port",
    "Whether the firewall is on or off",
    "Shared folders and who can open them",
  ],
  example: "A program that names no publisher, updater.exe, connected to the internet since the last check.",
  example_label: "You will see things like",
  included: false,
  bundled: true,
  page: "/network-security",
  never: [
    "Reads what is inside your files or your network traffic. No screenshots, no keystrokes.",
    "Changes anything, or asks for administrator rights. You make any fix yourself.",
    "Replaces antivirus or DDoS protection. It can miss short connections and malware.",
  ],
  keeps: "Findings are kept encrypted on this computer for 14 days, then deleted.",
  removal:
    "AIOS stops checking and deletes the findings it has kept. Nothing else on this computer is changed. You can add the skill again at any time.",
});

const simNetwork = new SimNetwork(() => {
  const k = state.skills.find((x) => x.id === "network-security");
  return { added: !!k, on: !!k?.enabled };
});

/** Phones and tablets: one sample phone; pairing shows a sample QR picture. */
export const simDevices = new SimDevices();

const SIM_FOLDER = "Documents/Client contracts";
const SIM_FILES = ["Lease agreement.docx", "Payment terms.pdf", "Budget 2026.xlsx"];

/** One sample document; the same file again keeps the one copy, as the backend does. */
function simCollections() {
  const names = [...new Set(state.knowledge.map((d) => d.collection))].sort();
  return names.map((name) => {
    const docs = state.knowledge.filter((d) => d.collection === name);
    const level = state.collectionLevels.get(name) ?? "secret";
    return {
      name,
      documents: docs.length,
      ready: docs.filter((d) => d.status === "ready").length,
      auto_use: !state.offCollections.has(name),
      summary: null,
      stay_here: 0,
      checking: 0,
      level,
      own_level: level,
      set_by_organisation: false,
    };
  });
}

// Security levels as the backend has them (library/levels.py): the door of Document masking is not
// in this build, so RESTRICTED and GENERAL RELEASE cannot be chosen (C19).
const SIM_LEVELS: SecurityLevel[] = ["top_secret", "secret", "confidential", "restricted", "general_release"];
const simRank = (level: SecurityLevel) => SIM_LEVELS.length - 1 - SIM_LEVELS.indexOf(level);
const simChoosable = (level: SecurityLevel) => level !== "restricted" && level !== "general_release";

function simDocLevel(d: { id: string; collection: string }): { level: SecurityLevel; own_level: SecurityLevel | null } {
  const collection = state.collectionLevels.get(d.collection) ?? "secret";
  const own = state.docLevels.get(d.id) ?? null;
  return { level: own && simRank(own) > simRank(collection) ? own : collection, own_level: own };
}

function simAdd(path: string, collection: string): LiveKnowledgeDoc {
  const parts = path.split("/");
  const name = parts.at(-1) ?? path;
  const origin = parts.slice(0, -1).join("/") || "Dropped in";
  const same = state.knowledge.find((d) => d.name === name && d.origin === origin);
  if (same) return same;
  const problem = unreadableReason(name);
  const doc: LiveKnowledgeDoc = {
    id: newId(),
    name,
    kind: kindOf(name),
    size_bytes: 40_000 + name.length * 1_000,
    pages: problem ? null : 3,
    collection,
    origin,
    added_at: now(),
    status: problem ? "failed" : "ready",
    problem,
  };
  state.knowledge.push(doc);
  record("knowledge_added", {
    actor: "user",
    payload: { documents: problem ? 0 : 1, could_not_read: problem ? 1 : 0 },
  });
  return doc;
}

// ------------------------------------------------------------------ Save to my knowledge (v1.1)
const SIM_SAVED_KIND = "Saved result";
const SIM_SAVED_COLLECTION = "Saved from conversations";

function simDone(conversationId: string): LiveMessage[] {
  return state.messages.filter((m) => m.conversation_id === conversationId && m.status === "complete" && m.content.trim());
}

/** The answers with their questions (the preview has no sources to list). */
function simAnswers(conversationId: string): { message_id: string; question: string; answer: string }[] {
  let question = "";
  const out: { message_id: string; question: string; answer: string }[] = [];
  for (const m of simDone(conversationId)) {
    if (m.role === "user") question = m.content;
    else out.push({ message_id: m.id, question, answer: m.content });
  }
  return out;
}

function simSavedOf(conversationId: string, messageId?: string | null): LiveSavedResult | undefined {
  return [...state.saved.values()].find((r) =>
    messageId ? r.kind === "answer" && r.message_id === messageId : r.kind === "conversation" && r.conversation_id === conversationId,
  );
}

/** The preview's summary: the first question and the last answer, as the local AI would shape it. */
function simSummary(conversationId: string): LiveSavedSummary | null {
  const answers = simAnswers(conversationId);
  if (!answers.length) return null;
  const clip = (t: string) => (t.length > 400 ? `${t.slice(0, 400)}…` : t);
  return {
    asked: clip(answers[0]!.question),
    concluded: clip(answers.at(-1)!.answer),
    decided: "Nothing was decided.",
    still_open: "Nothing is open.",
  };
}

function simSavedDraft(conversationId: string, messageId?: string): LiveSavedDraft {
  const c = conversation(conversationId);
  const all = simAnswers(c.id);
  const target = messageId ? all.filter((a) => a.message_id === messageId) : all;
  if (messageId && !target.length) fail("message_not_found");
  const before = simSavedOf(c.id, messageId);
  const kept = new Set(before?.answers.map((a) => a.message_id) ?? []);
  const done = simDone(c.id).length;
  const summary = messageId ? null : before?.summary ?? simSummary(c.id);
  return {
    kind: messageId ? "answer" : "conversation",
    conversation_id: c.id,
    message_id: messageId ?? null,
    title: before?.title ?? (messageId ? target[0]!.question.slice(0, 200) || "Saved answer" : c.title),
    summary,
    summary_state: messageId ? "none" : before?.summary ? "kept" : summary ? "written" : "no_result",
    flagged: [],
    answers: target.map((a) => ({ ...a, kept: Boolean(messageId) || kept.has(a.message_id) })),
    sources: [],
    messages: done,
    project_name: state.projects.find((p) => p.id === c.project_id)?.name ?? "",
    saved: before ? { doc_id: before.doc_id, at: before.updated_at, newer: Math.max(0, done - before.covers) } : null,
  };
}

const simSummaryText = (summary: LiveSavedSummary | null | undefined) =>
  summary
    ? [
        `Asked: ${summary.asked}`,
        `Concluded: ${summary.concluded}`,
        `Decided: ${summary.decided}`,
        `Still open: ${summary.still_open}`,
      ].join("\n")
    : "";

const project = (id: string) => state.projects.find((p) => p.id === id) ?? fail("project_not_found");
const conversation = (id: string) => state.conversations.find((c) => c.id === id) ?? fail("conversation_not_found");
const touch = <T extends { updated_at: string }>(x: T): T => Object.assign(x, { updated_at: now() });

function answer(conv: LiveConversation, prompt: string, regenerate: boolean): LiveMessage {
  const content = pickAnswer(prompt);
  const msg: LiveMessage = {
    id: newId(),
    conversation_id: conv.id,
    role: "assistant",
    content,
    classification_effective: conv.classification_effective,
    classification_source: conv.classification_source,
    status: "complete",
    provider: conv.current_provider,
    model_id: conv.model_id,
    prompt_tokens: Math.ceil(prompt.length / 4),
    completion_tokens: Math.ceil(content.length / 4),
    created_at: now(),
    evidence_pending: false,
    evidence_seq: null,
    previous_versions: [],
    continued_from: null,
  };
  msg.evidence_seq = record("request", {
    project_id: conv.project_id,
    conversation_id: conv.id,
    payload: { status: "complete", provider: conv.current_provider, ...(regenerate ? { regenerate: true } : {}) },
  });
  conv.last_message_preview = content.slice(0, 140);
  touch(conv);
  return msg;
}

/* ------------------------------------------------------------------ downloads */
function runDownload(entryId: string): void {
  const timer = setInterval(() => {
    const d = state.downloads.get(entryId);
    if (!d || d.status !== "downloading") return clearInterval(timer);
    d.received_bytes = Math.min(d.total_bytes, d.received_bytes + d.speed_bps / 4);
    if (d.received_bytes < d.total_bytes) return;
    clearInterval(timer);
    d.status = "verifying";
    d.speed_bps = 0;
    setTimeout(() => {
      const entry = SIM_CATALOGUE.find((e) => e.entry_id === entryId)!;
      state.models.push({
        id: entry.entry_id,
        catalogue_entry_id: entry.entry_id,
        name: entry.name,
        file_path: `%LOCALAPPDATA%\\AIOS\\models\\${entry.file_name}`,
        artifact_digest: entry.artifact_digest,
        size_bytes: entry.size_bytes,
        context_length: entry.context_length,
        licence: entry.licence,
        tier: entry.tier,
        installed_at: now(),
        source: "download",
      });
      d.status = "done";
      record("model_installed", {
        actor: "app",
        payload: { model_id: entry.entry_id, model_digest: entry.artifact_digest, size_bytes: entry.size_bytes },
      });
    }, 2600);
  }, 250);
}

/* ------------------------------------------------------------------ the bridge */
export const simBridge: AiosBridge = {
  system: {
    health: async () => ({
      backend: "ok",
      database: "ok",
      engine: "not_started",
      engine_build: null,
      engine_model: null,
      engine_cpu_fallback: false,
      engine_idle_unloaded: false,
      evidence_writer: "ok",
      version: APP_VERSION,
    }),
    status: async () => ({
      backend: "ok",
      database: "ok",
      version: APP_VERSION,
      engine: { state: "not_started", build: null, loaded_model_id: null },
      writer: { state: "ok", pending: 0 },
      company: { enabled: false, reachable: false, base_url: null, model_name: null },
      generating_conversation_id: null,
    }),
    info: async () => ({
      app_version: APP_VERSION,
      profile: "dev",
      schema_version: 4,
      data_paths: {
        root: "%LOCALAPPDATA%\\AIOS",
        chats_db: "data\\chats.db",
        recovery_package: "data\\recovery.pkg",
        models: "models",
        logs: "logs",
        backups: "backups",
      },
      licences: [
        { name: "llama.cpp", role: "Runs the AI model", licence: "MIT" },
        ...SIM_CATALOGUE.map((e) => ({ name: e.name, role: "AI model", licence: e.licence })),
        { name: "SQLCipher", role: "Encrypts your conversations", licence: "BSD-style" },
        { name: "Electron", role: "The application window", licence: "MIT" },
      ],
    }),
    supportBundle: async () => {
      await wait(900);
      return {
        file_name: "AIOS diagnostic file.zip",
        path: "Documents\\AIOS diagnostic file.zip",
        size_bytes: 48_213,
        file_count: 3,
        created_at: now(),
      };
    },
    openLink: async (url) => {
      window.open(url, "_blank", "noopener,noreferrer");
      return true;
    },
  },

  setup: {
    status: async () => ({
      first_run_complete: state.firstRunComplete,
      store_created: true,
      stream_id: SEED_STREAM.stream_id,
      signing_key_id: SEED_STREAM.signer_key_id,
      package_id: null,
      default_project_id: SEED_DEFAULT_PROJECT_ID,
      completed_at: null,
      last_restore_at: null,
      recovery_package_present: true,
      backup_location: state.backupLocation,
      last_backup_at: state.lastBackupAt,
      last_backup_size: state.lastBackupSize,
    }),
    createStore: async () => {
      const key = Array.from({ length: 8 }, () =>
        Math.random().toString(36).slice(2, 6).toUpperCase().padEnd(4, "X"),
      ).join("-");
      record("recovery_key_issued", { actor: "app" });
      return {
        recovery_key: key,
        package_id: newId(),
        stream_id: SEED_STREAM.stream_id,
        signing_key_id: SEED_STREAM.signer_key_id,
      };
    },
    createProject: async () => ({ default_project_id: SEED_DEFAULT_PROJECT_ID }),
    complete: async () => {
      state.firstRunComplete = true;
      return { default_project_id: SEED_DEFAULT_PROJECT_ID };
    },
    chooseBackupFolder: async () => ({
      path: "E:\\AIOS backups\\AIOS backup 2026-11-08",
      has_recovery_package: true,
      has_database: true,
    }),
    chooseBackupLocation: async () => "E:\\AIOS backups",
    setBackupLocation: async (folder) => {
      state.backupLocation = folder;
      return simBridge.setup.status();
    },
    saveRecoveryKey: async () => true,
    newRecoveryKey: async () => {
      const key = Array.from({ length: 8 }, () =>
        Math.random().toString(36).slice(2, 6).toUpperCase().padEnd(4, "X"),
      ).join("-");
      record("recovery_package_written", { actor: "app" });
      record("recovery_key_issued", { actor: "user" });
      return { recovery_key: key, package_id: newId(), issued_at: now() };
    },
    backup: async () => {
      if (!state.backupLocation) fail("no_backup_location");
      await wait(2200);
      const at = now();
      const size = 4_812_000 + state.messages.length * 1_400;
      state.lastBackupAt = at;
      state.lastBackupSize = size;
      record("backup_created", { payload: { size_bytes: size, files: 3 } });
      const stamp = `${at.slice(0, 10)} ${at.slice(11, 13)}${at.slice(14, 16)}`;
      return {
        path: `${state.backupLocation}\\AIOS backup ${stamp}`,
        size_bytes: size,
        files: 3,
        conversations: state.conversations.length,
        at,
      };
    },
    restore: async (input) => {
      await wait(3600);
      if (input.recovery_key.replace(/-/g, "").length !== 36) fail("r_checksum");
      record("restore", { actor: "app" });
      return { stream_id: SEED_STREAM.stream_id, epoch: 2 };
    },
  },

  settings: {
    get: async () => ({ ...state.settings }),
    update: async (patch) => Object.assign(state.settings, patch) && { ...state.settings },
    network: async () => [
      {
        id: "model-origin",
        host: "huggingface.co",
        port: 443,
        purpose: "AI models you install, downloaded directly from their publisher",
        kind: "fixed",
        enabled: true,
      },
      {
        id: "update-feed",
        host: "updates.example.eu",
        port: 443,
        purpose: "Signed update feed (at start, at most once a day)",
        kind: "fixed",
        enabled: true,
      },
      {
        id: "company-server",
        host: "ai.internal.example.com",
        port: 443,
        purpose: "Company AI server (configured by an operator)",
        kind: "configured",
        enabled: false,
      },
      // The preview cannot link a search service: both rows stay closed.
      { id: "linked-staan", host: "api.staan.ai", port: 443, purpose: "Staan web search", kind: "search", enabled: false },
      { id: "linked-brave", host: "api.search.brave.com", port: 443, purpose: "Brave Search web search", kind: "search", enabled: false },
    ],
    checkForUpdates: async () => {
      await wait(1400);
      state.settings.last_update_check = now();
      return { ...state.settings };
    },
    // The preview has no update feed: nothing is ever ready to install.
    installUpdate: async () => ({ scheduled: false }),
    updateOutcome: async () => null,
    checkCatalogue: async () => {
      state.settings.last_catalogue_check = now();
      return { version: CATALOGUE_VERSION, changed: false, checked_at: now() };
    },
    masking: async () => ({ ...simMasking }),
    updateMasking: async (categories: Record<string, boolean>) => {
      simMasking.categories = simMasking.categories.map((c) => (c.id in categories && !c.locked ? { ...c, on: categories[c.id] } : c));
      return { ...simMasking };
    },
    namesModel: async () => ({ state: "not_installed" as const, received_bytes: 0, total_bytes: 135_185_195, model: "privaite-pii-minilm-int8" }),
    downloadNamesModel: async () => fail("names_model_unavailable"),
    maskingTerms: async () => [...simTerms],
    addMaskingTerm: async (workspaceId: string, term: string, kind: "hide" | "allow") => {
      const row = { id: `term-${simTerms.length + 1}-${Date.now()}`, workspace_id: workspaceId, term, kind, created_at: new Date().toISOString() };
      simTerms.push(row);
      return row;
    },
    removeMaskingTerm: async (_workspaceId: string, termId: string) => {
      const at = simTerms.findIndex((t) => t.id === termId);
      if (at >= 0) simTerms.splice(at, 1);
    },
  },

  workspaces: {
    list: async () => state.workspaces.map((w) => ({ ...w })),
    create: async (input) => {
      const name = input.name.trim();
      if (state.workspaces.some((w) => w.name.toLowerCase() === name.toLowerCase()))
        return fail("workspace_name_taken");
      const w = { id: newId(), name, created_at: now(), updated_at: now() };
      state.workspaces.push(w);
      const p: LiveProject = {
        id: newId(),
        workspace_id: w.id,
        name: input.first_project_name.trim(),
        classification: input.classification ?? "restricted",
        classification_source: "project",
        derived_from_project_id: null,
        company_ai_enabled: false,
        archived: false,
        created_at: now(),
        updated_at: now(),
      };
      state.projects.unshift(p);
      record("project_created", { project_id: p.id });
      return { workspace: { ...w }, project: { ...p } };
    },
    rename: async (id, patch) => {
      const w = state.workspaces.find((x) => x.id === id);
      if (!w) return fail("workspace_not_found");
      const name = patch.name.trim();
      if (state.workspaces.some((x) => x.id !== id && x.name.toLowerCase() === name.toLowerCase()))
        return fail("workspace_name_taken");
      Object.assign(w, { name, updated_at: now() });
      return { ...w };
    },
  },

  projects: {
    list: async (workspaceId) =>
      state.projects.filter((p) => !workspaceId || p.workspace_id === workspaceId).map((p) => ({ ...p })),
    create: async (input) => {
      const p: LiveProject = {
        id: newId(),
        workspace_id: input.workspace_id ?? state.workspaces[0]!.id,
        name: input.name,
        classification: input.classification,
        classification_source: "project",
        derived_from_project_id: null,
        company_ai_enabled: false,
        archived: false,
        created_at: now(),
        updated_at: now(),
      };
      state.projects.unshift(p);
      record("project_created", { project_id: p.id });
      return { ...p };
    },
    update: async (id, patch) => ({ ...touch(Object.assign(project(id), patch)) }),
    remove: async (id) => {
      project(id);
      const convs = state.conversations.filter((c) => c.project_id === id).map((c) => c.id);
      state.projects = state.projects.filter((p) => p.id !== id);
      state.conversations = state.conversations.filter((c) => c.project_id !== id);
      state.messages = state.messages.filter((m) => !convs.includes(m.conversation_id));
      record("project_deleted", { payload: { conversations: convs.length } });
    },
    reclassify: async (id, to) => {
      const p = project(id);
      const order = { restricted: 0, internal: 1, public: 2 };
      if (order[to] > order[p.classification]) {
        const copy: LiveProject = {
          ...p,
          id: newId(),
          name: `${p.name} (${to[0]!.toUpperCase()}${to.slice(1)} copy)`,
          classification: to,
          classification_source: "review",
          derived_from_project_id: p.id,
          created_at: now(),
          updated_at: now(),
        };
        state.projects.unshift(copy);
        record("project_reclassified", { project_id: copy.id, payload: { to_class: to, reviewed_copy: true } });
        return { project: { ...copy }, reviewed_copy: true };
      }
      touch(Object.assign(p, { classification: to }));
      record("project_reclassified", { project_id: p.id, payload: { to_class: to } });
      return { project: { ...p }, reviewed_copy: false };
    },
    setCompanyAi: async () => fail("company_provider_disabled"),
    exportPackage: async (id, input) => {
      project(id);
      await wait(1200);
      const seq = record("project_exported", { project_id: id });
      return {
        file_name: input.file_name,
        path: `Documents\\${input.file_name}`,
        size_bytes: 86 * 1024,
        checksum: "9f2d7c1e4b6a8d0f3e5c7a9b1d3f5e7c9a1b3d5f7e9c1a3b5d7f9e1c3a5b7d9f",
        package_id: newId(),
        evidence_seq: seq,
      };
    },
    choosePackage: async () => ({
      path: "Documents\\supplier-faq.aiosproj",
      file_name: "supplier-faq.aiosproj",
      size_bytes: 86 * 1024,
    }),
    importPackage: async (_path, workspaceId) => {
      await wait(1400);
      const p: LiveProject = {
        id: newId(),
        workspace_id: workspaceId ?? state.workspaces[0]!.id,
        name: "Supplier FAQ",
        classification: "internal",
        classification_source: "import",
        derived_from_project_id: null,
        company_ai_enabled: false,
        archived: false,
        created_at: now(),
        updated_at: now(),
      };
      state.projects.unshift(p);
      record("project_imported", { project_id: p.id });
      return {
        project_id: p.id,
        project_name: p.name,
        conversations: 0,
        messages: 0,
        summaries: 0,
        warnings: [],
        remapped: true,
      };
    },
  },

  conversations: {
    list: async (projectId) =>
      state.conversations
        .filter((c) => c.project_id === projectId)
        .map((c) => {
          const saved = simSavedOf(c.id);
          return {
            ...c,
            saved: saved ? { doc_id: saved.doc_id, at: saved.updated_at, newer: Math.max(0, simDone(c.id).length - saved.covers) } : null,
          };
        }),
    create: async (projectId, title) => {
      const p = project(projectId);
      const c: LiveConversation = {
        id: newId(),
        project_id: p.id,
        title: title ?? "New conversation",
        classification_effective: p.classification,
        classification_source: "project",
        provider_mode: "local",
        current_provider: "local",
        model_id: state.settings.default_model_id,
        archived: false,
        created_at: now(),
        updated_at: now(),
        last_message_preview: null,
        moves: [],
      };
      state.conversations.push(c);
      record("conversation_created", { project_id: p.id, conversation_id: c.id });
      return { ...c };
    },
    // The preview cannot link a search service, so Search the web cannot be switched on.
    update: async (id, patch) => (patch.web_search ? fail("search_not_linked") : { ...touch(Object.assign(conversation(id), patch)) }),
    searchSuggest: async () => fail("search_not_linked"),
    searchRun: async () => fail("search_not_linked"),
    remove: async (id) => {
      const c = conversation(id);
      state.conversations = state.conversations.filter((x) => x.id !== id);
      state.messages = state.messages.filter((m) => m.conversation_id !== id);
      record("conversation_deleted", { project_id: c.project_id });
    },
    setProvider: async () => fail("company_provider_disabled"),
    messages: async (id) => state.messages.filter((m) => m.conversation_id === id).map((m) => ({ ...m })),
    send: async (id, text) => {
      const c = conversation(id);
      if (!text.trim()) fail("empty_message");
      if (text.length > MAX_MESSAGE_CHARS) {
        record("refusal", { actor: "app", project_id: c.project_id, conversation_id: c.id });
        fail("message_too_large");
      }
      if (!state.models.length) fail("no_model");
      const user: LiveMessage = {
        ...answer(c, text, false),
        id: newId(),
        role: "user",
        content: text,
        completion_tokens: 0,
      };
      state.messages.push(user);
      await wait(900); // an answer takes a moment
      const reply = answer(c, text, false);
      state.messages.push(reply);
      return { user, assistant: reply };
    },
    regenerate: async (id) => {
      const c = conversation(id);
      const msgs = state.messages.filter((m) => m.conversation_id === id);
      const last = msgs.at(-1);
      const prompt = [...msgs].reverse().find((m) => m.role === "user");
      if (!last || last.role !== "assistant" || !prompt) fail("nothing_to_regenerate");
      await wait(900);
      const reply = answer(c, prompt!.content, true);
      Object.assign(last!, {
        content: reply.content,
        previous_versions: [...last!.previous_versions, last!.content],
        created_at: reply.created_at,
      });
      return { user: null, assistant: { ...last! } };
    },
    // The preview has no company server, so nothing is ever on it to carry on from.
    continueLocally: async () => fail("company_provider_disabled"),
    providers: async () => ({ local_ready: state.models.length > 0, company_enabled: false }),
    // The preview answers in one go (see `send`), so nothing is ever being written to stop.
    generation: async () => ({ generating: false, message_id: null, phase: null, provider: null, text: null }),
    summary: async () => null,
    stop: async () => fail("not_generating"),
    maskingPreview: async () => ({ applies: false, messages: [], details: [], hidden: 0, sent: 0, counts: {}, password: false }),
    maskingChoice: async () => undefined,
    maskingCopy: async () => undefined,
    maskingRecord: async () => fail("masking_record_not_found"),
    // Checks across many files need the local model and the library: the desktop app only.
    startCheck: async () => fail("no_check_offered"),
    checks: async () => [],
    stopCheck: async () => fail("check_not_found"),
    addAnswer: async () => fail("not_from_documents"),
  },

  // The preview has no key store: linking says it needs the desktop app.
  resources: {
    list: async () => [],
    link: async () => fail("resource_key_missing"),
    unlink: async () => undefined,
    setLimit: async () => fail("resource_not_found"),
    setLanguage: async () => fail("resource_not_found"),
    searchServices: async () => SIM_SEARCH_SERVICES,
    prices: async () => SIM_PRICES,
    checkPrices: async () => SIM_PRICES,
    openPage: async () => false,
  },

  skills: {
    // Voice notes can be added once the speech model is on this computer, as in the backend.
    list: async () => ({
      catalogue: SIM_SKILLS.map((e) =>
        e.id === "voice" ? { ...e, available: simVoiceModel().status === "ready" } : e,
      ),
      installed: state.skills,
    }),
    install: async (id) => {
      const entry = SIM_SKILLS.find((e) => e.id === id) ?? fail("skill_not_found");
      if (entry.included) fail("skill_included");
      if (id === "voice" && simVoiceModel().status !== "ready") fail("skill_needs_voice_model");
      if (state.skills.some((k) => k.id === id)) fail("skill_added");
      const added = { id, installed_at: now(), enabled: true };
      state.skills.push(added);
      record("skill_installed", { actor: "user", payload: { skill_id: id, version: entry.version, own: false } });
      return added;
    },
    setEnabled: async (id, enabled) => {
      const k = state.skills.find((x) => x.id === id) ?? fail("skill_not_found");
      if (id === "network-security" && k.enabled !== enabled)
        record(enabled ? "skill_turned_on" : "skill_turned_off", { actor: "user", payload: { skill_id: id, version: "1.0", own: false } });
      k.enabled = enabled;
      return k;
    },
    remove: async (id) => {
      if (!state.skills.some((x) => x.id === id)) fail("skill_not_found");
      state.skills = state.skills.filter((x) => x.id !== id);
      record("skill_removed", { actor: "user", payload: { skill_id: id, own: false } });
    },
    // The browser preview cannot open files; a skill of your own needs the desktop app.
    chooseFile: async () => null,
    checkFile: async () => fail("invalid_path"),
    installFile: async () => fail("invalid_path"),
  },
  devices: simDevices,
  networkSecurity: {
    state: async () => simNetwork.state(),
    check: async (findingId) => simNetwork.check(findingId),
    seen: async () => simNetwork.seen(),
    explain: async (findingId) => simNetwork.explain(findingId),
    deleteFindings: async () => {
      simNetwork.deleteFindings();
      record("skill_findings_deleted", { actor: "user", payload: { skill_id: "network-security", version: "1.0", own: false } });
    },
    setAdmin: async (on) => simNetwork.setAdmin(on),
    history: async () => simNetwork.history(),
  },
  // Files in a conversation (sim): kept in memory, read after a moment like the backend's queue.
  documents: simDocuments({
    messages: () => state.messages,
    conversation,
    reply: (c, text) => answer(c, text, false),
    newId,
    record,
    fail,
    wait,
    restricted: (conversationId) => conversation(conversationId).classification_effective === "restricted",
  }),
  attachments: {
    list: async (conversationId) => simFiles(conversationId).map((f) => ({ ...f })),
    pick: async (conversationId) => simAddFiles(conversationId, [{ name: "Supply contract.pdf", size: 420_000 }]),
    add: async (conversationId, files) =>
      simAddFiles(
        conversationId,
        files.map((f) => ({ name: String((f as { name?: unknown }).name ?? "File"), size: Number((f as { size?: unknown }).size ?? 0) })),
      ),
    remove: async (conversationId, fileId) => {
      SIM_CHAT_FILES.set(conversationId, simFiles(conversationId).filter((f) => f.id !== fileId));
      record("file_removed", { actor: "user", payload: { file_id: fileId } });
    },
    keep: async (conversationId, fileId) => {
      const file = simFiles(conversationId).find((f) => f.id === fileId) ?? fail("file_not_found");
      file.kept = true;
      return { ...file };
    },
  },
  knowledge: {
    list: async () => [...state.knowledge].reverse().map((d) => ({ ...d, ...simDocLevel(d) })),
    // A browser cannot open the system dialog for the backend, so the preview offers sample files.
    chooseFiles: async () => SIM_FILES.map((f) => `${SIM_FOLDER}/${f}`),
    chooseFolder: async () => SIM_FOLDER,
    addFiles: async (paths, collection) => paths.map((p) => simAdd(p, collection ?? "Added one by one")),
    previewFolder: async (folder) => ({
      name: folder.split("/").at(-1) ?? folder,
      path: folder,
      files: SIM_FILES.map((f) => ({
        name: f,
        size_bytes: 40_000 + f.length * 1_000,
        kind: kindOf(f),
        problem: unreadableReason(f),
        already: state.knowledge.some((d) => d.name === f && d.origin === folder),
      })),
    }),
    addFolder: async (folder) => SIM_FILES.map((f) => simAdd(`${folder}/${f}`, folder.split("/").at(-1) ?? folder)),
    retry: async (id) => state.knowledge.find((d) => d.id === id) ?? fail("document_not_found"),
    remove: async (id) => {
      const doc = state.knowledge.find((d) => d.id === id) ?? fail("document_not_found");
      state.knowledge = state.knowledge.filter((d) => d !== doc);
      state.saved.delete(doc.id);
      for (const m of state.messages) if (m.saved_doc_id === doc.id) m.saved_doc_id = null;
      record("knowledge_removed", { actor: "user", payload: { kind: doc.kind } });
    },
    pathOf: (file) => ("name" in file && typeof file.name === "string" ? file.name : ""),
    progress: async () => {
      const count = (status: string) => state.knowledge.filter((d) => d.status === status).length;
      return {
        total: state.knowledge.length,
        waiting: count("waiting"),
        reading: count("reading"),
        ready: count("ready"),
        summarised: 0,
        read_in_full: state.knowledge.filter((d) => d.read_in_full).length,
        failed: count("failed"),
      };
    },
    collections: async () => simCollections(),
    // The preview has no search model; meaning search needs the desktop app.
    searchModel: async () => ({ state: "not_installed" as const, received_bytes: 0, total_bytes: 123_549_550, model: "granite-embedding-97m-multilingual-r2-q8" }),
    downloadSearchModel: async () => fail("search_model_unavailable"),
    setAutoUse: async (name, autoUse) => {
      if (autoUse) state.offCollections.delete(name);
      else state.offCollections.add(name);
      return simCollections();
    },
    // Finding private details needs the desktop app.
    privateDetails: async (id) => ({ doc_id: id, total: 0, finds: [] }),
    correctDetail: async () => fail("private_details_unavailable"),
    setLinkedDocument: async () => fail("private_details_unavailable"),
    levels: async () => ({
      levels: SIM_LEVELS.map((level) => ({
        level,
        label: level.replace("_", " ").toUpperCase(),
        words: "",
        choosable: simChoosable(level),
        why_not: simChoosable(level) ? null : "Private details are found in the desktop app only.",
      })),
      lowest: null,
    }),
    setCollectionLevel: async (name, level, confirmed, removeOwn = []) => {
      if (!simChoosable(level)) fail("level_not_allowed");
      const before = state.collectionLevels.get(name) ?? "secret";
      if ((simRank(level) < simRank(before) || removeOwn.length) && !confirmed) fail("confirmation_required");
      state.collectionLevels.set(name, level);
      for (const id of removeOwn) state.docLevels.delete(id);
      // R15: levels and a count, no names.
      if (level !== before)
        record("knowledge_level_changed", {
          actor: "user",
          payload: { scope: "collection", from: before, to: level, documents: state.knowledge.filter((x) => x.collection === name).length, by: "user" },
        });
      return simCollections();
    },
    setDocLevel: async (id, level, confirmed) => {
      const doc = state.knowledge.find((d) => d.id === id) ?? fail("document_not_found");
      const collection = state.collectionLevels.get(doc.collection) ?? "secret";
      if (level && !simChoosable(level)) fail("level_not_allowed");
      if (level && simRank(level) < simRank(collection)) fail("below_collection");
      const before = simDocLevel(doc).level;
      const after = level && simRank(level) > simRank(collection) ? level : collection;
      if (simRank(after) < simRank(before) && !confirmed) fail("confirmation_required");
      if (level) state.docLevels.set(id, level);
      else state.docLevels.delete(id);
      if (after !== before)
        record("knowledge_level_changed", { actor: "user", payload: { scope: "document", from: before, to: after, documents: 1, by: "user" } });
      return { ...doc, ...simDocLevel(doc) };
    },
    savedDraft: async (conversationId, messageId) => simSavedDraft(conversationId, messageId),
    save: async (input) => {
      const c = conversation(input.conversation_id);
      const before = simSavedOf(c.id, input.message_id);
      const keep = new Set(input.keep);
      const answers = simAnswers(c.id).filter((a) => keep.has(a.message_id));
      const summary = input.message_id ? null : (input.summary ?? null);
      if (!summary && !answers.length) fail("nothing_to_save");
      const at = now();
      let doc = before ? state.knowledge.find((d) => d.id === before.doc_id) : undefined;
      if (!doc) {
        doc = {
          id: newId(),
          name: input.title,
          kind: SIM_SAVED_KIND,
          size_bytes: 0,
          pages: null,
          collection: SIM_SAVED_COLLECTION,
          origin: "",
          added_at: at,
          status: "ready",
          problem: null,
        };
        state.knowledge.push(doc);
      }
      const text = [simSummaryText(summary), ...answers.map((a) => `${a.question}\n${a.answer}`)].join("\n\n");
      Object.assign(doc, { name: input.title, size_bytes: text.length, doc_date: at, file_date: at });
      const result: LiveSavedResult = {
        doc_id: doc.id,
        kind: input.message_id ? "answer" : "conversation",
        title: input.title,
        saved_at: before?.saved_at ?? at,
        updated_at: at,
        conversation_id: c.id,
        conversation_deleted: false,
        conversation_title: c.title,
        message_id: input.message_id ?? null,
        project_id: c.project_id,
        project_name: state.projects.find((p) => p.id === c.project_id)?.name ?? "",
        summary,
        summary_by: summary ? (input.summary_by ?? (input.summary_edited ? "person" : "aios")) : "none",
        edited: Boolean(summary) && input.summary_edited,
        answers,
        sources: [],
        covers: simDone(c.id).length,
      };
      state.saved.set(doc.id, result);
      doc.saved = {
        kind: result.kind,
        project_id: c.project_id,
        project_name: result.project_name,
        conversation_id: c.id,
        conversation_title: c.title,
        message_id: result.message_id,
        conversation_deleted: false,
        covers: result.covers,
      };
      if (input.message_id) {
        const m = state.messages.find((x) => x.id === input.message_id);
        if (m) m.saved_doc_id = doc.id;
      }
      record("knowledge_saved", {
        actor: "user",
        conversation_id: c.id,
        payload: { doc_id: doc.id, kind: result.kind, update: Boolean(before), answers: answers.length, sources: 0 },
      });
      return result;
    },
    saved: async (docId) => {
      const r = state.saved.get(docId) ?? fail("saved_result_not_found");
      return { ...r, conversation_deleted: !state.conversations.some((c) => c.id === r.conversation_id) };
    },
    editSaved: async (docId, patch) => {
      const r = state.saved.get(docId) ?? fail("saved_result_not_found");
      if (patch.title) r.title = patch.title;
      if (patch.summary && r.kind === "conversation") {
        r.summary = patch.summary;
        r.edited = true;
        if (r.summary_by === "none") r.summary_by = "person";
      }
      r.updated_at = now();
      const doc = state.knowledge.find((d) => d.id === docId);
      if (doc) doc.name = r.title;
      record("knowledge_saved_edited", { actor: "user", payload: { doc_id: docId } });
      return { ...r };
    },
    savedLinks: async () => 0, // the preview's saved results name no documents
  },

  search: {
    query: async (q, workspaceId) => {
      const needle = q.trim().toLowerCase();
      if (needle.length < 2) return [];
      const inWorkspace = (conversationId: string) => {
        if (!workspaceId) return true;
        const c = state.conversations.find((x) => x.id === conversationId);
        return state.projects.some((p) => p.id === c?.project_id && p.workspace_id === workspaceId);
      };
      return state.messages
        .filter((m) => m.content.toLowerCase().includes(needle) && inWorkspace(m.conversation_id))
        .map((m) => {
          const c = state.conversations.find((x) => x.id === m.conversation_id);
          const at = m.content.toLowerCase().indexOf(needle);
          return {
            message_id: m.id,
            conversation_id: m.conversation_id,
            project_id: c?.project_id ?? "",
            snippet: m.content.slice(Math.max(0, at - 60), at + needle.length + 80),
            created_at: m.created_at,
            role: m.role,
          };
        })
        .reverse();
    },
  },

  evidence: {
    list: async (projectId) =>
      state.events.filter((e) => !projectId || e.project_id === projectId).map((e) => ({ ...e })),
    status: async () => ({ writer: "ok", pending: 0 }),
    checkpoints: async () => SEED_CHECKPOINTS.map((c) => ({ ...c })),
    stream: async () => ({
      stream_id: SEED_STREAM.stream_id,
      device_id: SEED_STREAM.device_id,
      epoch: SEED_STREAM.epoch,
      signer_key_id: SEED_STREAM.signer_key_id,
      prior_tip_hash: SEED_STREAM.prior_tip_hash ?? null,
      created_at: SEED_STREAM.created_at,
    }),
    export: async (input) => {
      await wait(1600);
      const seqs = state.events
        .filter((e) => input.scope !== "project" || e.project_id === input.project_id)
        .map((e) => e.seq ?? 0);
      return {
        file_name: "AIOS activity record.zip",
        path: "Documents\\AIOS activity record.zip",
        size_bytes: 24_576,
        stream_id: SEED_STREAM.stream_id,
        epoch_range: [1, 1],
        first_seq: Math.min(...seqs, 1),
        last_seq: Math.max(...seqs, 1),
        expected_tip: "4c1f6a9e2b7d3e8f0a5c6b1d9e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f",
        signer_key_ids: [SEED_STREAM.signer_key_id],
        checkpoint_ids: [],
        custody: "self-custodied Local, no anchor",
        exported_at: now(),
        scope: input.scope,
      };
    },
  },

  models: {
    catalogue: async () => ({
      version: CATALOGUE_VERSION,
      signed: false,
      entries: SIM_CATALOGUE.map(toCatalogueEntry),
    }),
    installed: async () => state.models.map((m) => ({ ...m })),
    chooseFile: async () => null,
    importFile: async () => fail("file_not_readable"),
    packageFiles: async () => [],
    installPackageFile: async () => fail("package_file_not_found"),
    download: async (entryId) => {
      const entry = SIM_CATALOGUE.find((e) => e.entry_id === entryId) ?? fail("catalogue_entry_not_found");
      if (state.models.some((m) => m.id === entryId)) fail("model_installed");
      state.downloads.set(entryId, {
        entry_id: entryId,
        status: "downloading",
        received_bytes: 0,
        total_bytes: entry.size_bytes,
        speed_bps: 105_000_000,
        error: null,
        started_at: now(),
      });
      runDownload(entryId);
    },
    downloads: async () => {
      const list = [...state.downloads.values()].map((d) => ({ ...d }));
      for (const [id, d] of state.downloads) if (d.status === "done") state.downloads.delete(id);
      return list;
    },
    pauseDownload: async (entryId) => {
      const d = state.downloads.get(entryId) ?? fail("download_not_found");
      Object.assign(d, { status: "paused", speed_bps: 0 });
      return { ...d };
    },
    resumeDownload: async (entryId) => {
      const d = state.downloads.get(entryId) ?? fail("download_not_found");
      Object.assign(d, { status: "downloading", speed_bps: 105_000_000, error: null });
      runDownload(entryId);
      return { ...d };
    },
    cancelDownload: async (entryId) => {
      state.downloads.delete(entryId);
    },
    remove: async (id) => {
      const m = state.models.find((x) => x.id === id) ?? fail("model_not_found");
      state.models = state.models.filter((x) => x.id !== id);
      if (state.settings.default_model_id === id) state.settings.default_model_id = state.models[0]?.id ?? null;
      record("model_deleted", { actor: "user", payload: { model_id: m.id, model_digest: m.artifact_digest } });
    },
    hardware: async () => ({
      ...SIM_HARDWARE,
      gpu: SIM_HARDWARE.gpu ?? null,
      recommended_entry_id: SIM_HARDWARE.recommended_entry_id ?? null,
      checked_at: now(),
      benchmark: SIM_HARDWARE.benchmark ?? null,
    }),
    engine: async () => ({
      state: state.models.length ? "not_started" : "no_model",
      installed: state.models.length,
      build: null,
      loaded_model_id: null,
    }),
    startEngine: async (modelId) => ({
      state: "ready",
      installed: state.models.length,
      build: "vulkan",
      loaded_model_id: modelId,
    }),
    benchmark: async () => {
      await wait(2600);
      const run = {
        model_id: state.settings.default_model_id ?? "",
        engine: "vulkan" as const,
        tokens_per_second: 36 + Math.random(),
        time_to_first_token_ms: 450,
        run_at: now(),
      };
      SIM_HARDWARE.benchmark = run;
      return run;
    },
  },

  /** Voice in the browser preview: the real microphone, made-up words (no speech engine here). */
  voice: {
    status: async () => ({ state: "ready", build: "cpu", model: simVoiceModel() }),
    downloadModel: async () => {
      if (simVoice.modelAt === null) simVoice.modelAt = Date.now();
      return { state: "ready", build: "cpu", model: simVoiceModel() };
    },
    start: async () => {
      await wait(400);
      simVoice.bytes = 0;
      return { session_id: "5e".repeat(16) };
    },
    audio: async (_id, pcm) => {
      simVoice.bytes += pcm.byteLength;
      return { text: simVoiceText(), pending: false };
    },
    finish: async () => {
      await wait(600);
      return { text: simVoiceText() };
    },
    cancel: async () => undefined,
    // A recording "becomes text" as fast as it is sent: one sample sentence per 30 s part.
    recordingStart: async (seconds) => {
      await wait(300);
      simRecording.total = seconds;
      simRecording.received = 0;
      simRecording.state = "working";
      return simRecordingNow();
    },
    recordingAudio: async (_id, pcm) => {
      simRecording.received += pcm.byteLength / 32_000;
      return simRecordingNow();
    },
    recordingEnd: async () => {
      simRecording.state = "done";
      return simRecordingNow();
    },
    recordingProgress: async () => simRecordingNow(),
    recordingStop: async () => {
      simRecording.state = "stopped";
      return simRecordingNow();
    },
    recordingTake: async () => ({ text: simRecordingNow().text }),
    recordingDiscard: async () => undefined,
  },

  /**
   * Pictures in the browser preview (R-7): no GPU server here, so a picture "takes" about 5 s and
   * is a small sample image. Videos are not simulated (the preview has no sample video).
   */
  media: {
    status: async () => ({
      available: true,
      reason: null,
      models: [
        { id: "flux-schnell", kind: "image" as const },
        { id: "sdxl-lightning", kind: "image" as const },
      ],
    }),
    list: async (projectId) => {
      project(projectId);
      return simMedia.filter((m) => m.project_id === projectId).map(simMediaNow);
    },
    create: async (projectId, input) => {
      const p = project(projectId);
      if (input.kind !== "image") fail("unknown_model");
      if (!p.company_ai_enabled && !input.confirmed) fail("confirmation_required");
      const item: LiveMediaItem = {
        id: newId(),
        project_id: projectId,
        kind: "image",
        model: input.model,
        prompt: input.prompt,
        negative_prompt: input.negative_prompt ?? null,
        width: input.width,
        height: input.height,
        frames: null,
        seed: input.seed ?? Math.floor(Math.random() * 4294967295),
        status: "queued",
        progress: 0,
        position: 0,
        error_code: null,
        mime: null,
        size_bytes: null,
        created_at: now(),
        finished_at: null,
      };
      simMedia.unshift(item);
      record("media_requested", {
        project_id: projectId,
        payload: { kind: "image", model: input.model, width: input.width, height: input.height },
      });
      return { ...item };
    },
    get: async (id) => simMediaNow(simMediaItem(id)),
    content: async (id) => {
      const item = simMediaNow(simMediaItem(id));
      if (item.status !== "done") fail("media_not_ready");
      return { id, mime: "image/png" as const, data_base64: SIM_PICTURE };
    },
    cancel: async (id) => {
      const item = simMediaItem(id);
      if (item.status === "queued" || item.status === "running")
        Object.assign(item, { status: "cancelled", finished_at: now() });
      return { ...item };
    },
    save: async (id) => {
      simMediaItem(id);
      return { path: `C:\\Users\\you\\Documents\\aios-picture-${id.slice(0, 8)}.png`, size_bytes: 68 };
    },
    remove: async (id) => {
      const at = simMedia.findIndex((m) => m.id === id);
      if (at >= 0) simMedia.splice(at, 1);
      record("media_deleted", { payload: { kind: "image" } });
    },
  },
};
