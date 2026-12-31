/**
 * Data model for the AIOS MVP prototype.
 * Mirrors MVP specification sections 9.1 (chats.db), 9.2 (Evidence Wire Format v1),
 * 9.4 (Recovery Package v1), 9.5 (Project Package v1) and 9.6 (Model Catalogue v1).
 * Field names follow the specification so the prototype maps onto the real schema.
 */

export type Classification = 'restricted' | 'internal' | 'public'
export type ClassificationSource = 'project' | 'import' | 'review'
/** 'resource': a cloud AI model linked on the Resources page (DeepSeek V4 first). */
export type ProviderType = 'local' | 'company' | 'resource'
import type { AnswerKnowledge, KnowledgePrivate, Source } from '@aios/bridge-contract'

export type { AnswerKnowledge, Source }

export type MessageRole = 'user' | 'assistant'
export type MessageStatus = 'complete' | 'partial' | 'error' | 'stopped' | 'streaming'
export type ModelTier = 'small' | 'medium' | 'large'
export type EngineBuild = 'cpu' | 'vulkan' | 'metal'

/** A set of projects the menu switches between. Nothing in one workspace shows in another. */
export interface Workspace {
  id: string
  name: string
  created_at: string
  updated_at: string
}

export interface Project {
  id: string
  /** The workspace the project and its conversations belong to. */
  workspace_id: string
  name: string
  classification: Classification
  classification_source: ClassificationSource
  /** Set on a reviewed lower-class copy; points at the original project. */
  derived_from_project_id?: string
  /** "Use Company AI for new conversations in this project". Only meaningful while the provider flag is on. */
  company_ai_enabled: boolean
  archived: boolean
  created_at: string
  updated_at: string
}

export interface Conversation {
  id: string
  project_id: string
  title: string
  classification_effective: Classification
  classification_source: ClassificationSource
  provider_mode: ProviderType
  current_provider: ProviderType
  model_id: string | null
  archived: boolean
  created_at: string
  updated_at: string
  /** Preview text for lists. */
  last_message_preview?: string
  /** Points where the conversation moved between providers; drawn as dividers. */
  moves?: ProviderDivider[]
  /** Search the web, on for this conversation only (F1). Missing: off. */
  web_search?: boolean
  /** Saved to My secure knowledge (v1.1 F22): when, and how many messages came after (F23). */
  saved?: { doc_id: string; at: string; newer: number } | null
}

export interface ProviderDivider {
  to: ProviderType
  at: string
  /** A move to a linked cloud model names the model (Option 1). */
  model_id?: string | null
  model_name?: string | null
}

export interface Message {
  id: string
  conversation_id: string
  role: MessageRole
  content: string
  classification_effective: Classification
  classification_source: ClassificationSource
  status: MessageStatus
  provider: ProviderType
  model_id: string | null
  prompt_tokens: number
  completion_tokens: number
  /** An answer from a linked cloud model: estimated cost in US dollars at the provider's list price. */
  cost?: number | null
  /** Sent to a cloud AI model: private details hidden from it, and those sent as they are. */
  hidden?: number | null
  sent_as_is?: number | null
  /** Parts of documents that went with it to a linked AI model. */
  parts_sent?: number | null
  /** An answer that used the web (F7): the service, the words searched and the pages the AI read. */
  web?: { service: string; searches: number; words: string[]; sources: Array<{ title: string; url: string }>; pages_kept?: boolean } | null
  created_at: string
  /** The evidence event has not been acknowledged by the writer yet (outbox replay pending). */
  evidence_pending?: boolean
  /** Sequence number of the request event once acknowledged. */
  evidence_seq?: number
  /** A provider divider is drawn above this message. */
  divider_before?: ProviderDivider
  /** Previous answer versions kept after regenerate (assumption A-03). */
  previous_versions?: string[]
  /** True while "Preparing context" is shown for this answer. */
  preparing?: boolean
  /** Local continuation was offered for this partial answer. */
  continuation_offered?: boolean
  /** This answer continues a partial answer locally; points at the partial message. */
  continued_from?: string
  /** An answer from My secure knowledge: its kind and how much of the library was searched. */
  knowledge?: AnswerKnowledge | null
  /** The passages it was written from (file and place), each with its number. */
  sources?: Source[]
  /** This answer saved on its own to My secure knowledge (v1.1 F19). */
  saved_doc_id?: string | null
  /** Files in a conversation: on a question, the files it was asked with (F7) and what the answer
   * was given from each (F8). A file removed since has no id (C19). */
  files?: MessageFile[]
  /** Documents as output: the card under this answer (F6), which version it shows (F11), a line
   * left where a deleted document was (R13), and what Create a document asked for (F3). */
  document_id?: string | null
  document_version?: number | null
  document_deleted?: boolean
  asked_for?: 'document' | 'workbook' | 'presentation' | null
}

