/**
 * The window.aios bridge: the renderer's only door to the system.
 * Main validates every call against these schemas before it reaches the backend.
 * Add a feature here first, then in main (ipc/) and preload, then in the UI.
 *
 * Shapes mirror the backend schemas (contracts/local-api/openapi.json). Times are ISO 8601 strings.
 */
import { z } from "zod";

/* ------------------------------------------------------------------ system */
const ComponentState = z.enum(["not_started", "starting", "ok", "degraded", "failed"]);

/** Engine builds (build/targets.json): CPU everywhere; the GPU build is Vulkan, or Metal on macOS. */
export const EngineBuild = z.enum(["cpu", "vulkan", "metal"]);
export type EngineBuild = z.infer<typeof EngineBuild>;

export const Health = z.object({
  backend: z.string(),
  database: z.enum(["ok", "locked", "error"]),
  engine: ComponentState,
  /** Build of the starting or running engine. */
  engine_build: EngineBuild.nullable(),
  /** Model file of the starting or running engine. */
  engine_model: z.string().nullable(),
  /** The GPU build failed this session; the engine runs on the CPU build (tell the user). */
  engine_cpu_fallback: z.boolean(),
  /** Unloaded after the idle period; the next message starts it again. */
  engine_idle_unloaded: z.boolean(),
  evidence_writer: ComponentState,
  version: z.string(),
});
export type Health = z.infer<typeof Health>;

/** Backend, engine, evidence writer and Company AI in one call (sidebar dots, Settings > Health). */
export const SystemStatus = z.object({
  backend: z.string(),
  database: z.string(),
  version: z.string(),
  engine: z.object({
    state: z.string(),
    build: EngineBuild.nullable(),
    loaded_model_id: z.string().nullable(),
  }),
  writer: z.object({
    state: z.enum(["ok", "unavailable"]),
    pending: z.number().int(),
    /** When events that had to wait were all recorded ("Activity recording has caught up"). */
    caught_up_at: z.string().nullable().optional(),
  }),
  company: z.object({
    enabled: z.boolean(),
    reachable: z.boolean(),
    base_url: z.string().nullable(),
    model_name: z.string().nullable(),
  }),
  generating_conversation_id: z.string().nullable(),
});
export type SystemStatus = z.infer<typeof SystemStatus>;

/** Build facts for Settings > About and Data. */
export const SystemInfo = z.object({
  app_version: z.string(),
  profile: z.enum(["desktop", "dev", "test"]),
  schema_version: z.number().int(),
  data_paths: z.object({
    root: z.string(),
    chats_db: z.string(),
    recovery_package: z.string(),
    models: z.string(),
    logs: z.string().nullable(),
    backups: z.string(),
  }),
  licences: z.array(z.object({ name: z.string(), role: z.string(), licence: z.string() })),
});
export type SystemInfo = z.infer<typeof SystemInfo>;

/** A zip of the log folder, written where the user chose (Settings > Health). */
export const SupportBundle = z.object({
  file_name: z.string(),
  path: z.string(),
  size_bytes: z.number().int(),
  file_count: z.number().int(),
  created_at: z.string(),
});
export type SupportBundle = z.infer<typeof SupportBundle>;

/**
 * A link from a model answer the user clicked (M-20). Web links only, no credentials; Electron main
 * still asks the user to confirm in its own dialog before anything opens.
 */
export const ExternalLink = z
  .string()
  .max(2048)
  // http(s), a host with no user or password part, optional port, then a path, query or fragment.
  .regex(/^https?:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?(?:[/?#][^\s]*)?$/, "not_a_web_link");

/** Ids sent from the renderer: checked before they are put into a URL path. */
export const Id = z.string().regex(/^[A-Za-z0-9._-]{1,64}$/);

/** A cloud model's name as its provider writes it ("claude-opus-5-5", "perplexity/sonar"). */
export const ModelName = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,99}$/);

/** A file or folder the user picked in a system dialog. */
export const PickedFile = z.object({ path: z.string(), file_name: z.string(), size_bytes: z.number().int() });
export type PickedFile = z.infer<typeof PickedFile>;

/* ------------------------------------------------------------------ setup */
export const SetupStatus = z.object({
  first_run_complete: z.boolean(),
  store_created: z.boolean(),
  stream_id: z.string().nullable(),
  signing_key_id: z.string().nullable(),
  package_id: z.string().nullable(),
  default_project_id: z.string().nullable(),
  completed_at: z.string().nullable(),
  last_restore_at: z.string().nullable(),
  recovery_package_present: z.boolean(),
  /** Backup (decision D3): the chosen folder, and when the last backup was made and its size. */
  backup_location: z.string().nullable().optional(),
  last_backup_at: z.string().nullable().optional(),
  last_backup_size: z.number().int().nullable().optional(),
  /** When the current recovery key was shown (first run, or a new key: decision D4). */
  recovery_key_issued_at: z.string().nullable().optional(),
});
export type SetupStatus = z.infer<typeof SetupStatus>;

/** `recovery_key` is in this reply exactly once; nothing keeps it. */
export const StoreCreated = z.object({
  recovery_key: z.string(),
  package_id: z.string(),
  stream_id: z.string(),
  signing_key_id: z.string(),
});
export type StoreCreated = z.infer<typeof StoreCreated>;

export const Completed = z.object({ default_project_id: z.string() });
export type Completed = z.infer<typeof Completed>;

export const RestoreInput = z.object({
  backup_path: z.string().min(1).max(1024),
  recovery_key: z.string().min(1).max(100),
  /** Required (true) by the backend when a finished installation would be replaced. */
  confirmed: z.boolean().optional(),
});
export type RestoreInput = z.infer<typeof RestoreInput>;

export const Restored = z.object({
  stream_id: z.string(),
  /** The evidence epoch the restore started. */
  epoch: z.number().int().nullable().optional(),
});
export type Restored = z.infer<typeof Restored>;

/** Why a document stays on this computer: a password or key, or health details, was found in it,
 * or the person keeps it here (Document masking specs F6, F7). */
export const StaysReason = z.enum(["password", "health", "kept"]);
export type StaysReason = z.infer<typeof StaysReason>;

export const KnowledgePrivate = z.object({
  checked: z.boolean(),
  counts: z.record(z.string(), z.number().int()),
  /** Empty: nothing holds it back. */
  stays: z.array(StaysReason),
  /** What was found that holds a document back, also when the person released it. */
  held: z.array(StaysReason),
  released: z.boolean(),
  kept: z.boolean(),
});
export type KnowledgePrivate = z.infer<typeof KnowledgePrivate>;

/** Security levels of My secure knowledge (Security levels spec v1.0, B2), strictest first.
 * Never mixed with a project's class, where `restricted` is the strictest. */
export const SecurityLevel = z.enum(["top_secret", "secret", "confidential", "restricted", "general_release"]);
export type SecurityLevel = z.infer<typeof SecurityLevel>;

/** The five levels as the picker shows them (F1, F13, C19), and the organisation's lowest level (R14). */
export const SecurityLevels = z.object({
  levels: z.array(
    z.object({
      level: SecurityLevel,
      label: z.string(),
      words: z.string(),
      choosable: z.boolean(),
      why_not: z.string().nullable().optional(),
    }),
  ),
  lowest: SecurityLevel.nullable().optional(),
});
export type SecurityLevels = z.infer<typeof SecurityLevels>;

/** One document in My secure knowledge: an encrypted copy in chats.db; the original is never changed. */
export const KnowledgeDoc = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.string(),
  size_bytes: z.number().int(),
  pages: z.number().int().nullable().optional(),
  collection: z.string(),
  origin: z.string(),
  added_at: z.string(),
  /** waiting and reading: the background queue has not finished with it yet. */
  status: z.enum(["waiting", "reading", "ready", "failed"]),
  /** The stage shown beside the file (F10). */
  stage: z.enum(["waiting", "reading", "ready", "summarised", "read_in_full", "failed"]).optional(),
  problem: z.string().nullable().optional(),
  /** The catalogue: the original file's date, the document's own date and the version in its name. */
  file_date: z.string().nullable().optional(),
  doc_date: z.string().nullable().optional(),
  version: z.string().nullable().optional(),
  /** The local model reads each document once, part by part, in the background. */
  read_in_full: z.boolean().optional(),
  parts_read: z.number().int().optional(),
  parts: z.number().int().optional(),
  /** A saved conversation or answer (v1.1 F20): where it came from. */
  saved: z
    .object({
      kind: z.enum(["conversation", "answer"]),
      project_id: z.string().nullable().optional(),
      project_name: z.string(),
      conversation_id: z.string().nullable().optional(),
      conversation_title: z.string(),
      message_id: z.string().nullable().optional(),
      conversation_deleted: z.boolean(),
      covers: z.number().int(),
    })
    .nullable()
    .optional(),
  /** Its private details, counted by kind, and whether it may go to a linked model. */
  private: KnowledgePrivate.nullable().optional(),
  /** Security levels (F5, R3): the level that counts, and its own level when it was raised above
   * its collection (null: Same as the collection). */
  level: SecurityLevel.optional(),
  own_level: SecurityLevel.nullable().optional(),
});
export type KnowledgeDoc = z.infer<typeof KnowledgeDoc>;

/** One private detail of a document, with the words around the place it first stands (F4). */
export const KnowledgeFind = z.object({
  value: z.string(),
  kind: z.string(),
  times: z.number().int(),
  hidden: z.boolean(),
  by: z.enum(["aios", "person"]),
  /** A password or key, or what the organisation fixed: always hidden. */
  locked: z.boolean(),
  place: z.string(),
  before: z.string(),
  after: z.string(),
});
export type KnowledgeFind = z.infer<typeof KnowledgeFind>;

export const KnowledgeDetails = z.object({
  doc_id: z.string(),
  total: z.number().int(),
  finds: z.array(KnowledgeFind),
});
export type KnowledgeDetails = z.infer<typeof KnowledgeDetails>;

/** What adding a folder would copy, shown before anything is added. */
export const FolderPreview = z.object({
  name: z.string(),
  path: z.string(),
  files: z.array(
    z.object({
      name: z.string(),
      size_bytes: z.number().int(),
      kind: z.string(),
      problem: z.string().nullable(),
      already: z.boolean(),
    }),
  ),
});
export type FolderPreview = z.infer<typeof FolderPreview>;

/** Absolute paths of files to add (from the file dialog, or dropped on the page). */
export const KnowledgePaths = z.array(z.string().min(1).max(1024)).min(1).max(10_000);
/** The collection dropped loose files go into; folders are named after themselves. */
export const KnowledgeCollection = z.string().min(1).max(260).optional();
/** Documents chosen for one question. */
export const KnowledgeIds = z.array(z.string().min(1).max(64)).max(50).optional();

/** A collection of My secure knowledge and whether Auto may use it (R11). */
export const KnowledgeCollectionInfo = z.object({
  name: z.string(),
  documents: z.number().int(),
  ready: z.number().int(),
  auto_use: z.boolean(),
  summary: z.string().nullable().optional(),
  /** Of its ready documents: those that stay here, and those not checked yet. */
  stay_here: z.number().int().optional(),
  checking: z.number().int().optional(),
  /** Security levels (F1, F13): the level that counts, the one the person gave it, and whether
   * the organisation's lowest level holds it above that. */
  level: SecurityLevel.optional(),
  own_level: SecurityLevel.optional(),
  set_by_organisation: z.boolean().optional(),
});
export type KnowledgeCollectionInfo = z.infer<typeof KnowledgeCollectionInfo>;

/** One bar for the whole library (F10): how many files are at each stage. */
export const LibraryProgress = z.object({
  total: z.number().int(),
  waiting: z.number().int(),
  reading: z.number().int(),
  ready: z.number().int(),
  summarised: z.number().int(),
  read_in_full: z.number().int(),
  failed: z.number().int(),
});
export type LibraryProgress = z.infer<typeof LibraryProgress>;

/** Save to my knowledge (My secure knowledge v1.1): the summary under its four headings (F15). */
const SummaryField = z.string().max(4_000);
export const SavedSummary = z.object({
  asked: SummaryField,
  concluded: SummaryField,
  decided: SummaryField,
  still_open: SummaryField,
});
export type SavedSummary = z.infer<typeof SavedSummary>;

/** An answer of the conversation with its question, kept in full when ticked (F16). */
export const SavedAnswer = z.object({
  message_id: z.string(),
  question: z.string(),
  answer: z.string(),
  kept: z.boolean().optional(),
});
export type SavedAnswer = z.infer<typeof SavedAnswer>;

/** A source of the result (F17, F18): a library document (linked, never copied) or a web page (its
 * title and address only). ``key`` names it in a save. */
export const SavedSource = z.object({
  key: z.string(),
  kind: z.enum(["document", "web"]),
  name: z.string(),
  doc_id: z.string().nullable().optional(),
  places: z.array(z.string()).optional(),
  passages: z.number().int().optional(),
  url: z.string().nullable().optional(),
  service: z.string().nullable().optional(),
  date: z.string().nullable().optional(),
  words: z.string().nullable().optional(),
  ticked: z.boolean().optional(),
  link_only: z.boolean().optional(),
  /** The document was removed from the library later (C16). */
  removed: z.boolean().optional(),
  /** C17: a newer version is in the library (its name); the link stays on the one used. */
  newer_version: z.string().nullable().optional(),
});
export type SavedSource = z.infer<typeof SavedSource>;