export interface MessageFile {
  file_id: string | null
  name: string
  kind: string
  /** "Read in full", "pages 7, 8 and 12 of 42", or why it was not used. */
  read: string
}

export interface Summary {
  id: string
  conversation_id: string
  covers_until_message_id: string
  content: string
  classification_effective: Classification
  classification_source: ClassificationSource
  model_id: string
  provider: ProviderType
  created_at: string
}

export interface DeviationApproval {
  reviewer: string
  date: string
  quality_threshold_result: string
}

export interface CatalogueEntry {
  entry_id: string
  name: string
  tier: ModelTier
  upstream_model: string
  upstream_revision: string
  /** null for a third-party GGUF whose upstream publishes no safetensors (catalogue v1). */
  source_weight_digest: string | null
  conversion_tool: string
  conversion_version: string
  quantisation_method: string
  artifact_digest: string
  size_bytes: number
  file_name: string
  licence: string
  licence_reference: string
  publisher: string
  pipeline: 'own' | 'third-party'
  deviation_approval?: DeviationApproval
  context_length: number
  min_ram_gb: number
  min_vram_gb: number
  mirror_url: string
  /** Short human description shown in the model manager. */
  description: string
  /** The entry this one is a newer version of, when it is one. */
  replaces?: string
  /** When the catalogue first listed it. */
  released_at?: string
  /** One plain sentence on what is better, shown when it is offered as an update. */
  whats_new?: string
}

export interface InstalledModel {
  id: string
  catalogue_entry_id: string
  name: string
  file_path: string
  artifact_digest: string
  size_bytes: number
  context_length: number
  licence: string
  tier: ModelTier
  installed_at: string
  source: 'download' | 'offline'
}

export type DownloadStatus = 'queued' | 'downloading' | 'paused' | 'verifying' | 'failed' | 'done'

export interface DownloadState {
  entry_id: string
  status: DownloadStatus
  received_bytes: number
  total_bytes: number
  speed_bps: number
  error?: string
  /** 'damaged' means the file failed its check and was removed; the download starts again from zero. */
  error_kind?: 'connection' | 'damaged' | 'no_space'
  /** The connection is down and AIOS is asking again by itself (it gives up after 10 minutes). */
  retrying?: boolean
  started_at: string
}

export interface Benchmark {
  model_id: string
  engine: EngineBuild
  tokens_per_second: number
  time_to_first_token_ms: number
  run_at: string
}

export interface Hardware {
  cpu: string
  cores: number
  ram_gb: number
  gpu?: { name: string; vram_gb: number; driver_ok: boolean }
  free_disk_gb: number
  os: string
  recommended_tier: ModelTier | null
  /** The one model AIOS suggests for this computer (catalogue entry id); null below the minimum. */
  recommended_entry_id?: string | null
  benchmark?: Benchmark
  /** Memory type and speed, e.g. "DDR5-5600", when the firmware says. */
  memory?: string | null
  /** The graphics processor shares the system memory (Apple silicon): no memory of its own. */
  unified_memory?: boolean
  /** How each catalogue model runs here, worked out by the backend. The app only shows it. */
  models?: ModelFit[]
}

export interface ModelFit {
  entry_id: string
  fit: 'well' | 'slowly' | 'no'
  runs_on: 'card' | 'split' | 'processor' | null
  reason: 'disk' | 'memory' | 'slow' | 'first_word' | 'minimum' | null
  tokens_per_second: number | null
  first_word_s: number | null
  measured: boolean
}