/** What the save window shows (F14). Nothing is stored until Save (R14). */
export const SavedDraft = z.object({
  kind: z.enum(["conversation", "answer"]),
  conversation_id: z.string(),
  message_id: z.string().nullable().optional(),
  title: z.string(),
  summary: SavedSummary.nullable().optional(),
  /** written (local AI), kept (the earlier save), no_result (C13), no_local_ai (C15), busy, failed, none (an answer). */
  summary_state: z.enum(["written", "kept", "no_result", "no_local_ai", "busy", "failed", "none"]),
  /** Figures, dates and names in the summary that the conversation does not hold (R15). */
  flagged: z.array(z.string()),
  answers: z.array(SavedAnswer),
  sources: z.array(SavedSource),
  messages: z.number().int(),
  project_name: z.string().optional(),
  saved: z.object({ doc_id: z.string(), at: z.string(), newer: z.number().int() }).nullable().optional(),
  /** Security levels C13, F11: the level the result gets, said before it is saved. */
  level: SecurityLevel.optional(),
});
export type SavedDraft = z.infer<typeof SavedDraft>;

/** Save or Update (B21): what the person kept in the window. */
export const SavedInput = z
  .object({
    conversation_id: z.string().min(1).max(36),
    message_id: z.string().min(1).max(36).nullable().optional(),
    title: z.string().min(1).max(200),
    summary: SavedSummary.nullable().optional(),
    summary_edited: z.boolean(),
    summary_by: z.enum(["aios", "person"]).nullable().optional(),
    keep: z.array(z.string().min(1).max(36)).max(2_000),
    sources: z.array(z.string().min(1).max(2_100)).max(2_000),
  })
  .strict();
export type SavedInput = z.infer<typeof SavedInput>;

/** Edit a saved result in the library (F24). */
export const SavedPatch = z.object({ title: z.string().min(1).max(200), summary: SavedSummary }).partial().strict();
export type SavedPatch = z.infer<typeof SavedPatch>;

/** A saved result (B14): where it came from, what it says and what it was based on. */
export const SavedResult = z.object({
  doc_id: z.string(),
  kind: z.enum(["conversation", "answer"]),
  title: z.string(),
  saved_at: z.string(),
  updated_at: z.string(),
  conversation_id: z.string().nullable(),
  /** C18: the saved result stays when the conversation is deleted; the link back does not. */
  conversation_deleted: z.boolean(),
  conversation_title: z.string(),
  message_id: z.string().nullable(),
  project_id: z.string().nullable(),
  project_name: z.string(),
  summary: SavedSummary.nullable(),
  summary_by: z.enum(["aios", "person", "none"]),
  edited: z.boolean(),
  answers: z.array(SavedAnswer),
  sources: z.array(SavedSource),
  covers: z.number().int(),
  /** Security levels R9, F11: the level the saved result has. */
  level: SecurityLevel.optional(),
});
export type SavedResult = z.infer<typeof SavedResult>;

/** The search model of the meaning index (B5): pinned files, downloaded on request (R10). */
export const SearchModel = z.object({
  state: z.enum(["installed", "downloading", "failed", "not_installed"]),
  received_bytes: z.number().int(),
  total_bytes: z.number().int(),
  error: z.string().nullable().optional(),
  model: z.string(),
  indexed: z.number().int().optional(),
  passages: z.number().int().optional(),
});
export type SearchModel = z.infer<typeof SearchModel>;

/** The better names model of prompt masking: pinned files, downloaded on request (D7). */
export const NamesModel = SearchModel.omit({ indexed: true, passages: true });
export type NamesModel = z.infer<typeof NamesModel>;

/** A skill: an instruction the AI on this computer follows while it is on. */
export const SkillEntry = z.object({
  id: z.string(),
  name: z.string(),
  line: z.string(),
  detail: z.string(),
  category: z.enum(["Writing", "Documents", "Numbers", "Voice", "Languages", "Images", "Security"]),
  publisher: z.string(),
  licence: z.string(),
  open_source: z.boolean(),
  size_bytes: z.number().int(),
  version: z.string(),
  uses: z.array(z.string()),
  example: z.string(),
  included: z.boolean().optional(),
  own: z.boolean().optional(),
  /** False: listed, but it cannot be added in this build yet. */
  available: z.boolean().optional(),
  /** A skill with a screen of its own (Network security): ships inside AIOS, nothing to download. */
  bundled: z.boolean().optional(),
  page: z.string().nullish(),
  example_label: z.string().nullish(),
  never: z.array(z.string()).optional(),
  keeps: z.string().nullish(),
  removal: z.string().nullish(),
});
export type SkillEntry = z.infer<typeof SkillEntry>;
export const InstalledSkill = z.object({ id: z.string(), installed_at: z.string(), enabled: z.boolean() });
export type InstalledSkill = z.infer<typeof InstalledSkill>;
export const Skills = z.object({ catalogue: z.array(SkillEntry), installed: z.array(InstalledSkill) });
export type Skills = z.infer<typeof Skills>;
/** What a .aios-skill file holds, shown before it is added. */
export const SkillFileCheck = z.object({ entry: SkillEntry, file_name: z.string(), already_added: z.boolean() });
export type SkillFileCheck = z.infer<typeof SkillFileCheck>;

/*
 * Network security (services/backend/aios_backend/apps/network_security/schemas.py). The backend
 * sends what was read and which rule made each finding; the UI writes every sentence.
 */
const NetworkPart = z.enum(["connected", "listening", "firewall", "sharing", "logs"]);
const NetworkPublisher = z.object({
  status: z.enum(["named", "none", "invalid", "unknown"]),
  name: z.string().nullish(),
});
const NetworkProgram = z.object({
  key: z.string(),
  name: z.string(),
  path: z.string().nullable(),
  services: z.array(z.string()).optional(),
  publisher: NetworkPublisher,
  own: z.boolean().optional(),
  first_seen: z.string().nullish(),
});
const NetworkRemote = z.object({
  address: z.string(),
  port: z.number().int(),
  place: z.enum(["internet", "local_network"]),
});
const NetworkAccess = z.object({ who: z.string(), sid: z.string(), rights: z.enum(["read", "change", "full"]) });
const NetworkShare = z.object({
  name: z.string(),
  path: z.string().nullable(),
  share_access: z.array(NetworkAccess).nullable(),
  file_access: z.array(NetworkAccess).nullable(),
});
const FirewallKind = z.enum(["domain", "private", "public"]);
export const NetworkSnapshot = z.object({
  checked_at: z.string(),
  connected: z.array(
    z.object({ program: NetworkProgram, remotes: z.array(NetworkRemote), more_remotes: z.number().int().optional() }),
  ),
  listening: z.array(
    z.object({ program: NetworkProgram, port: z.number().int(), scope: z.enum(["this_computer", "network"]) }),
  ),
  firewall: z
    .object({
      profiles: z.array(z.object({ kind: FirewallKind, on: z.boolean().nullable() })),
      others: z.array(z.string()).nullable(),
    })
    .nullable(),
  shares: z.array(NetworkShare).nullable(),
  unchecked: z.array(
    z.object({
      part: NetworkPart,
      reason: z.enum(["needs_administrator", "access_denied", "not_this_os", "timeout", "failed", "not_on", "overwritten"]),
      item: z.string().nullish(),
    }),
  ),
});
export type NetworkSnapshot = z.infer<typeof NetworkSnapshot>;
const NetworkPlace = z.enum(["internet", "local_network"]);
const NetworkBurst = z.object({
  source: z.string().nullable(),
  place: NetworkPlace.nullable(),
  workstation: z.string().nullish(),
  count: z.number().int(),
  started_at: z.string(),
  ended_at: z.string(),
  minutes: z.number().int(),
  logon_types: z.array(z.number().int()).optional(),
  unknown_accounts: z.number().int().optional(),
});
const NetworkSource = z.enum(["sign_ins", "activity_log"]);
/** The folders watched for bursts of file changes (version 2, F9). */
const NetworkFolder = z.enum(["desktop", "documents", "pictures"]);
/** A folder_burst finding: one program's busiest stretch of file changes. Counts only, no file names. */
const NetworkFileBurst = z.object({
  program_name: z.string(),
  program_path: z.string().nullable(),
  folders: z.array(NetworkFolder),
  made: z.number().int(),
  deleted: z.number().int(),
  count: z.number().int(),
  started_at: z.string(),
  ended_at: z.string(),
  minutes: z.number().int(),
});
/** A known_pattern finding: the community rule (shown with its author) and what it matched first. */
const NetworkPattern = z.object({
  rule_id: z.string(),
  title: z.string(),
  author: z.string(),
  url: z.string(),
  level: z.string().nullish(),
  group: z.enum(["remote_access", "file_sharing", "tor", "mining", "windows_tool", "odd_folder", "remote_desktop"]),
  program_name: z.string(),
  program_path: z.string().nullable(),
  site: z.string().nullish(),
  address: z.string().nullish(),
  port: z.number().int().nullish(),
  count: z.number().int().optional(),
});
/** Administrator mode (version 2): one approval for a few listed Windows changes. */
export const NetworkAdmin = z.object({
  on: z.boolean(),
  since: z.string().nullish(),
  sources: z.partialRecord(NetworkSource, z.enum(["ready", "not_available", "failed"])).optional(),
  busy: z.enum(["on", "off"]).nullish(),
  problem: z.enum(["declined", "not_this_os", "failed", "timeout"]).nullish(),
  folders: z.array(NetworkFolder).optional(),
  /** Folders whose place could not be read when it was switched on: not watched. */
  folders_unread: z.array(NetworkFolder).optional(),
  /** Why no folder is watched: switched on before this version, the activity log is not read, or the organisation's own Sysmon. */
  folders_off: z.enum(["update", "not_read", "company"]).nullish(),
});
export type NetworkAdmin = z.infer<typeof NetworkAdmin>;
/** Where each program connected over the last 14 days (version 2, F6). */
export const NetworkHistory = z.object({
  programs: z.array(
    z.object({
      key: z.string(),
      name: z.string(),
      path: z.string().nullable(),
      destinations: z.array(
        z.object({
          address: z.string(),
          port: z.number().int(),
          place: NetworkPlace,
          names: z.array(z.string()).optional(),
          first_seen: z.string(),
          last_seen: z.string(),
          days: z.record(z.string(), z.number().int()).optional(),
          night: z.number().int().optional(),
        }),
      ),
      more_destinations: z.number().int().optional(),
    }),
  ),
  activity_log: z.boolean(),
  keep_days: z.number().int(),
});
export type NetworkHistory = z.infer<typeof NetworkHistory>;
export const NetworkFinding = z.object({
  id: z.string(),
  kind: z.enum([
    "unsigned_program_connected",
    "listening_on_network",
    "firewall_off",
    "share_new",
    "share_unchecked",
    // Version 2, from the logs Windows writes (administrator mode).
    "failed_sign_ins",
    "folder_burst",
    "known_pattern",
  ]),
  label: z.enum(["new", "changed", "listening", "firewall_off", "unchecked"]),
  first_seen: z.string(),
  last_seen: z.string(),
  program: NetworkProgram.nullish(),
  remotes: z.array(NetworkRemote).optional(),
  ports: z.array(z.number().int()).optional(),
  firewall: FirewallKind.nullish(),
  others_unknown: z.boolean().optional(),
  share: NetworkShare.nullish(),
  /** failed_sign_ins: the busiest stretch seen from one place. */
  burst: NetworkBurst.nullish(),
  file_burst: NetworkFileBurst.nullish(),
  pattern: NetworkPattern.nullish(),
});
export type NetworkFinding = z.infer<typeof NetworkFinding>;
export const NetworkState = z.object({
  added: z.boolean(),
  on: z.boolean(),
  running: z
    .object({
      started_at: z.string(),
      part: NetworkPart,
      parts: z.array(NetworkPart),
      finding_id: z.string().nullish(),
    })
    .nullable(),
  last_check: NetworkSnapshot.nullable(),
  findings: z.array(NetworkFinding),
  explanations: z.array(
    z.object({ finding_id: z.string(), text: z.string(), model_id: z.string(), made_at: z.string() }),
  ),
  explaining: z.object({ finding_id: z.string(), text: z.string() }).nullable(),
  unseen: z.boolean(),
  failed_at: z.string().nullable(),
  recheck: z.object({ finding_id: z.string(), result: z.enum(["still", "gone", "failed"]), at: z.string() }).nullable(),
  interval_s: z.number().int(),
  keep_days: z.number().int(),
  /** Missing (an older backend): off. */
  admin: NetworkAdmin.optional(),
});
export type NetworkState = z.infer<typeof NetworkState>;

/** A folder the user picked in the system dialog, with what main found in it. */
/** Where backups go, chosen in the system folder dialog; null clears it ("Set up later"). */
export const BackupLocation = z.string().min(1).max(1024).nullable();

/** One backup (POST /backup): a new folder in the chosen location that restore accepts as it is. */
export const BackupResult = z.object({
  path: z.string(),
  size_bytes: z.number().int(),
  files: z.number().int(),
  conversations: z.number().int(),
  at: z.string(),
});
export type BackupResult = z.infer<typeof BackupResult>;

/** A new recovery key (POST /recovery-key). `recovery_key` is in this reply exactly once. */
/** A recovery key as shown: 8 groups of 4 (or 9, from AIOS 0.1.0), Crockford base32. */
export const RecoveryKeyText = z.string().regex(/^([0-9A-HJKMNP-TV-Z]{4}-){7,8}[0-9A-HJKMNP-TV-Z]{4}$/);
export const NewRecoveryKey = z.object({ recovery_key: z.string(), package_id: z.string(), issued_at: z.string() });
export type NewRecoveryKey = z.infer<typeof NewRecoveryKey>;

export const BackupFolder = z.object({
  path: z.string(),
  has_recovery_package: z.boolean(),
  has_database: z.boolean(),
});
export type BackupFolder = z.infer<typeof BackupFolder>;

/* ------------------------------------------------------------------ settings */
export const UpdateAvailable = z.object({ version: z.string(), size_bytes: z.number().int().nonnegative() });

export const Settings = z.object({
  update_check: z.boolean(),
  catalogue_check: z.boolean(),
  safe_mode_cpu: z.boolean(),
  /** Web search for the whole app (R1): off, Search the web cannot be switched on anywhere.
   * Missing (an older backend): on. */
  allow_web_search: z.boolean().optional(),
  default_model_id: z.string().nullable(),
  /** Voice: the languages the person speaks, main first (Whisper codes); null until chosen. */
  voice_languages: z.array(z.string()).nullable(),
  /** My secure knowledge used automatically (whole-library spec R12): one switch for the app. */
  knowledge_auto: z.boolean().optional(),
  last_update_check: z.string().nullable(),
  last_catalogue_check: z.string().nullable(),
  update_available: UpdateAvailable.nullable(),
  app_version: z.string(),
  catalogue_version: z.string().nullable(),
  schema_version: z.number().int(),
});
export type Settings = z.infer<typeof Settings>;

export const SettingsPatch = z
  .object({
    update_check: z.boolean(),
    catalogue_check: z.boolean(),
    safe_mode_cpu: z.boolean(),
    allow_web_search: z.boolean(),
    default_model_id: z.string().min(1).max(100).nullable(),
    /** Empty or null: no choice, the computer's languages are used. */
    voice_languages: z
      .array(z.string().regex(/^[a-z]{2,3}$/))
      .max(5)
      .nullable(),
    knowledge_auto: z.boolean(),
  })
  .partial()
  .strict();
export type SettingsPatch = z.infer<typeof SettingsPatch>;

/** A cloud AI model linked on the Resources page. Its API key never reaches the window: Electron
 * main reads it from the clipboard and hands it to the backend, which keeps it in the key store. */
/** One model of a linked resource: the person picks it in a conversation; usage this month. */
export const ResourceModel = z.object({
  id: z.string(),
  name: z.string(),
  tokens_in: z.number().int(),
  tokens_out: z.number().int(),
  uses: z.number().int(),
  /** The price per million tokens it is charged at (its own, else its resource's). */
  price_in: z.number().nullable(),
  price_out: z.number().nullable(),
  spent: z.number(),
});
export type ResourceModel = z.infer<typeof ResourceModel>;

export const LinkedResource = z.object({
  id: z.string(),
  name: z.string(),
  model_id: z.string(),
  linked_at: z.string(),
  monthly_limit: z.number().nullable(),
  /** This month: tokens x the company's price per million tokens (0 while no price is set). */
  spent: z.number(),
  uses: z.number().int(),
  /** This calendar month (UTC): tokens read and written, as the provider reported them. */
  tokens_in: z.number().int().optional(),
  tokens_out: z.number().int().optional(),
  /** The company's price per million tokens; null: not set (only tokens are counted). */
  price_in: z.number().nullable().optional(),
  price_out: z.number().nullable().optional(),
  /** "chat": a cloud AI model to talk to; "video": makes videos in Images & video (uses = videos
   * made, price_in = price per second of video); "search": a web search service (uses =
   * searches, spent = this month's searches at list price in `currency`, free part included).
   * Missing: chat. */
  kind: z.enum(["chat", "video", "search"]).optional(),
  /** The currency of `spent` and `monthly_limit`. Missing: US dollars. */
  currency: z.enum(["EUR", "USD"]).optional(),
  /** A web search service, this month: searches, and what is left to pay above the free part. */
  searches: z.number().int().optional(),
  to_pay: z.number().optional(),
  /** A web search service's search language: its code and name. */
  language: z.string().nullable().optional(),
  language_name: z.string().nullable().optional(),
  /** This calendar month, a video resource: videos made and their seconds. */
  videos: z.number().int().optional(),
  video_seconds: z.number().optional(),
  /** A chat resource's models (the first is its default), with usage and price each. */
  models: z.array(ResourceModel).optional(),
});
export type LinkedResource = z.infer<typeof LinkedResource>;

/** A web search service a person can link (Staan, Brave Search), at its list price. */
export const SearchService = z.object({
  id: z.string(),
  name: z.string(),
  company: z.string(),
  host: z.string(),
  currency: z.enum(["EUR", "USD"]),
  /** One search with page text. */
  price: z.number(),
  /** Given free each month, in `currency`. */
  free: z.number(),
  /** The monthly limits to choose from; the first is the free part. */
  limits: z.array(z.number()),
  languages: z.array(z.object({ code: z.string(), name: z.string() })),
  default_language: z.string(),
  /** When the prices and languages were read from the service's own pages (YYYY-MM-DD). */
  checked: z.string(),
});
export type SearchService = z.infer<typeof SearchService>;

/** The providers' own list prices in US dollars per million tokens (Option 1): AIOS adds nothing. */
export const ModelPrice = z.object({
  id: z.string(),
  name: z.string(),
  price_in: z.number(),
  price_out: z.number(),
});
export type ModelPrice = z.infer<typeof ModelPrice>;

export const ProviderPrices = z.object({
  /** The resource id: claude, chatgpt, ... */
  id: z.string(),
  provider: z.string(),
  /** The provider's own price page ("See Anthropic's prices"). */
  prices_url: z.string(),
  /** Where the person makes an API key, and that page's site as the button names it. */
  keys_url: z.string(),
  keys_site: z.string(),
  /** The model shown on the list row; null: no list price. */
  headline: z.string().nullable(),
  note: z.string().nullable(),
  models: z.array(ModelPrice),
});
export type ProviderPrices = z.infer<typeof ProviderPrices>;

export const PriceList = z.object({
  /** The date the prices were checked (YYYY-MM-DD). */
  checked: z.string(),
  /** More than 30 days old and no newer list could be fetched. */
  stale: z.boolean(),
  providers: z.array(ProviderPrices),
});
export type PriceList = z.infer<typeof PriceList>;

export const AllowlistEntry = z.object({
  id: z.string(),
  host: z.string(),
  port: z.number().int(),
  purpose: z.string(),
  /** "search": a web search service, open only while it is linked and web search is allowed. */
  kind: z.enum(["fixed", "configured", "linked", "search"]),
  enabled: z.boolean(),
});
export type AllowlistEntry = z.infer<typeof AllowlistEntry>;

/** Result of asking the model mirror which catalogue it offers. */
export const CatalogueCheck = z.object({ version: z.string(), changed: z.boolean(), checked_at: z.string() });
export type CatalogueCheck = z.infer<typeof CatalogueCheck>;

/* ------------------------------------------------------------------ projects */
export const Classification = z.enum(["restricted", "internal", "public"]);
export type Classification = z.infer<typeof Classification>;
export const ClassificationSource = z.enum(["project", "import", "review"]);
/** "resource": a cloud AI model linked on the Resources page (DeepSeek V4 first). */
export const Provider = z.enum(["local", "company", "resource"]);
export type Provider = z.infer<typeof Provider>;