export type EventType =
  | 'install'
  | 'store_created'
  | 'recovery_package_written'
  | 'recovery_key_issued'
  | 'model_installed'
  | 'model_deleted'
  | 'project_created'
  | 'project_reclassified'
  | 'project_deleted'
  | 'conversation_created'
  | 'conversation_deleted'
  | 'request'
  | 'provider_changed'
  | 'export'
  | 'import'
  | 'restore'
  | 'continuation'
  | 'key_rotation'
  | 'refusal'
  | 'disclosure_confirmed'
  | 'shutdown'
  /* Added on 12 November 2026 for knowledge, skills and resources. Proposed; the wire-format owner has to agree them. */
  | 'knowledge_added'
  | 'knowledge_removed'
  /* Whole-library spec v1.0 (8 December 2026). Proposed, like the ones above. */
  | 'knowledge_used'
  | 'knowledge_scope_changed'
  | 'knowledge_held'
  | 'knowledge_released'
  | 'knowledge_sent'
  | 'knowledge_check_started'
  | 'knowledge_check_ended'
  /* Document masking specs v1.0: the names model. Proposed, like the ones above. */
  | 'names_model_download_started'
  /* My secure knowledge v1.1 (Save to my knowledge). Proposed, like the ones above. */
  | 'knowledge_saved'
  | 'knowledge_saved_edited'
  /* Security levels v1.0 (R15). Proposed, like the ones above. */
  | 'knowledge_level_changed'
  /* Files in a conversation v1.0 (B14). Proposed, like the ones above. */
  | 'file_added'
  | 'file_used'
  | 'file_removed'
  /* Documents as output v1.0 (R12). Proposed, like the ones above. */
  | 'document_created'
  | 'document_changed'
  | 'document_exported'
  | 'document_deleted'
  | 'skill_installed'
  | 'skill_removed'
  | 'resource_linked'
  | 'resource_unlinked'
  | 'disclosure'
  /* One search sent to the linked web search service (ADR 0019): never the words. */
  | 'web_search'
  /* Pictures and videos made on the company server (R-7). Proposed, like the ones above. */
  | 'media_requested'
  | 'media_completed'
  | 'media_exported'
  | 'media_deleted'
  /* A recording turned into text on this computer (the Voice notes skill). Proposed, like the ones above. */
  | 'recording_transcribed'
  /* A skill that keeps findings (Network security): switched on or off, findings deleted. Proposed, like the ones above. */
  | 'skill_turned_on'
  | 'skill_turned_off'
  | 'skill_findings_deleted'

export interface EvidenceEvent {
  seq: number
  format_version: 1
  stream_id: string
  epoch: number
  ts: string
  event_type: EventType
  actor: 'user' | 'app' | 'operator'
  project_id?: string
  conversation_id?: string
  provider?: ProviderType
  model_digest?: string
  input_commitment?: string
  output_commitment?: string
  prev_hash: string
  event_hash: string
  /** Per-type payload. Never content. */
  payload?: Record<string, string | number | boolean | null>
  /** Still in the outbox, awaiting the writer's acknowledgement. */
  pending?: boolean
}

export interface Checkpoint {
  id: string
  stream_id: string
  epoch: number
  seq_from: number
  seq_to: number
  root_hash: string
  signer_key_id: string
  signature: string
  created_at: string
}

export interface EvidenceStream {
  stream_id: string
  device_id: string
  epoch: number
  signer_key_id: string
  prior_tip_hash?: string
  created_at: string
}

export interface AllowlistEntry {
  /** The backend's id for the entry (desktop app). */
  id?: string
  host: string
  purpose: string
  /** 'search': a web search service, open only while it is linked and web search is allowed. */
  kind: 'fixed' | 'configured' | 'linked' | 'search'
  enabled: boolean
}

export interface Settings {
  update_check: boolean
  catalogue_check: boolean
  safe_mode_cpu: boolean
  /** Web search for the whole app (R1). Missing (an older backend): on. */
  allow_web_search?: boolean
  default_model_id: string | null
  /** Voice: the languages the person speaks, main first (Whisper codes). Null until chosen. */
  voice_languages: string[] | null
  /** My secure knowledge used automatically (whole-library spec R12). Missing: on. */
  knowledge_auto?: boolean
  last_update_check: string | null
  last_catalogue_check: string | null
  update_available: { version: string; size_bytes: number } | null
  app_version: string
  catalogue_version: string
  schema_version: number
  /** Folder the user chose for backups (decision D3). Null until chosen. */
  backup_location: string | null
  last_backup_at: string | null
  last_backup_size: number | null
  /** When the current recovery key was shown. A new key can be created while the installation works (D4). */
  recovery_key_issued_at: string | null
}