/** A set of projects the menu switches between; nothing in one shows in another. */
export const Workspace = z.object({
  id: z.string(),
  name: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type Workspace = z.infer<typeof Workspace>;

/** A workspace is made together with its first project, so it is never empty. */
export const WorkspaceCreate = z
  .object({
    name: z.string().trim().min(1).max(200),
    first_project_name: z.string().trim().min(1).max(200),
    classification: Classification.optional(),
  })
  .strict();
export type WorkspaceCreate = z.infer<typeof WorkspaceCreate>;

export const WorkspacePatch = z.object({ name: z.string().trim().min(1).max(200) }).strict();
export type WorkspacePatch = z.infer<typeof WorkspacePatch>;

export const Project = z.object({
  id: z.string(),
  workspace_id: z.string(),
  name: z.string(),
  classification: Classification,
  classification_source: ClassificationSource,
  derived_from_project_id: z.string().nullable(),
  company_ai_enabled: z.boolean(),
  archived: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type Project = z.infer<typeof Project>;

/** ``workspace_id``: the workspace it goes into (the app always gives the current one). */
export const ProjectCreate = z
  .object({ name: z.string().min(1).max(200), classification: Classification, workspace_id: Id.optional() })
  .strict();
export type ProjectCreate = z.infer<typeof ProjectCreate>;

export const ProjectPatch = z
  .object({ name: z.string().min(1).max(200), archived: z.boolean() })
  .partial()
  .strict();
export type ProjectPatch = z.infer<typeof ProjectPatch>;

export const WorkspaceCreated = z.object({ workspace: Workspace, project: Project });
export type WorkspaceCreated = z.infer<typeof WorkspaceCreated>;

export const Reclassified = z.object({ project: Project, reviewed_copy: z.boolean() });
export type Reclassified = z.infer<typeof Reclassified>;

export const ExportPackageInput = z.object({ file_name: z.string().min(1).max(200), confirmed: z.boolean() }).strict();
export type ExportPackageInput = z.infer<typeof ExportPackageInput>;

export const PackageExport = z.object({
  file_name: z.string(),
  path: z.string(),
  size_bytes: z.number().int(),
  checksum: z.string(),
  package_id: z.string(),
  evidence_seq: z.number().int().nullable(),
});
export type PackageExport = z.infer<typeof PackageExport>;

export const PackageImport = z.object({
  project_id: z.string(),
  project_name: z.string(),
  conversations: z.number().int(),
  messages: z.number().int(),
  summaries: z.number().int(),
  warnings: z.array(z.string()),
  remapped: z.boolean(),
});
export type PackageImport = z.infer<typeof PackageImport>;

/* ------------------------------------------------------------------ chat */
export const Conversation = z.object({
  id: z.string(),
  project_id: z.string(),
  title: z.string(),
  classification_effective: Classification,
  classification_source: ClassificationSource,
  provider_mode: Provider,
  current_provider: Provider,
  model_id: z.string().nullable(),
  archived: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
  last_message_preview: z.string().nullable(),
  /** model_id / model_name: a move to a linked cloud model names the model (Option 1). */
  moves: z.array(
    z.object({
      to: Provider,
      at: z.string(),
      model_id: z.string().nullable().optional(),
      model_name: z.string().nullable().optional(),
    }),
  ),
  /** Search the web, on for this conversation only (F1): off in every new one. */
  web_search: z.boolean().optional(),
  /** Saved to My secure knowledge (v1.1 F22): when, and how many messages came after (F23). */
  saved: z.object({ doc_id: z.string(), at: z.string(), newer: z.number().int() }).nullable().optional(),
});
export type Conversation = z.infer<typeof Conversation>;

export const ConversationPatch = z
  .object({
    title: z.string().min(1).max(500),
    archived: z.boolean(),
    model_id: z.string().min(1).max(100),
    web_search: z.boolean(),
  })
  .partial()
  .strict();
export type ConversationPatch = z.infer<typeof ConversationPatch>;

/** A passage an answer was written from: the file and the place, and the passage itself. */
export const Source = z.object({
  n: z.number().int(),
  doc_id: z.string(),
  name: z.string(),
  page: z.number().int(),
  place: z.string(),
  text: z.string(),
  /** The file's own date, else its file date (C6); ``date_kind`` says which. */
  date: z.string().nullable().optional(),
  date_kind: z.string().nullable().optional(),
  /** The document's kind: "Saved result" for a saved conversation or answer (v1.1 F21). */
  kind: z.string().nullable().optional(),
  /** Its security level as it is now (Security levels C6). */
  level: SecurityLevel.nullable().optional(),
});
export type Source = z.infer<typeof Source>;

/** What an answer from My secure knowledge was (whole-library spec v1.0). Fields the backend
 * adds later are kept as they are. */
export const AnswerKnowledge = z
  .object({
    /** "none": normal chat, with documents that seem to hold the answer offered (`suggest`). */
    kind: z.enum(["find", "answer", "summarise", "across", "chosen", "none"]),
    used: z.boolean().optional(),
    searched: z.number().int().optional(),
    total: z.number().int().optional(),
    waiting: z.number().int().optional(),
    failed: z.number().int().optional(),
    passages: z.number().int().optional(),
    documents: z.number().int().optional(),
    files: z.number().int().optional(),
    /** Files in a conversation (R11): the answer was written from this many files of it. */
    from_files: z.number().int().optional(),
    /** Written while the AI could read this many answers from documents or files: it may repeat them. */
    from_answers: z.number().int().optional(),
    covered: z.number().int().optional(),
    doc_ids: z.array(z.string()).optional(),
    reason: z.enum(["nothing_found", "still_indexing", "no_documents", "left_out"]).optional(),
    local_only: z.boolean().optional(),
    /** Written by a linked AI model, from parts the person allowed. */
    linked: z.boolean().optional(),
    /** AIOS answered it itself while the conversation uses a linked AI model. Nothing was sent. */
    here: z.boolean().optional(),
    /** Documents that matched and stayed on this computer (F13). */
    left_out: z.number().int().optional(),
    choices: z.array(z.string()).optional(),
    /** "Budget plan.xlsx · Finance": one per choice, to tell them apart. */
    choice_labels: z.array(z.string()).optional(),
    offer_check: z.object({ files: z.number().int() }).optional(),
    cited: z.array(z.number().int()).optional(),
    /** The person chose to send this answer to another model too (R3). */
    added: z.boolean().optional(),
    /** Figures across files, side by side with file and date, never added up (C7). */
    figures: z
      .array(
        z.object({
          n: z.number().int(),
          name: z.string(),
          place: z.string(),
          date: z.string().nullable().optional(),
          date_kind: z.string().nullable().optional(),
          line: z.string(),
        }),
      )
      .optional(),
    summary_of: z.string().optional(),
    reading_in_full: z.boolean().optional(),
    unsupported: z.array(z.string()).optional(),
    /** The answer says the documents do not hold it: its passages were searched, not used (found in QA). */
    not_found: z.boolean().optional(),
    /** Normal chat, but these documents seem to hold the answer: "Answer from" each (found in QA). */
    suggest: z.array(z.object({ doc_id: z.string(), name: z.string() })).optional(),
    /** Security levels F9, R10: the answer's level as it is now (the highest of its sources). */
    level: SecurityLevel.optional(),
    /** F10, R11: Send this answer too may be offered for the model the conversation is on. */
    may_add: z.boolean().optional(),
  })
  .passthrough();
export type AnswerKnowledge = z.infer<typeof AnswerKnowledge>;

/** Use my knowledge (F1): Auto lets AIOS find the documents; Chosen files uses those picked; Off uses none. */
export const KnowledgeMode = z.enum(["auto", "chosen", "off"]);
export type KnowledgeMode = z.infer<typeof KnowledgeMode>;

/** A check across many files (F11): its progress and what it found, file by file. */
export const KnowledgeCheck = z.object({
  id: z.string(),
  message_id: z.string(),
  status: z.enum(["running", "stopped", "done"]),
  paused: z.boolean(),
  done: z.number().int(),
  total: z.number().int(),
  findings: z.array(z.object({ doc_id: z.string(), name: z.string(), text: z.string() })),
  result: z.string(),
});
export type KnowledgeCheck = z.infer<typeof KnowledgeCheck>;

export const Message = z.object({
  id: z.string(),
  conversation_id: z.string(),
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  classification_effective: Classification,
  classification_source: ClassificationSource,
  status: z.enum(["complete", "partial", "error", "stopped"]),
  provider: Provider,
  model_id: z.string().nullable(),
  prompt_tokens: z.number().int(),
  completion_tokens: z.number().int(),
  created_at: z.string(),
  evidence_pending: z.boolean(),
  evidence_seq: z.number().int().nullable(),
  previous_versions: z.array(z.string()),
  continued_from: z.string().nullable(),
  /** An answer from a linked cloud model: its estimated cost in US dollars at the provider's
   * list price (the provider's bill is the real figure). Null otherwise. */
  cost: z.number().nullable().optional(),
  /** A message sent to a cloud AI model: private details hidden from it, and those the person
   * chose to send as they are. Null when it was not sent there. */
  hidden: z.number().int().nullable().optional(),
  sent_as_is: z.number().int().nullable().optional(),
  parts_sent: z.number().int().nullable().optional(),
  /** An answer that used the web (F7): the service, the words searched after the person's check,
   * and the pages AIOS gave the AI. */
  web: z
    .object({
      service: z.string(),
      searches: z.number().int(),
      words: z.array(z.string()),
      sources: z.array(z.object({ title: z.string(), url: z.string() })),
      /** The page text is still in memory; once gone, Ask again searches again. */
      pages_kept: z.boolean().optional(),
    })
    .nullable()
    .optional(),
  /** An answer from My secure knowledge (whole-library spec F8, R3): its kind, how much of the
   * library was searched, and why documents were not used, when they were not. */
  knowledge: AnswerKnowledge.nullable().optional(),
  /** The passages it was written from (F5, R5). */
  sources: z.array(Source).optional(),
  /** This answer saved on its own to My secure knowledge (v1.1 F19): its saved result. */
  saved_doc_id: z.string().nullable().optional(),
  /** Files in a conversation v1.0: on a question, the files it was asked with (F7) and what the
   * answer was given from each (F8). A file removed since has no id (C19). */
  files: z.array(z.lazy(() => MessageFile)).optional(),
  /** Documents as output v1.0: a card or change line about a document (F6, F10) and the version
   * it is about; an earlier one folds to one line (F11). */
  document_id: z.string().nullable().optional(),
  document_version: z.number().int().nullable().optional(),
  /** The line a deleted document leaves, without its title (R13). */
  document_deleted: z.boolean().optional(),
  /** A request started with Create a document (F3): "Asked for: Presentation". */
  asked_for: z.enum(["document", "workbook", "presentation"]).nullable().optional(),
});
export type Message = z.infer<typeof Message>;

/** A file a question was asked with (Files in a conversation F7, F8). ``read``: "Read in full",
 * "pages 7, 8 and 12 of 42", or why it was not used. */
export const MessageFile = z.object({
  file_id: z.string().nullable(),
  name: z.string(),
  kind: z.string(),
  read: z.string(),
});
export type MessageFile = z.infer<typeof MessageFile>;

/** A file added to a conversation (Files in a conversation v1.0, F3, F4). Only its text is kept,
 * in the backend; the window gets the chip's details, never the text or where the file is. */
export const ChatFile = z.object({
  id: z.string(),
  conversation_id: z.string(),
  name: z.string(),
  kind: z.string(),
  size_bytes: z.number().int(),
  pages: z.number().int().nullable(),
  status: z.enum(["reading", "ready", "failed"]),
  problem: z.string().nullable(),
  has_secret: z.boolean(),
  kept: z.boolean(),
  added_at: z.string(),
});
export type ChatFile = z.infer<typeof ChatFile>;

/** A file that was not added, with the reason in one sentence (C3, C4, section 03). */
export const RefusedFile = z.object({ name: z.string(), reason: z.string() });
export type RefusedFile = z.infer<typeof RefusedFile>;

export const AddedChatFiles = z.object({ files: z.array(ChatFile), refused: z.array(RefusedFile) });
export type AddedChatFiles = z.infer<typeof AddedChatFiles>;
export const AttachmentIds = z.array(z.string().min(1).max(64)).max(10).optional();

/* ---------------------------------------------------------------- documents as output */
/** Documents as output v1.0. "document": Word, PDF or an Excel workbook; "presentation": slides. */
export const DocumentKind = z.enum(["document", "presentation"]);
export type DocumentKind = z.infer<typeof DocumentKind>;
export const DocumentFileType = z.enum(["docx", "pdf", "xlsx", "pptx"]);
export type DocumentFileType = z.infer<typeof DocumentFileType>;
export const DocumentStatus = z.enum(["plan", "writing", "stopped", "done", "failed"]);
export type DocumentStatus = z.infer<typeof DocumentStatus>;
/** What Create a document offers (F3). */
export const DocumentPick = z.enum(["document", "workbook", "presentation"]);
export type DocumentPick = z.infer<typeof DocumentPick>;

export const DocumentPlanItem = z.object({ title: z.string(), note: z.string() });
export type DocumentPlanItem = z.infer<typeof DocumentPlanItem>;

/** What the card says it was written from and what was left out (F13, R14): counts, and figures
 * kept as text (C2) or not found in the material (R14), each with its section. */
export const DocumentLeftOut = z.object({
  library_documents: z.number().int(),
  library_read_in_full: z.boolean(),
  web_pages: z.number().int(),
  pictures: z.number().int(),
  tables_too_wide: z.number().int(),
  figures_as_text: z.number().int(),
  figures_as_text_examples: z.array(z.string()),
  figures_not_found: z.array(z.object({ figure: z.string(), section: z.string() })),
  details_hidden: z.number().int(),
});
export type DocumentLeftOut = z.infer<typeof DocumentLeftOut>;

/** What a version changed (F10, F11); null for the first version, from the plan. */
export const DocumentChanged = z.object({
  op: z.enum(["change", "add", "remove", "all"]),
  sections: z.array(z.object({ number: z.number().int(), title: z.string() })),
});
export type DocumentChanged = z.infer<typeof DocumentChanged>;

export const DocumentVersion = z.object({
  number: z.number().int(),
  created_at: z.string(),
  changed: DocumentChanged.nullable().optional(),
});
export type DocumentVersion = z.infer<typeof DocumentVersion>;

/** A document the AI wrote in a conversation (F6): kept encrypted in AIOS until a copy is saved. */
export const WrittenDocument = z.object({
  id: z.string(),
  conversation_id: z.string(),
  conversation_title: z.string(),
  message_id: z.string().nullable(),
  kind: DocumentKind,
  file_type: DocumentFileType,
  title: z.string(),
  status: DocumentStatus,
  version: z.number().int(),
  /** Sections, or slides for a presentation. */
  sections: z.number().int(),
  written: z.number().int(),
  pages: z.number().int(),
  plan: z.array(DocumentPlanItem),
  left_out: DocumentLeftOut,
  versions: z.array(DocumentVersion),
  created_at: z.string(),
  updated_at: z.string(),
  audience: z.string().nullable().optional(),
  language: z.string().nullable().optional(),
  provider: z.string().nullable().optional(),
  model_id: z.string().nullable().optional(),
  from_knowledge: z.boolean().optional(),
  /** Security levels F11: the level of its material (null: nothing from My secure knowledge). */
  level: SecurityLevel.nullable().optional(),
  from_document: z.object({ id: z.string(), title: z.string(), version: z.number().int() }).nullable().optional(),
  plan_details_hidden: z.number().int().optional(),
  plan_library_documents: z.number().int().optional(),
  /** The library documents the plan was made from, by name, for its card (F4). */
  plan_library_names: z.array(z.string()).optional(),
  workbook: z.object({ tables: z.number().int(), rows: z.number().int(), sheets: z.number().int() }).nullable().optional(),
  project_id: z.string().nullable().optional(),
});
export type WrittenDocument = z.infer<typeof WrittenDocument>;

export const DocumentSheetCell = z.object({
  text: z.string(),
  kind: z.enum(["header", "number", "percent", "text", "kept"]),
});
export type DocumentSheetCell = z.infer<typeof DocumentSheetCell>;

/** One version of a document for its view (F7): sections as Markdown, sources, and a workbook's
 * sheets as the file has them. */
export const DocumentContent = z.object({
  document_id: z.string(),
  number: z.number().int(),
  title: z.string(),
  kind: DocumentKind,
  language: z.string().nullable(),
  sections: z.array(z.object({ title: z.string(), text: z.string() })),
  sources: z.array(z.object({ title: z.string(), place: z.string().nullable(), url: z.string().nullable() })),
  left_out: DocumentLeftOut,
  audience: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  plan: z.array(DocumentPlanItem).optional(),
  status: DocumentStatus.optional(),
  sheets: z
    .array(z.object({ name: z.string(), rows: z.array(z.array(DocumentSheetCell)), chart: z.boolean() }))
    .optional(),
});
export type DocumentContent = z.infer<typeof DocumentContent>;

/** While a document is written (F5): the part's text so far, from memory only. */
export const DocumentProgress = z.object({
  document_id: z.string(),
  status: DocumentStatus,
  active: z.boolean(),
  phase: z.enum(["waiting", "preparing", "streaming"]).nullable(),
  text: z.string(),
  /** A change (F10): the parts being written again, and the number of the one written now. */
  changing: DocumentChanged.nullable().optional(),
  section: z.number().int().nullable().optional(),
});
export type DocumentProgress = z.infer<typeof DocumentProgress>;

/** The word rule (B7): a request for a document, a change to one, or an ordinary message. */
export const DocumentIntent = z.object({
  action: z.enum(["create", "change"]).nullable(),
  kind: DocumentKind.nullable().optional(),
  file_type: DocumentFileType.nullable().optional(),
  document_id: z.string().nullable().optional(),
});
export type DocumentIntent = z.infer<typeof DocumentIntent>;

export const DocumentPlanInput = z.object({
  text: z.string().min(1).max(200_000),
  kind: DocumentKind.optional(),
  file_type: DocumentFileType.optional(),
  allowed: z.boolean().optional(),
  send_once: z.array(z.string()).max(200).optional(),
  knowledge_ids: z.array(z.string().min(1).max(64)).max(50).optional(),
  knowledge_mode: z.enum(["off", "auto", "chosen"]).optional(),
  attachment_ids: z.array(z.string().min(1).max(64)).max(10).optional(),
  local: z.boolean().optional(),
  asked_for: DocumentPick.optional(),
});
export type DocumentPlanInput = z.infer<typeof DocumentPlanInput>;

/** The plan, or ``wanted`` false when no file is wanted (B9): then the message is answered. */
export const DocumentPlanResult = z.object({
  wanted: z.boolean(),
  document_id: z.string().nullable(),
  message_id: z.string().nullable(),
  short: z.boolean(),
});
export type DocumentPlanResult = z.infer<typeof DocumentPlanResult>;

export const DocumentPlanUpdate = z.object({
  title: z.string().min(1).max(120),
  items: z.array(z.object({ title: z.string().min(1).max(100), note: z.string().max(200) })).min(1).max(40),
});
export type DocumentPlanUpdate = z.infer<typeof DocumentPlanUpdate>;

/** Allow once for a document (R4): the requests and their cost together; without a plan, the
 * range for the fewest and the most sections AIOS proposes. */
export const DocumentEstimate = z.object({
  requests: z.number().int(),
  tokens_in: z.number().int(),
  tokens_out: z.number().int(),
  cost: z.number().nullable(),
  sections_low: z.number().int().nullable().optional(),
  sections_high: z.number().int().nullable().optional(),
  cost_low: z.number().nullable().optional(),
  cost_high: z.number().nullable().optional(),
});
export type DocumentEstimate = z.infer<typeof DocumentEstimate>;

/** How writing or a change ended (F5, C11, C14): the last event of the stream. */
export const DocumentRun = z.object({
  status: z.enum(["done", "stopped", "failed"]),
  /** Why it stopped: resource_limit_reached, document_interrupted, or a backend code. */
  error: z.string().nullable(),
  version: z.number().int().nullable(),
});
export type DocumentRun = z.infer<typeof DocumentRun>;

/** What the save window offers (B14, C1, C19). */
export const DocumentSaveTarget = z.object({
  file_name: z.string(),
  file_types: z.array(DocumentFileType),
  restricted: z.boolean(),
  /** Security levels F12, B11: the level of the material, and whether to ask before writing. */
  level: SecurityLevel.nullable().optional(),
  asks_first: z.boolean().optional(),
});
export type DocumentSaveTarget = z.infer<typeof DocumentSaveTarget>;

/** A copy written where the person chose (F9): from now on it is outside AIOS. */
export const DocumentSaved = z.object({
  path: z.string(),
  folder: z.string(),
  file_name: z.string(),
  size_bytes: z.number().int(),
  file_type: DocumentFileType,
  left_out: DocumentLeftOut,
});
export type DocumentSaved = z.infer<typeof DocumentSaved>;

/** Save as or Save a copy. ``html``: the printable view the window drew, for a PDF (B5); Electron
 * main prints it with scripts off and no network. ``confirmed``: a Restricted project (C19). */
export const DocumentSaveInput = z.object({
  file_type: DocumentFileType,
  version: z.number().int().positive().optional(),
  confirmed: z.boolean().optional(),
  html: z.string().max(20_000_000).optional(),
  file_name: z.string().max(200).optional(),
  /** The charts as the window draws them, PNG in base64, in their order in the text (B13): a
   * Word file shows them as pictures. Null for one that could not be drawn. */
  chart_pictures: z.array(z.string().max(4_000_000).nullable()).max(40).optional(),
});
export type DocumentSaveInput = z.infer<typeof DocumentSaveInput>;

/** The searches the conversation's model suggests for a question, to check before any is sent. */
export const SearchSuggestion = z.object({
  search_id: z.string(),
  service: z.string(),
  language: z.string().nullable(),
  /** Empty with `done`: nothing more to search for. */
  words: z.array(z.string()),
  /** The model suggested nothing: these are the person's own words, the message as typed. */
  as_typed: z.boolean(),
  /** Searches holding a detail hidden from a linked model. */
  flagged: z.array(z.string()),
  searches_so_far: z.number().int(),
  done: z.boolean(),
});
export type SearchSuggestion = z.infer<typeof SearchSuggestion>;

/** The searches that ran: exactly the words the person checked. */
export const SearchRun = z.object({
  search_id: z.string(),
  results: z.array(z.object({ words: z.string(), status: z.string(), pages: z.number().int() })),
  searches_so_far: z.number().int(),
  /** Every search failed: why (search_key_rejected, search_refused, search_timeout, search_unreachable). */
  failed: z.string().nullable(),
  /** Details the conversation hides that these searches are about: their results do not go to a
   * linked AI model until the person chooses (`search_names_hidden`). */
  held: z.array(z.string()).optional(),
});
export type SearchRun = z.infer<typeof SearchRun>;

/* ---------------------------------------------------------------- prompt masking */
/** Hiding private details before they reach a cloud AI model. */
export const MaskAction = z.enum(["hidden", "sent", "age"]);
export type MaskAction = z.infer<typeof MaskAction>;

/** A piece of a message as the cloud model will receive it: text, or one detail. */
export const MaskSegment = z.object({
  text: z.string(),
  key: z.string().nullable().optional(),
  category: z.string().nullable().optional(),
  action: MaskAction.nullable().optional(),
  /** Preview only: the person's own text of this detail (to underline it in the message box). */
  original: z.string().nullable().optional(),
});
export type MaskSegment = z.infer<typeof MaskSegment>;

export const MaskMessage = z.object({ role: z.enum(["user", "assistant"]), segments: z.array(MaskSegment) });
export type MaskMessage = z.infer<typeof MaskMessage>;

/** One detail found, with its real value (shown only on this computer, in Review). */
export const MaskDetail = z.object({
  value: z.string(),
  category: z.string(),
  key: z.string().nullable(),
  action: MaskAction,
  locked: z.boolean(),
  always_send: z.boolean(),
  hidden_by_you: z.boolean(),
});
export type MaskDetail = z.infer<typeof MaskDetail>;

export const MaskPreviewInput = z.object({
  scope: z.enum(["send", "regenerate", "move"]),
  text: z.string().max(200_000).optional(),
  send_once: z.array(z.string().max(2000)).max(200).optional(),
  resource_id: z.string().max(64).optional(),
  model_id: z.string().max(100).optional(),
  /** The documents of the question, as they will be sent with it. */
  knowledge_ids: KnowledgeIds,
  knowledge_mode: KnowledgeMode.optional(),
  /** The files of the conversation it is sent with (Ask again uses the same ones). */
  attachment_ids: AttachmentIds,
  /** A web search already made for it, when it is shown again: its pages go with it. */
  search_id: z.string().max(64).optional(),
});
export type MaskPreviewInput = z.infer<typeof MaskPreviewInput>;

/** A part of a document as the linked model gets it, under a plain label ("Document 1, page 4").
 * ``name``: the document's own name, shown on this computer only. */
export const MaskPart = z.object({
  label: z.string(),
  doc_id: z.string().nullable().optional(),
  name: z.string().nullable().optional(),
  segments: z.array(MaskSegment),
});
export type MaskPart = z.infer<typeof MaskPart>;

/** A document that may not leave, and the gate that is closed (F14). */
export const MaskBlocked = z.object({
  doc_id: z.string(),
  name: z.string(),
  reason: z.enum(["locked", "restricted", "level", "password", "health", "kept", "unchecked", "removed"]),
});
export type MaskBlocked = z.infer<typeof MaskBlocked>;

/** A copy of a hidden name typed in lower case ("ask rossi"): the name or the word? It goes as
 * written unless the person hides this copy ("Hide this one"). */
export const MaskUnsure = z.object({
  id: z.string(),
  value: z.string(),
  /** The hidden name it may be. */
  name: z.string(),
  /** Its placeholder when hidden; null: sent as written. */
  key: z.string().nullable(),
  before: z.string(),
  after: z.string(),
});
export type MaskUnsure = z.infer<typeof MaskUnsure>;

/** ``MaskUnsure.id``. */
export const MaskCopyId = z.string().regex(/^[0-9a-f]{32}$/);

export const MaskPreview = z.object({
  applies: z.boolean(),
  /** AIOS answers it itself on this computer: nothing is sent, so nothing is asked. */
  here: z.boolean().optional(),
  messages: z.array(MaskMessage),
  details: z.array(MaskDetail),
  hidden: z.number().int(),
  sent: z.number().int(),
  counts: z.record(z.string(), z.number().int()),
  password: z.boolean(),
  /** Documents parts of which would be sent, with how many details are hidden in each (F9). */
  documents: z.array(z.object({ doc_id: z.string(), name: z.string(), hidden: z.number().int() })).optional(),
  parts: z.array(MaskPart).optional(),
  /** This request, kept for ten minutes: a send that names it sends exactly these parts. */
  prepared_id: z.string().nullable().optional(),
  part_tokens: z.number().int().optional(),
  left_out: z.number().int().optional(),
  blocked: z.array(MaskBlocked).optional(),
  /** Copies of a hidden name typed in lower case, in the question and the documents shown. */
  unsure: z.array(MaskUnsure).optional(),
});
export type MaskPreview = z.infer<typeof MaskPreview>;

/** What one message looked like when it went to a cloud model ("What Claude received"). */
export const MaskRecord = z.object({
  message_id: z.string(),
  sent_at: z.string(),
  model_id: z.string().nullable(),
  model_name: z.string().nullable(),
  text: z.array(MaskSegment),
  parts: z.array(MaskPart).optional(),
  placeholders: z.array(z.object({ key: z.string(), value: z.string() })),
  hidden: z.number().int(),
  sent_as_is: z.number().int(),
});
export type MaskRecord = z.infer<typeof MaskRecord>;

export const MaskChoice = z.enum(["send", "hide"]).nullable();
export type MaskChoice = z.infer<typeof MaskChoice>;

export const MaskingCategory = z.object({
  id: z.string(),
  on: z.boolean(),
  locked: z.boolean(),
  group: z.enum(["always_hidden", "default", "off"]).optional(),
  by_organisation: z.boolean().optional(),
});
export type MaskingCategory = z.infer<typeof MaskingCategory>;

export const MaskingSettings = z.object({
  categories: z.array(MaskingCategory),
  health_check: z.enum(["off", "restricted", "all"]),
  enabled: z.boolean(),
  organisation_hide: z.array(z.string()).optional(),
});
export type MaskingSettings = z.infer<typeof MaskingSettings>;

export const MaskingTerm = z.object({
  id: z.string(),
  workspace_id: z.string(),
  term: z.string(),
  kind: z.enum(["hide", "allow"]),
  created_at: z.string(),
});
export type MaskingTerm = z.infer<typeof MaskingTerm>;

export const Exchange = z.object({ user: Message.nullable(), assistant: Message });
export type Exchange = z.infer<typeof Exchange>;

/** POST /conversations/{id}/continue-locally: moved to this computer, and the answer written here. */
export const ContinueExchange = z.object({ conversation: Conversation, user: Message.nullable(), assistant: Message });
export type ContinueExchange = z.infer<typeof ContinueExchange>;

/** The summary of the earlier part of a long conversation (M-07). */
export const ConversationSummary = z.object({
  id: z.string(),
  conversation_id: z.string(),
  covers_until_message_id: z.string(),
  content: z.string(),
  classification_effective: Classification,
  classification_source: ClassificationSource,
  model_id: z.string(),
  provider: Provider,
  created_at: z.string(),
});
export type ConversationSummary = z.infer<typeof ConversationSummary>;

/** Whether a conversation is answering right now, and the answer so far (live answers, Stop). */
export const GenerationState = z.object({
  generating: z.boolean(),
  message_id: z.string().nullable(),
  phase: z.enum(["loading_engine", "preparing", "streaming"]).nullable(),
  provider: Provider.nullable(),
  text: z.string().nullable().optional(),
  /** What the document step found, before the answer starts (F3, F4). */
  knowledge: AnswerKnowledge.nullable().optional(),
  sources: z.array(Source).optional(),
});
export type GenerationState = z.infer<typeof GenerationState>;

export const ProvidersStatus = z.object({ local_ready: z.boolean(), company_enabled: z.boolean() });
export type ProvidersStatus = z.infer<typeof ProvidersStatus>;

/* ------------------------------------------------------------------ search */
export const SearchHit = z.object({
  message_id: z.string(),
  conversation_id: z.string(),
  project_id: z.string(),
  snippet: z.string(),
  created_at: z.string(),
  role: z.enum(["user", "assistant"]),
});
export type SearchHit = z.infer<typeof SearchHit>;

/* ------------------------------------------------------------------ evidence */
export const EvidenceEvent = z.object({
  id: z.number().int(),
  event_id: z.string(),
  event_type: z.string(),
  actor: z.enum(["user", "app", "operator"]),
  ts: z.string(),
  project_id: z.string().nullable(),
  conversation_id: z.string().nullable(),
  payload: z.record(z.string(), z.union([z.string(), z.number(), z.boolean(), z.null()])),
  seq: z.number().int().nullable(),
  pending: z.boolean(),
});
export type EvidenceEvent = z.infer<typeof EvidenceEvent>;

/** What to export (F-07): a project, or a date range; the save dialog picks the file. */
export const EvidenceExportInput = z.discriminatedUnion("scope", [
  z.object({ scope: z.literal("project"), project_id: z.string().uuid() }).strict(),
  z.object({ scope: z.literal("range"), from: z.string().datetime(), to: z.string().datetime() }).strict(),
]);
export type EvidenceExportInput = z.infer<typeof EvidenceExportInput>;

/** The written bundle, as the backend reports it (POST /evidence/export). */
export const EvidenceExport = z.object({
  file_name: z.string(),
  path: z.string(),
  size_bytes: z.number().int(),
  stream_id: z.string(),
  epoch_range: z.tuple([z.number().int(), z.number().int()]),
  first_seq: z.number().int(),
  last_seq: z.number().int(),
  expected_tip: z.string(),
  signer_key_ids: z.array(z.string()),
  checkpoint_ids: z.array(z.string()),
  custody: z.string(),
  exported_at: z.string(),
  scope: z.string(),
});
export type EvidenceExport = z.infer<typeof EvidenceExport>;

/** A signed checkpoint the evidence writer made over a range of events (GET /evidence/checkpoints). */
export const EvidenceCheckpoint = z.object({
  id: z.string(),
  stream_id: z.string(),
  epoch: z.number().int(),
  seq_from: z.number().int(),
  seq_to: z.number().int(),
  root_hash: z.string(),
  signer_key_id: z.string(),
  signature: z.string(),
  created_at: z.string(),
});
export type EvidenceCheckpoint = z.infer<typeof EvidenceCheckpoint>;

export const EvidenceStatus = z.object({ writer: z.enum(["ok", "unavailable"]), pending: z.number().int() });
export type EvidenceStatus = z.infer<typeof EvidenceStatus>;

/** This installation's evidence stream. Each restore starts a new epoch. */
export const EvidenceStream = z.object({
  stream_id: z.string(),
  device_id: z.string().nullable(),
  epoch: z.number().int(),
  signer_key_id: z.string(),
  prior_tip_hash: z.string().nullable(),
  created_at: z.string().nullable(),
});
export type EvidenceStream = z.infer<typeof EvidenceStream>;

/* ------------------------------------------------------------------ models */
export const Tier = z.enum(["small", "medium", "large"]);

export const CatalogueEntry = z.object({
  entry_id: z.string(),
  name: z.string(),
  tier: Tier,
  upstream_model: z.string(),
  upstream_revision: z.string(),
  source_weight_digest: z.string().nullable(),
  conversion_tool: z.string(),
  conversion_version: z.string(),
  quantisation_method: z.string(),
  artifact_digest: z.string(),
  size_bytes: z.number().int(),
  file_name: z.string(),
  licence: z.string(),
  licence_reference: z.string(),
  publisher: z.string(),
  pipeline: z.enum(["own", "third-party"]),
  deviation_approval: z
    .object({ reviewer: z.string(), date: z.string(), quality_threshold_result: z.string() })
    .nullable(),
  context_length: z.number().int(),
  min_ram_gb: z.number().int(),
  min_vram_gb: z.number().int(),
  mirror_url: z.string(),
  description: z.string(),
  /** Optional: the entry this one is a newer version of. */
  replaces: z.string().nullable().optional(),
});
export type CatalogueEntry = z.infer<typeof CatalogueEntry>;

export const Catalogue = z.object({ version: z.string(), signed: z.boolean(), entries: z.array(CatalogueEntry) });
export type Catalogue = z.infer<typeof Catalogue>;

export const InstalledModel = z.object({
  id: z.string(),
  catalogue_entry_id: z.string(),
  name: z.string(),
  file_path: z.string(),
  artifact_digest: z.string(),
  size_bytes: z.number().int(),
  context_length: z.number().int(),
  licence: z.string(),
  tier: Tier,
  installed_at: z.string(),
  source: z.enum(["download", "offline"]),
});
export type InstalledModel = z.infer<typeof InstalledModel>;

/** A model file that came with the installer (offline package), not yet checked. */
export const PackageFile = z.object({
  file_name: z.string(),
  size_bytes: z.number().int(),
  entry_id: z.string().nullable(),
});
export type PackageFile = z.infer<typeof PackageFile>;
/** A file name in the offline package folder: no folders, a .gguf file. */
export const PackageFileName = z.string().regex(/^[^\\/:*?"<>|]{1,250}\.gguf$/i);

/** How one catalogue model runs on this computer, worked out by the backend (apps/models/fit.py). */
export const ModelFit = z.object({
  entry_id: z.string(),
  fit: z.enum(["well", "slowly", "no"]),
  runs_on: z.enum(["card", "split", "processor"]).nullable(),
  /** Why it does not run well: drive or memory too small, writes slowly, or slow to start. */
  reason: z.enum(["disk", "memory", "slow", "first_word", "minimum"]).nullable(),
  tokens_per_second: z.number().nullable(),
  first_word_s: z.number().nullable(),
  /** The speed is this computer's speed test, not an estimate. */
  measured: z.boolean(),
});
export type ModelFit = z.infer<typeof ModelFit>;

export const Hardware = z.object({
  cpu: z.string(),
  cores: z.number().int(),
  ram_gb: z.number().int(),
  gpu: z.object({ name: z.string(), vram_gb: z.number().int(), driver_ok: z.boolean() }).nullable(),
  free_disk_gb: z.number().int(),
  os: z.string(),
  recommended_tier: Tier.nullable(),
  /** The one model AIOS suggests for this machine (catalogue entry id); null below the minimum. */
  recommended_entry_id: z.string().nullable().optional(),
  checked_at: z.string(),
  /** Memory type and speed, e.g. "DDR5-5600", when the firmware says. */
  memory: z.string().nullable().optional(),
  /** The graphics processor shares the system memory (Apple silicon): no memory of its own. */
  unified_memory: z.boolean().optional(),
  /** Every catalogue model on this computer. */
  models: z.array(ModelFit).optional(),
  /** The latest benchmark on this machine; null until one has run. */
  benchmark: z
    .object({
      model_id: z.string(),
      engine: EngineBuild,
      tokens_per_second: z.number(),
      time_to_first_token_ms: z.number().int(),
      run_at: z.string(),
    })
    .nullable()
    .optional(),
});
export type Hardware = z.infer<typeof Hardware>;

export const EngineStatus = z.object({
  state: z.enum(["not_built", "no_model", "not_started", "loading", "ready", "generating", "idle_unloaded", "failed"]),
  installed: z.number().int(),
  build: EngineBuild.nullable().optional(),
  loaded_model_id: z.string().nullable().optional(),
});
export type EngineStatus = z.infer<typeof EngineStatus>;

/** One benchmark run (POST /system/benchmark): a short answer from the local engine. */
export const BenchmarkRun = z.object({
  model_id: z.string(),
  engine: EngineBuild,
  tokens_per_second: z.number(),
  time_to_first_token_ms: z.number().int(),
  run_at: z.string(),
});
export type BenchmarkRun = z.infer<typeof BenchmarkRun>;

/** A model download (GET /models/downloads): from the model's origin, resumable. */
export const DownloadState = z.object({
  entry_id: z.string(),
  status: z.enum(["queued", "downloading", "paused", "verifying", "failed", "done"]),
  received_bytes: z.number().int(),
  total_bytes: z.number().int(),
  speed_bps: z.number().int(),
  error: z.string().nullable(),
  /** Optional: the connection is down and AIOS is asking again (shown at once, not after 10 minutes). */
  retrying: z.boolean().optional(),
  started_at: z.string(),
});
export type DownloadState = z.infer<typeof DownloadState>;

/* ------------------------------------------------------------------ voice (ADR 0016) */
/** Whether speaking instead of typing can be used now (GET /voice/status). */
/** The speech model: on this computer, or being downloaded (setup, Settings > Voice). */
export const VoiceModel = z.object({
  status: z.enum(["missing", "downloading", "verifying", "ready", "failed"]),
  received_bytes: z.number().int(),
  total_bytes: z.number().int(),
  error: z.string().nullable(),
});
export type VoiceModel = z.infer<typeof VoiceModel>;

export const VoiceStatus = z.object({
  state: z.enum(["not_built", "no_model", "not_started", "starting", "ready", "failed"]),
  build: EngineBuild.nullable(),
  model: VoiceModel,
});
export type VoiceStatus = z.infer<typeof VoiceStatus>;

export const VoiceSessionId = z.string().regex(/^[0-9a-f]{32}$/);
/** The computer's languages as the window sees them, main first: used while none are chosen. */
export const VoiceLanguages = z.array(z.string().regex(/^[a-z]{2,3}$/)).max(5);
export const VoiceSession = z.object({ session_id: VoiceSessionId });
export type VoiceSession = z.infer<typeof VoiceSession>;

/** 16 kHz, mono, 16-bit little-endian PCM from the microphone: at most 2 s per call. */
export const VOICE_MAX_AUDIO_BYTES = 64_000;
export const VoiceAudio = z
  .instanceof(Uint8Array)
  .refine((a) => a.byteLength % 2 === 0 && a.byteLength <= VOICE_MAX_AUDIO_BYTES, "voice_audio_invalid");

/** The words heard so far; `pending`: a phrase is still being turned into text. */
export const VoiceText = z.object({ text: z.string(), pending: z.boolean() });
export type VoiceText = z.infer<typeof VoiceText>;

export const VoiceFinished = z.object({ text: z.string() });
export type VoiceFinished = z.infer<typeof VoiceFinished>;

/* Recording files turned into text: the Voice notes skill, on the same speech engine. The window
 * decodes the file into the audio dictation sends and sends it in parts of up to 30 s. */
export const VOICE_MAX_RECORDING_S = 7200;
export const VOICE_MAX_RECORDING_PART_BYTES = 960_000;
export const VoiceRecordingSeconds = z.number().positive().max(VOICE_MAX_RECORDING_S);
export const VoiceRecordingPart = z
  .instanceof(Uint8Array)
  .refine((a) => a.byteLength % 2 === 0 && a.byteLength <= VOICE_MAX_RECORDING_PART_BYTES, "voice_audio_invalid");

/** Progress; the window sends the next part only while `waiting_s` is under `backlog_s`. */
export const VoiceRecording = z.object({
  recording_id: VoiceSessionId,
  state: z.enum(["working", "done", "stopped", "failed"]),
  total_s: z.number(),
  done_s: z.number(),
  waiting_s: z.number(),
  backlog_s: z.number(),
  text: z.string(),
});
export type VoiceRecording = z.infer<typeof VoiceRecording>;

/** Where the text of a recording goes; Activity records that it happened, never the text. */
export const VoiceRecordingTarget = z.object({ conversation_id: Id.optional(), project_id: Id.optional() }).strict();
export type VoiceRecordingTarget = z.infer<typeof VoiceRecordingTarget>;

/* ------------------------------------------------------------------ pictures and videos (R-7) */
/** Made on the company's GPU server; the description leaves this computer, so the UI asks first. */
export const MediaKind = z.enum(["image", "video"]);
export type MediaKind = z.infer<typeof MediaKind>;

export const MediaModel = z.object({ id: z.string(), kind: MediaKind });
export type MediaModel = z.infer<typeof MediaModel>;

/** GET /media/status. `reason` when not available, e.g. `company_provider_disabled`, `media_not_offered`. */
export const MediaStatus = z.object({
  available: z.boolean(),
  reason: z.string().nullable(),
  models: z.array(MediaModel),
});
export type MediaStatus = z.infer<typeof MediaStatus>;

export const MediaItem = z.object({
  id: z.string(),
  project_id: z.string(),
  kind: MediaKind,
  model: z.string(),
  prompt: z.string(),
  negative_prompt: z.string().nullable(),
  width: z.number().int(),
  height: z.number().int(),
  frames: z.number().int().nullable(),
  seed: z.number().int(),
  status: z.enum(["queued", "running", "done", "failed", "cancelled"]),
  /** 0 to 1. */
  progress: z.number(),
  /** Jobs ahead of this one on the server. */
  position: z.number().int().nullable(),
  error_code: z.string().nullable(),
  mime: z.string().nullable(),
  size_bytes: z.number().int().nullable(),
  created_at: z.string(),
  finished_at: z.string().nullable(),
});
export type MediaItem = z.infer<typeof MediaItem>;

/** What to make. `confirmed`: the person agreed in the dialog that the description goes to the company server. */
export const MediaCreate = z
  .object({
    kind: MediaKind,
    model: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._:+-]{0,63}$/),
    prompt: z.string().min(1).max(2000),
    negative_prompt: z.string().max(1000).nullable().optional(),
    width: z.number().int().min(64).max(4096),
    height: z.number().int().min(64).max(4096),
    frames: z.number().int().min(1).max(1000).nullable().optional(),
    seed: z.number().int().min(0).max(4294967295).nullable().optional(),
    confirmed: z.boolean(),
  })
  .strict();
export type MediaCreate = z.infer<typeof MediaCreate>;

/** The finished file, to show in the window. */
export const MediaContent = z.object({
  id: z.string(),
  mime: z.enum(["image/png", "image/jpeg", "image/webp", "video/mp4", "video/webm"]),
  data_base64: z.string(),
});
export type MediaContent = z.infer<typeof MediaContent>;

export const MediaSaved = z.object({ path: z.string(), size_bytes: z.number().int() });
export type MediaSaved = z.infer<typeof MediaSaved>;

/* ------------------------------------------------------------------ phones and tablets (ADR 0023) */
/** A paired phone's key, as the link proves it: 64 hex characters. */
export const DeviceId = z.string().regex(/^[0-9a-f]{64}$/);
export const PhoneFirewall = z.enum(["added", "declined", "needed", "not_needed"]);
export type PhoneFirewall = z.infer<typeof PhoneFirewall>;

export const PhonePath = z.enum(["local", "direct", "relay"]);
export type PhonePath = z.infer<typeof PhonePath>;

export const PairedDevice = z.object({
  id: z.string(),
  name: z.string(),
  platform: z.string(),
  paired_at: z.string(),
  last_seen: z.string().nullable(),
  connected: z.boolean(),
  /** How it is connected now (MOB-CONN-04): on this network, direct over the internet, or
   * through the organisation's relay. "direct" and "relay" only with remote access on. */
  path: PhonePath.nullable(),
  projects: z.array(z.string()),
  collections: z.array(z.string()),
});
export type PairedDevice = z.infer<typeof PairedDevice>;

export const Phones = z.object({
  enabled: z.boolean(),
  locked: z.boolean(),
  /** The connector is up and reachable on this network. */
  running: z.boolean(),
  /** On-link addresses the connector found; 0: this computer is not on a network. */
  addresses: z.number().int(),
  /** False while the phone link has just started and not yet found its addresses. */
  addresses_known: z.boolean().default(true),
  firewall: PhoneFirewall,
  /** Remote access can be offered: the organisation names a relay (MOB-RLY-02). */
  remote_available: z.boolean().default(false),
  /** Remote access is on (MOB-CONN-01): off by default, only ever switched on by the user. */
  remote: z.boolean().default(false),
  /** The relays' host names, for the explanation before Remote access is switched on. */
  relay_hosts: z.array(z.string()).default([]),
  devices: z.array(PairedDevice),
});
export type Phones = z.infer<typeof Phones>;

/** How many times phones changed a conversation since AIOS started: the window reloads its lists
 * when the number moves. A number only: no content, no ids. */
export const PhoneChanges = z.object({ chats: z.number().int().nonnegative() });
export type PhoneChanges = z.infer<typeof PhoneChanges>;

export const PairingRequest = z.object({
  request_id: z.string(),
  name: z.string(),
  platform: z.string(),
  /** The 6-digit matching code, shown here and on the phone (MOB-PAIR-04). */
  code: z.string(),
});
export type PairingRequest = z.infer<typeof PairingRequest>;

/** The pairing window. The QR is a PNG picture (data URL): the pairing secret is never text here. */
export const Pairing = z.object({
  state: z.enum(["closed", "open", "waiting"]),
  qr: z
    .string()
    .regex(/^data:image\/png;base64,/)
    .nullable()
    .default(null),
  /** Unix seconds when the window closes. */
  expires_at: z.number().int().nullable().default(null),
  request: PairingRequest.nullable().default(null),
});
export type Pairing = z.infer<typeof Pairing>;

/** What one phone may use: nothing by default (MOB-PAIR-05). */
export const DeviceGrants = z.object({
  projects: z.array(z.string().min(1).max(64)).max(500),
  collections: z.array(z.string().min(1).max(260)).max(500),
});
export type DeviceGrants = z.infer<typeof DeviceGrants>;

/* ------------------------------------------------------------------ bridge */
/** The argument Electron main gives the preload with the platform id (`--aios-platform=linux`). */
export const PLATFORM_ARG = "--aios-platform=";

export interface AiosBridge {
  /** The platform id of this installation, the same as the desktop and Python platform layers
   * ("windows", "macos", "linux"). The UI picks its OS wording with it. Absent in the browser
   * preview. */
  readonly platform?: string;
  system: {
    health(): Promise<Health>;
    status(): Promise<SystemStatus>;
    info(): Promise<SystemInfo>;
    /** System save dialog, then the backend zips the log folder there. Null when cancelled. */
    supportBundle(): Promise<SupportBundle | null>;
    /** Asks the user in a system dialog, then opens a web link in the default browser. True when opened. */
    openLink(url: string): Promise<boolean>;
  };
  setup: {
    status(): Promise<SetupStatus>;
    /** Create the store and the Recovery Package. Fails with `store_exists` the second time. */
    createStore(): Promise<StoreCreated>;
    /** POST /setup/project: the default project, created once while setting up; first run goes on. */
    createProject(): Promise<Completed>;
    complete(): Promise<Completed>;
    /** System folder dialog; null when cancelled. */
    chooseBackupFolder(): Promise<BackupFolder | null>;
    /** System folder dialog for where backups go; null when cancelled. */
    chooseBackupLocation(): Promise<string | null>;
    /** PUT /backup/location: an existing folder, or null for "Set up later". */
    setBackupLocation(path: string | null): Promise<SetupStatus>;
    /** POST /backup: back up now to the chosen location. */
    backup(): Promise<BackupResult>;
    /** POST /recovery-key: the keys are wrapped again under a new recovery key, returned once. */
    newRecoveryKey(): Promise<NewRecoveryKey>;
    /**
     * "Save as a file" (test findings, issue 10): the system Save dialog, then one .txt file with
     * the key where the person chose. AIOS keeps no copy. False when the dialog is cancelled.
     */
    saveRecoveryKey(recoveryKey: string): Promise<boolean>;
    restore(input: RestoreInput): Promise<Restored>;
  };
  settings: {
    get(): Promise<Settings>;
    update(patch: SettingsPatch): Promise<Settings>;
    network(): Promise<AllowlistEntry[]>;
    /** Runs the signed update feed check in main and records the result (a manual check). */
    checkForUpdates(): Promise<Settings>;
    /** "Install when I close AIOS": the signed update installs when AIOS closes. ``scheduled`` is
     * false when there is nothing to install (no update ready, or a development build). */
    installUpdate(): Promise<{ scheduled: boolean }>;
    /** How an update chosen before this start went; null when none was chosen. */
    updateOutcome(): Promise<{ kind: "installed" | "failed"; version: string } | null>;
    /** Asks the model mirror which catalogue it offers (a manual check). */
    checkCatalogue(): Promise<CatalogueCheck>;
    /** What is hidden before a message goes to a cloud AI model. */
    masking(): Promise<MaskingSettings>;
    updateMasking(categories: Record<string, boolean>): Promise<MaskingSettings>;
    /** The better names model, and its download. */
    namesModel(): Promise<NamesModel>;
    downloadNamesModel(): Promise<NamesModel>;
    /** A workspace's "Always hide" (hide) and "Never hide" (allow) lists. */
    maskingTerms(workspaceId: string): Promise<MaskingTerm[]>;
    addMaskingTerm(workspaceId: string, term: string, kind: "hide" | "allow"): Promise<MaskingTerm>;
    removeMaskingTerm(workspaceId: string, termId: string): Promise<void>;
  };
  workspaces: {
    /** Oldest first. */
    list(): Promise<Workspace[]>;
    create(input: WorkspaceCreate): Promise<WorkspaceCreated>;
    rename(id: string, patch: WorkspacePatch): Promise<Workspace>;
  };
  projects: {
    /** ``workspaceId``: only that workspace's projects (the app always gives the current one). */
    list(workspaceId?: string): Promise<Project[]>;
    create(input: ProjectCreate): Promise<Project>;
    update(id: string, patch: ProjectPatch): Promise<Project>;
    remove(id: string): Promise<void>;
    reclassify(id: string, to: Classification): Promise<Reclassified>;
    setCompanyAi(id: string, enabled: boolean, confirmed: boolean): Promise<Project>;
    /** System save dialog, then the backend writes the package. Null when cancelled. */
    exportPackage(id: string, input: ExportPackageInput): Promise<PackageExport | null>;
    /** System open dialog for a .aiosproj file; null when cancelled. */
    choosePackage(): Promise<PickedFile | null>;
    /** ``workspaceId``: the workspace the project goes into. */
    importPackage(path: string, workspaceId?: string): Promise<PackageImport>;
  };
  conversations: {
    list(projectId: string): Promise<Conversation[]>;
    create(projectId: string, title?: string): Promise<Conversation>;
    update(id: string, patch: ConversationPatch): Promise<Conversation>;
    remove(id: string): Promise<void>;
    /** ``resourceId``: which linked resource (Resources page id) when ``to`` is "resource";
     * ``modelId``: which of its models (default: its first). */
    setProvider(
      id: string,
      to: Provider,
      confirmed: boolean,
      resourceId?: string,
      modelId?: string,
    ): Promise<Conversation>;
    messages(id: string): Promise<Message[]>;
    /** `knowledgeIds`: documents from My secure knowledge whose text goes with the question. */
    /** ``allowed``: the person pressed "Allow once" (a linked resource asks every time). */
    /** ``sendOnce``: details the person chose to send as they are, this time only (Review). */
    /** ``mode``: Use my knowledge (F1); "auto" lets AIOS find the documents in the whole library.
     * ``searchId``: the question was searched for first; its results go in front of it. */
    send(
      id: string,
      text: string,
      knowledgeIds?: string[],
      allowed?: boolean,
      sendOnce?: string[],
      mode?: KnowledgeMode,
      searchId?: string,
      /** Files in a conversation (B10): the files of this conversation that go with it. */
      attachmentIds?: string[],
      /** The request the person was shown, with parts of documents (``MaskPreview.prepared_id``). */
      preparedId?: string,
    ): Promise<Exchange>;
    /** Ask the conversation's model what to search the web for. Nothing is searched yet. */
    searchSuggest(
      id: string,
      input: { text: string; searchId?: string; allowed?: boolean; sendOnce?: string[]; knowledgeIds?: string[] },
    ): Promise<SearchSuggestion>;
    /** Search the web for exactly the words the person checked. */
    searchRun(id: string, searchId: string, words: string[]): Promise<SearchRun>;
    /** ``knowledgeIds``: documents to ask it with again (those chosen in the composer).
     * ``searchId``: a new web search for the question, when the earlier pages are gone. */
    regenerate(
      id: string,
      allowed?: boolean,
      knowledgeIds?: string[],
      sendOnce?: string[],
      mode?: KnowledgeMode,
      searchId?: string,
      preparedId?: string,
    ): Promise<Exchange>;
    /** Check every matching file for a question across many files (F11), in the background. */
    startCheck(id: string, messageId: string): Promise<KnowledgeCheck>;
    /** The checks of a conversation: progress and what each found. */
    checks(id: string): Promise<KnowledgeCheck[]>;
    /** Stop a check; what it found is kept. */
    stopCheck(id: string, checkId: string): Promise<KnowledgeCheck>;
    /** Send an answer written from documents to another model too (R3), or keep it back. */
    addAnswer(id: string, messageId: string, added: boolean): Promise<Message>;
    /** The company server could not be reached, or dropped part-way through an answer: move to this
     * computer (never asks) and carry on there. Exactly one of ``partialMessageId`` or ``text``. */
    continueLocally(id: string, input: { partialMessageId: string } | { text: string }): Promise<ContinueExchange>;
    /** What a send, Ask again or move would send to a cloud model, with what is hidden. */
    maskingPreview(id: string, input: MaskPreviewInput): Promise<MaskPreview>;
    /** "Always send in this conversation" (send), "Hide this" (hide), or back to AIOS (null). */
    maskingChoice(id: string, value: string, choice: MaskChoice): Promise<void>;
    /** "Hide this one" (true) for one copy of a name typed in lower case, or send it as written. */
    maskingCopy(id: string, copy: string, hide: boolean): Promise<void>;
    /** What a sent message looked like when it left this computer. */
    maskingRecord(id: string, messageId: string): Promise<MaskRecord>;
    /** GET /conversations/{id}/generation: answering now, its phase and the answer so far. */
    generation(id: string): Promise<GenerationState>;
    /** POST /conversations/{id}/stop: end the answer; the words so far are kept. */
    stop(id: string): Promise<Message>;
    /** GET /conversations/{id}/summary: the earlier part of a long conversation, or null. */
    summary(id: string): Promise<ConversationSummary | null>;
    providers(): Promise<ProvidersStatus>;
  };
  search: {
    /** ``workspaceId``: only that workspace's conversations. */
    query(q: string, workspaceId?: string): Promise<SearchHit[]>;
  };
  /** Add skills to my AI. */
  /** Add resources to my AI: cloud AI models linked with their own API key. */
  resources: {
    list(): Promise<LinkedResource[]>;
    /** Links with the API key on the clipboard (read by Electron main, never by the window). A web
     * search service also takes its search language. */
    link(id: string, monthlyLimit: number | null, language?: string): Promise<LinkedResource>;
    unlink(id: string): Promise<void>;
    /** A new monthly spending limit in the resource's currency; null: no limit. */
    setLimit(id: string, monthlyLimit: number | null): Promise<LinkedResource>;
    /** A web search service's new search language, used from the next search. */
    setLanguage(id: string, language: string): Promise<LinkedResource>;
    /** The web search services a person can link, with list prices and languages. */
    searchServices(): Promise<SearchService[]>;
    /** The providers' list prices on this computer, dated. */
    prices(): Promise<PriceList>;
    /** Try to fetch a newer price list (Check again). */
    checkPrices(): Promise<PriceList>;
    /** Opens a provider's own page (prices or API keys) in the browser. Only provider sites. */
    openPage(url: string): Promise<boolean>;
  };
  skills: {
    list(): Promise<Skills>;
    install(id: string): Promise<InstalledSkill>;
    setEnabled(id: string, enabled: boolean): Promise<InstalledSkill>;
    remove(id: string): Promise<void>;
    /** System open dialog for a .aios-skill file; null when cancelled. */
    chooseFile(): Promise<string | null>;
    /** What the file holds; adds nothing. */
    checkFile(path: string): Promise<SkillFileCheck>;
    installFile(path: string): Promise<InstalledSkill>;
  };
  /** Phones and tablets (ADR 0023): phones paired with this computer reach it over the local
   * network only. The pairing secret never reaches the window: the QR comes as a picture. */
  devices: {
    status(): Promise<Phones>;
    /** A number that moves when a phone changes a conversation (new, sent, answered, stopped). */
    changes(): Promise<PhoneChanges>;
    /** Phone access on or off. Off ends every session; paired phones stay paired. */
    setAccess(enabled: boolean): Promise<Phones>;
    /** Lock: every phone is cut off at once until unlocked (MOB-AVL-02). */
    setLock(locked: boolean): Promise<Phones>;
    /** Remote access on or off (MOB-CONN-01). On needs `confirmed`, set only after the window
     * explained the relay and the person agreed; off never asks. */
    setRemote(enabled: boolean, confirmed?: boolean): Promise<Phones>;
    /** Adds the firewall rule for phones; the system asks for an approval once. */
    addFirewall(): Promise<Phones>;
    removeFirewall(): Promise<Phones>;
    /** Opens a pairing window: a QR picture for two minutes. */
    openPairing(): Promise<Pairing>;
    pairing(): Promise<Pairing>;
    closePairing(): Promise<void>;
    approve(requestId: string, grants: DeviceGrants): Promise<PairedDevice>;
    reject(requestId: string): Promise<void>;
    setPermissions(deviceId: string, grants: DeviceGrants): Promise<void>;
    /** Ends its session now; it stays paired. */
    disconnect(deviceId: string): Promise<void>;
    /** Forgets the phone: it must pair again. */
    remove(deviceId: string): Promise<void>;
  };
  /** Network security: checks only while the skill is added and on; it changes nothing. */
  networkSecurity: {
    state(): Promise<NetworkState>;
    /** Check now; with a finding's id, "Check again" on that finding. */
    check(findingId?: string): Promise<NetworkState>;
    /** The screen was opened: what is new is no longer marked in the menu. */
    seen(): Promise<void>;
    /** The AI model on this computer explains one finding; not a conversation. */
    explain(findingId: string): Promise<NetworkState>;
    /** Deletes every finding and explanation kept. */
    deleteFindings(): Promise<void>;
    /** Administrator mode on or off: Windows asks for the approval; returns at once. */
    setAdmin(on: boolean): Promise<NetworkState>;
    /** Where each program connected over the last 14 days. */
    history(): Promise<NetworkHistory>;
  };
  /** Files in a conversation v1.0: files added straight into a conversation. The text is read on
   * this computer by the backend (R1). The window never passes a path of its own (B3): the picker
   * runs in Electron main, and for a drop or a paste the preload works out the path. */
  attachments: {
    list(conversationId: string): Promise<ChatFile[]>;
    /** The + button's Add files: the system dialog in Electron main; null when cancelled. */
    pick(conversationId: string): Promise<AddedChatFiles | null>;
    /** Dropped or pasted files (File objects from the event); the preload works out each path. */
    add(conversationId: string, files: readonly object[]): Promise<AddedChatFiles>;
    remove(conversationId: string, fileId: string): Promise<void>;
    /** Also keep in My secure knowledge (F10): the library's own add, into Added one by one. */
    keep(conversationId: string, fileId: string): Promise<ChatFile>;
  };
  /** Documents as output v1.0: Save as under an answer (no AI), and documents the AI plans and
   * writes in a conversation, kept encrypted in AIOS until a copy is saved (D1, D5). The save
   * window and printing a PDF run in Electron main; the window never names a path (R7, B14). */
  documents: {
    list(conversationId: string): Promise<WrittenDocument[]>;
    /** The Documents tab of a project (F14), newest first. */
    forProject(projectId: string): Promise<WrittenDocument[]>;
    get(id: string): Promise<WrittenDocument>;
    content(id: string, version?: number): Promise<DocumentContent>;
    progress(id: string): Promise<DocumentProgress>;
    /** The word rule (B7): does this message ask for a document, or a change to one? */
    intent(conversationId: string, text: string): Promise<DocumentIntent>;
    /** The plan (F4, B9); nothing is written yet. */
    plan(conversationId: string, input: DocumentPlanInput): Promise<DocumentPlanResult>;
    /** Allow once for a document (R4). ``sections``: the plan's; none for the range. */
    estimate(conversationId: string, kind: DocumentKind, sections?: number): Promise<DocumentEstimate>;
    /** Change the plan before Write (F4). */
    updatePlan(id: string, plan: DocumentPlanUpdate): Promise<void>;
    /** Write, or Continue after Stop (F5, C11): resolves when it ends. */
    write(id: string, allowed?: boolean, sendOnce?: string[]): Promise<DocumentRun>;
    /** A change by asking (F10): only that part is written again; a new version is kept. */
    change(id: string, text: string, allowed?: boolean, sendOnce?: string[]): Promise<DocumentRun>;
    /** Stop: what is finished is kept, marked Not finished (C11). */
    stop(id: string): Promise<void>;
    /** Deletes the document and all its versions (F11, R13). Saved copies are not touched. */
    remove(id: string): Promise<void>;
    saveTarget(id: string): Promise<DocumentSaveTarget>;
    answerSaveTarget(messageId: string): Promise<DocumentSaveTarget>;
    /** Save a copy (F8): the system save window, then the file. Null when cancelled. */
    saveCopy(id: string, input: DocumentSaveInput): Promise<DocumentSaved | null>;
    /** Save as under an answer (F1): no AI, nothing sent. Null when cancelled. */
    saveAnswer(messageId: string, input: DocumentSaveInput): Promise<DocumentSaved | null>;
    /** Show in folder (F9): only a copy saved in this session. */
    showInFolder(path: string): Promise<void>;
  };
  /** My secure knowledge: documents copied into the encrypted store and read so the AI can use them. */
  knowledge: {
    list(): Promise<KnowledgeDoc[]>;
    /** System open dialog (several files); null when cancelled. */
    chooseFiles(): Promise<string[] | null>;
    /** System folder dialog; null when cancelled. */
    chooseFolder(): Promise<string | null>;
    addFiles(paths: string[], collection?: string): Promise<KnowledgeDoc[]>;
    /** What adding the folder would copy; adds nothing. */
    previewFolder(path: string): Promise<FolderPreview>;
    /** Every file in the folder and its subfolders, as one collection named after the folder. */
    addFolder(path: string): Promise<KnowledgeDoc[]>;
    /** Read the encrypted copy again. */
    retry(id: string): Promise<KnowledgeDoc>;
    /** Removes the copy only; the original file is never touched. */
    remove(id: string): Promise<void>;
    /** How many files are at each stage: one bar for the whole library (F10). */
    progress(): Promise<LibraryProgress>;
    /** Collections, and whether Auto may use each (R11). */
    collections(): Promise<KnowledgeCollectionInfo[]>;
    /** Leave a collection out of automatic use, or use it again. Chosen files still work. */
    setAutoUse(name: string, autoUse: boolean): Promise<KnowledgeCollectionInfo[]>;
    /** A document's private details, each in its sentence. */
    privateDetails(id: string): Promise<KnowledgeDetails>;
    /** Hide a value in the whole document (true), do not hide it (false), or as AIOS found it. */
    correctDetail(id: string, value: string, hidden: boolean | null): Promise<KnowledgeDetails>;
    /** Release a held-back document, or keep a document on this computer. */
    setLinkedDocument(id: string, change: { released?: boolean; kept?: boolean }): Promise<KnowledgeDoc>;
    /** Security levels: the five levels for the picker, and which can be chosen (F1, F13, C19). */
    levels(): Promise<SecurityLevels>;
    /** A collection's level (F2, F3). Raising takes effect at once; lowering needs `confirmed`, set
     * after the window asked (R12). Documents keep their own level, except those in `removeOwn`
     * (ids): the person chose it for each one, and that needs `confirmed` too. */
    setCollectionLevel(name: string, level: SecurityLevel, confirmed?: boolean, removeOwn?: string[]): Promise<KnowledgeCollectionInfo[]>;
    /** Raise one document above its collection, or put it back with null (F5, R13). */
    setDocLevel(id: string, level: SecurityLevel | null, confirmed?: boolean): Promise<KnowledgeDoc>;
    /** The search model for meaning search, and how far the library is indexed. */
    searchModel(): Promise<SearchModel>;
    /** Download the pinned search model (about 120 MB) through the network door. */
    downloadSearchModel(): Promise<SearchModel>;
    /** Where a file dropped on the page is on this computer ("" when it is not a file there). */
    pathOf(file: object): string;
    /** Save to my knowledge (v1.1): what the save window shows; the local AI writes the summary.
     * Stores nothing (R14). ``messageId``: one answer (F19). */
    savedDraft(conversationId: string, messageId?: string): Promise<SavedDraft>;
    /** Save, or Update the earlier save (B21). */
    save(input: SavedInput): Promise<SavedResult>;
    saved(docId: string): Promise<SavedResult>;
    /** Edit a saved result's title or summary in the library (F24). */
    editSaved(docId: string, patch: SavedPatch): Promise<SavedResult>;
    /** How many saved results name a document as a source: said before it is removed (C16). */
    savedLinks(docId: string): Promise<number>;
  };
  evidence: {
    list(projectId?: string): Promise<EvidenceEvent[]>;
    status(): Promise<EvidenceStatus>;
    stream(): Promise<EvidenceStream>;
    /** Signed checkpoints, oldest first; empty until the writer has made one. */
    checkpoints(): Promise<EvidenceCheckpoint[]>;
    /** System save dialog, then the evidence writer builds and signs the bundle. Null when cancelled. */
    export(input: EvidenceExportInput): Promise<EvidenceExport | null>;
  };
  models: {
    catalogue(): Promise<Catalogue>;
    installed(): Promise<InstalledModel[]>;
    /** System open dialog for a .gguf file; null when cancelled. */
    chooseFile(): Promise<PickedFile | null>;
    importFile(path: string, entryId: string | null): Promise<InstalledModel>;
    /** Model files that came with the installer (offline package), waiting to be checked. */
    packageFiles(): Promise<PackageFile[]>;
    /** Checks one of them like an import and installs it; a file that fails is deleted. */
    installPackageFile(fileName: string): Promise<InstalledModel>;
    download(entryId: string): Promise<void>;
    /** Downloads in progress, paused, failed or just finished. */
    downloads(): Promise<DownloadState[]>;
    pauseDownload(entryId: string): Promise<DownloadState>;
    resumeDownload(entryId: string): Promise<DownloadState>;
    /** Stops the download and deletes what was received. */
    cancelDownload(entryId: string): Promise<void>;
    remove(id: string): Promise<void>;
    hardware(refresh: boolean): Promise<Hardware>;
    engine(): Promise<EngineStatus>;
    /** POST /engine/start: start the engine with this installed model loaded (Setting up). */
    startEngine(modelId: string): Promise<EngineStatus>;
    /** Starts the engine with the default model if needed and times a short answer. */
    benchmark(): Promise<BenchmarkRun>;
  };
  /** Speak instead of typing: turned into text on this computer (ADR 0016). */
  voice: {
    status(): Promise<VoiceStatus>;
    /** Downloads the speech model unless it is here or on its way (setup, Settings > Voice). */
    downloadModel(): Promise<VoiceStatus>;
    /**
     * Starts the speech engine if needed. `languages`: the computer's, used while none are chosen
     * in Settings. Fails with `voice_not_built`, `voice_no_model` or `voice_failed`.
     */
    start(languages?: string[]): Promise<VoiceSession>;
    /** About 250 ms of audio; returns at once with the words so far. */
    audio(sessionId: string, pcm: Uint8Array): Promise<VoiceText>;
    /** Turns the rest into text and returns all of it. */
    finish(sessionId: string): Promise<VoiceFinished>;
    /** Throws away what was heard. */
    cancel(sessionId: string): Promise<void>;
    /** Turning a recording into text (the Voice notes skill): fails with `skill_not_enabled` while it is off. */
    recordingStart(seconds: number, languages?: string[]): Promise<VoiceRecording>;
    /** The next part of the decoded recording, up to 30 s; returns at once with the progress. */
    recordingAudio(recordingId: string, pcm: Uint8Array): Promise<VoiceRecording>;
    /** All of it has been sent. */
    recordingEnd(recordingId: string): Promise<VoiceRecording>;
    recordingProgress(recordingId: string): Promise<VoiceRecording>;
    /** Stops; the text written so far is kept. */
    recordingStop(recordingId: string): Promise<VoiceRecording>;
    /** The text, once done or stopped; the job ends and Activity records where it went. */
    recordingTake(recordingId: string, target: VoiceRecordingTarget): Promise<VoiceFinished>;
    /** Throws the text away. */
    recordingDiscard(recordingId: string): Promise<void>;
  };
  /** Pictures and short videos made on the company's GPU server (R-7), kept per project. */
  media: {
    status(): Promise<MediaStatus>;
    /** Newest first; jobs still running are checked with the server. */
    list(projectId: string): Promise<MediaItem[]>;
    /** Fails with `confirmation_required` unless confirmed (or the project uses the company server). */
    create(projectId: string, input: MediaCreate): Promise<MediaItem>;
    get(id: string): Promise<MediaItem>;
    content(id: string): Promise<MediaContent>;
    cancel(id: string): Promise<MediaItem>;
    /** System save dialog, then the backend writes a copy there. Null when cancelled. */
    save(id: string): Promise<MediaSaved | null>;
    remove(id: string): Promise<void>;
  };
}

/** IPC channel names; main registers exactly these. */
export const Channels = {
  invoke: "aios:invoke",
} as const;

/**
 * The error code of a failed bridge call: the backend's `{"error": code}`, or `backend_<status>`.
 * Electron wraps errors thrown in main ("Error invoking remote method …: Error: store_exists"),
 * so the code is the last word of the message.
 */
export function errorCode(err: unknown): string {
  const message = err instanceof Error ? err.message : String(err);
  return /([a-z][a-z0-9_]*)\s*$/.exec(message)?.[1] ?? "unknown_error";
}