export type EngineState =
  | 'not_started'
  | 'no_model'
  | 'loading'
  | 'ready'
  | 'generating'
  | 'idle_unloaded'
  | 'failed'

export interface Health {
  backend: 'ok' | 'starting' | 'down'
  engine: EngineState
  engine_build: EngineBuild
  loaded_model_id: string | null
  writer: 'ok' | 'unavailable'
  evidence_pending: number
  company: { enabled: boolean; reachable: boolean; base_url: string; model_name: string }
}

export interface SearchHit {
  message_id: string
  conversation_id: string
  project_id: string
  snippet: string
  created_at: string
  role: MessageRole
}

export interface ExportResult {
  file_name: string
  size_bytes: number
  path: string
  checksum: string
  /** Null until the evidence writer has appended the export event. */
  evidence_seq: number | null
}

export interface ImportResult {
  project_id: string
  project_name: string
  conversations: number
  messages: number
  summaries: number
  warnings: string[]
  remapped: boolean
}

export interface EvidenceExportResult {
  file_name: string
  path: string
  size_bytes: number
  stream_id: string
  epoch_range: [number, number]
  first_seq: number
  last_seq: number
  expected_tip: string
  signer_key_ids: string[]
  checkpoint_ids: string[]
  custody: string
  exported_at: string
  scope: string
}

export type ToastKind = 'info' | 'success' | 'caution' | 'deny'

export interface Toast {
  id: string
  kind: ToastKind
  title: string
  description?: string
  action?: { label: string; href?: string; onClick?: () => void }
  duration?: number
}

export type GenerationPhase = 'loading_engine' | 'preparing' | 'streaming'

export interface Generation {
  conversation_id: string
  message_id: string
  phase: GenerationPhase
  provider: ProviderType
}

export interface BackupResult {
  path: string
  size_bytes: number
  at: string
  conversations: number
}

export interface UpdateNotice {
  kind: 'installed' | 'failed'
  version: string
}

/** Where the first-run wizard was when the app last closed (decision D13). */
export interface SetupProgress {
  step: number
  /** The step by name. Missing (saved by an older version): `step` counts the steps of that version. */
  stepId?: string
  /** The key was shown but the user had not confirmed saving it. A new key is issued on return. */
  keyShownUnconfirmed: boolean
}

/* ------------------------------------------------------------------ */
/* My secure knowledge, skills and resources (12 November 2026)         */
/* ------------------------------------------------------------------ */

export type KnowledgeStatus = 'copying' | 'waiting' | 'reading' | 'ready' | 'failed'
/** The stage shown beside a file (whole-library spec F10). */
export type KnowledgeStage = 'waiting' | 'reading' | 'ready' | 'summarised' | 'read_in_full' | 'failed'

/** One document AIOS holds an encrypted copy of. The original file is never moved or changed. */
export interface KnowledgeDoc {
  id: string
  name: string
  /** "PDF", "Word", "Excel"... as a person would say it. */
  kind: string
  size_bytes: number
  pages?: number
  /** The folder it came in with, or "Added one by one". */
  collection: string
  /** Where the original still is. */
  origin: string
  added_at: string
  status: KnowledgeStatus
  stage?: KnowledgeStage
  /** Why it could not be read, in a sentence, when status is "failed". */
  problem?: string
  /** The original file's date, the document's own date and the version in its name. */
  file_date?: string
  doc_date?: string
  version?: string
  /** The local model reads each document once, part by part, in the background: whether it
   * has read all of it, and how many parts of how many. */
  read_in_full?: boolean
  parts_read?: number
  parts?: number
  /** A saved conversation or answer (v1.1 F20): where it came from. */
  saved?: {
    kind: 'conversation' | 'answer'
    project_id?: string | null
    project_name: string
    conversation_id?: string | null
    conversation_title: string
    message_id?: string | null
    conversation_deleted: boolean
    covers: number
  }
  /** Its private details, and whether it may go to a linked AI model (Document masking). */
  private?: KnowledgePrivate
  /** Security levels (F5, R3): the level that counts, and its own level when it was raised
   * above its collection (null: Same as the collection). */
  level?: 'top_secret' | 'secret' | 'confidential' | 'restricted' | 'general_release'
  own_level?: 'top_secret' | 'secret' | 'confidential' | 'restricted' | 'general_release' | null
}

export interface SkillEntry {
  id: string
  name: string
  /** What it lets you do, in one line. */
  line: string
  /** A fuller sentence for the detail view. */
  detail: string
  category: 'Writing' | 'Documents' | 'Numbers' | 'Voice' | 'Languages' | 'Images' | 'Security'
  publisher: string
  licence: string
  open_source: boolean
  size_bytes: number
  version: string
  /** What the skill is allowed to use. Shown before it is added. */
  uses: string[]
  /** An example of asking for it. */
  example: string
  /** Comes with every AIOS; cannot be removed. */
  included?: boolean
  /** Added from a .aios-skill file. */
  own?: boolean
  /** False: listed, but it cannot be added in this build yet. */
  available?: boolean

  /* The rest apply to a skill that is not used by asking and has a screen of its own (Network security). */

  /** The title of the example box on its card. "Try asking" when missing. */
  example_label?: string
  /** Its code ships inside AIOS, so nothing is downloaded when it is added: no size and no download step. */
  bundled?: boolean
  /** What it never does. Listed in the review, under "It never". */
  never?: string[]
  /** What it keeps and for how long, in one sentence. Shown in the review. */
  keeps?: string
  /** Its own screen. The menu shows a line for it while the skill is added. */
  page?: { to: string; open_label: string }
  /** What removing it does, in the Remove dialog. */
  removal?: string
}

export interface InstalledSkill {
  id: string
  installed_at: string
  enabled: boolean
}

export type ResourceKind = 'model' | 'video' | 'search'

export interface ResourceEntry {
  id: string
  kind: ResourceKind
  name: string
  provider: string
  /** The provider's short name: "See Moonshot’s prices". */
  short: string
  /** What it is good for, in one line. */
  line: string
  good_for: string[]
  /** Where the provider is based: "the United States". */
  based: string
  /** The key the person brings: "Anthropic API key". */
  key: string
  /** Where the person makes that key: "the Claude Console". The page itself is in the price list. */
  console: string
}

/** A linked resource a conversation can be moved to (not a video resource). */
export const isChatResource = (r: { kind?: string }) => r.kind !== 'video' && r.kind !== 'search'

/** A linked web search service (Staan, Brave Search). */
export const isSearchResource = (r: { kind?: string }) => r.kind === 'search'

/** One model of a linked resource (Claude Opus, GPT-6.2 Sol, ...) with its usage this month. */
export interface ResourceModel {
  id: string
  name: string
  tokens_in: number
  tokens_out: number
  uses: number
  price_in: number | null
  price_out: number | null
  spent: number
}

/** The models a person can pick at a linked resource: its list, or its one model. */
export function resourceModels(r: { model_id?: string; name?: string; models?: ResourceModel[] }): { id: string; name: string }[] {
  if (r.models?.length) return r.models
  return r.model_id ? [{ id: r.model_id, name: r.name ?? r.model_id }] : []
}

/** The linked chat resource that answers with ``modelId``, if any. */
export function resourceForModel<T extends { kind?: string; model_id?: string; name?: string; models?: ResourceModel[] }>(list: T[], modelId: string | null | undefined): T | undefined {
  if (!modelId) return undefined
  return list.find((r) => isChatResource(r) && resourceModels(r).some((m) => m.id === modelId))
}

export interface LinkedResource {
  id: string
  /** The resource's name and the model it answers with, from the backend. */
  name?: string
  model_id?: string
  linked_at: string
  /** Monthly spending limit in `currency` (US dollars when missing); null means none was set. */
  monthly_limit: number | null
  /** This month: tokens x the company's price per million tokens (0 while no price is set). */
  spent: number
  uses: number
  /** This calendar month: tokens read and written, as the provider reported them. */
  tokens_in?: number
  tokens_out?: number
  /** The company's price per million tokens; null: not set. */
  price_in?: number | null
  price_out?: number | null
  /** "chat" (missing: chat), "video": makes videos in Images & video, or "search": a web search
   * service (uses = searches; spent = this month's searches at list price, free part included). */
  kind?: 'chat' | 'video' | 'search'
  currency?: 'EUR' | 'USD'
  /** A web search service, this month: searches, and what is left to pay above the free part. */
  searches?: number
  to_pay?: number
  /** A web search service's search language: its code and name. */
  language?: string | null
  language_name?: string | null
  /** This calendar month, a video resource: videos made and their seconds. */
  videos?: number
  video_seconds?: number
  /** A chat resource's models (the first is its default), with usage and price each. */
  models?: ResourceModel[]
}

/** The providers' own list prices in US dollars per million tokens (Option 1): AIOS adds nothing. */
export interface ModelPrice {
  id: string
  name: string
  price_in: number
  price_out: number
}

export interface ProviderPrices {
  /** The resource id: claude, chatgpt, ... */
  id: string
  provider: string
  /** The provider's own price page, and where the person makes an API key. */
  prices_url: string
  keys_url: string
  keys_site: string
  /** The model the list row shows; null: no list price (Perplexity). */
  headline: string | null
  note: string | null
  models: ModelPrice[]
}

/** A web search service a person can link (Staan, Brave Search), at its list price. */
export interface SearchService {
  id: string
  name: string
  company: string
  host: string
  currency: 'EUR' | 'USD'
  /** One search with page text. */
  price: number
  /** Given free each month, in `currency`. */
  free: number
  /** The monthly limits to choose from; the first is the free part. */
  limits: number[]
  languages: Array<{ code: string; name: string }>
  default_language: string
  /** YYYY-MM-DD */
  checked: string
}

export interface PriceList {
  /** YYYY-MM-DD */
  checked: string
  /** More than 30 days old and no newer list could be fetched. */
  stale: boolean
  providers: ProviderPrices[]
}

/* ---------------- Network security: what its screen shows ---------------- */
/*
 * The backend sends codes and data (@aios/bridge-contract NetworkState); features/network-security/view.ts
 * words them into these shapes, so every sentence the screen shows is written in one place.
 */

/** A value that could not be read. Never a blank, never a guess. */
export type Checked<T> = T | null

export type NetworkPlace = 'internet' | 'local_network'

export interface NetworkAddress {
  address: string
  port: number
  place: NetworkPlace
}

/** One line of "What AIOS saw". */
interface SeenProgram {
  /** The line's id; a finding points at it in `rows`. */
  id: string
  /** What a person would call it: the service it runs, or the program. */
  name: string
  /** The program's file. */
  file: string
  /** Who published it, in words: a name, "No publisher named", or "Could not check". */
  publisher: string
  /** Its folder, or "Could not check". */
  folder: string
  /** Null: 14 days ago or more (nothing older is kept). */
  first_seen: string | null
  last_seen: string
}

export interface ConnectedProgram extends SeenProgram {
  addresses: NetworkAddress[]
  /** Addresses beyond those listed. */
  more: number
}

export interface ListeningProgram extends SeenProgram {
  port: number
  scope: 'this_computer' | 'network'
}

export interface FirewallProfile {
  network: 'domain' | 'private' | 'public'
  on: Checked<boolean>
}

export interface SharedFolder {
  id: string
  name: string
  path: string
  share_access: Checked<string>
  file_access: Checked<string>
}

export interface UncheckedItem {
  id: string
  what: string
  why: string
}

export interface NetworkSnapshot {
  checked_at: string
  connected: ConnectedProgram[]
  listening: ListeningProgram[]
  firewall: FirewallProfile[]
  /** Null: which folders are shared could not be read. */
  shares: Checked<SharedFolder[]>
  /** Other makers' firewalls that are on. Null: could not be read. */
  other_firewalls: Checked<string[]>
  unchecked: UncheckedItem[]
}

export type FindingLabel = 'new' | 'changed' | 'listening' | 'firewall_off' | 'unchecked'

/** What a finding is about, for its icon. */
export type FindingSubject = 'program' | 'listening' | 'firewall' | 'share' | 'sign_in' | 'files' | 'pattern'

export interface NetworkFinding {
  id: string
  label: FindingLabel
  subject: FindingSubject
  /** One sentence: what was seen. */
  sentence: string
  first_step: string
  facts: { k: string; v: string; mono?: boolean }[]
  first_seen: string
  last_seen: string
  why: string
  certain: string
  not_verified: string
  steps: string[]
  /** The lines of "What AIOS saw" this finding is about. */
  rows: string[]
}
