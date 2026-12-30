/**
 * Display metadata for Evidence Wire Format v1 event types, used only by the
 * "Verification details" depth of Activity: label, icon, and a one-line
 * context summary built from the content-free payload. Engineering vocabulary
 * is allowed here; the plain view takes its words from `describeEvent`.
 */
import type { LucideIcon } from 'lucide-react'
import {
  Archive,
  ArrowRightLeft,
  Database,
  Download,
  FileAudio,
  FileDown,
  FileText,
  FileUp,
  FolderMinus,
  FolderPlus,
  GitBranch,
  KeyRound,
  MessageSquare,
  MessageSquareX,
  Package,
  Power,
  RotateCcw,
  Shield,
  ShieldAlert,
  Trash2,
} from 'lucide-react'
import type { Classification, EventType, EvidenceEvent } from '@/lib/types'
import { formatBytes, pluralise } from '@/lib/format'
import { shortHash } from '@/lib/hash'
import { CLASS_META, levelLabel } from '@/components/ui/chips'

export interface EventMeta {
  label: string
  icon: LucideIcon
}

export const EVENT_META: Record<EventType, EventMeta> = {
  request: { label: 'Request', icon: MessageSquare },
  model_installed: { label: 'Model installed', icon: Download },
  model_deleted: { label: 'Model deleted', icon: Trash2 },
  project_created: { label: 'Project created', icon: FolderPlus },
  project_reclassified: { label: 'Class changed', icon: Shield },
  project_deleted: { label: 'Project deleted', icon: FolderMinus },
  conversation_created: { label: 'Conversation created', icon: MessageSquare },
  conversation_deleted: { label: 'Conversation deleted', icon: MessageSquareX },
  provider_changed: { label: 'Provider changed', icon: ArrowRightLeft },
  export: { label: 'Export', icon: FileDown },
  import: { label: 'Import', icon: FileUp },
  restore: { label: 'Restore', icon: RotateCcw },
  continuation: { label: 'Continuation', icon: GitBranch },
  key_rotation: { label: 'Key rotation', icon: KeyRound },
  refusal: { label: 'Refusal', icon: ShieldAlert },
  disclosure_confirmed: { label: 'Disclosure confirmed', icon: ShieldAlert },
  install: { label: 'Install', icon: Package },
  store_created: { label: 'Store created', icon: Database },
  recovery_package_written: { label: 'Recovery package written', icon: Archive },
  recovery_key_issued: { label: 'Recovery key issued', icon: KeyRound },
  shutdown: { label: 'Shutdown', icon: Power },
  knowledge_added: { label: 'Knowledge added', icon: FileUp },
  knowledge_removed: { label: 'Knowledge removed', icon: Trash2 },
  knowledge_used: { label: 'Knowledge used', icon: Database },
  knowledge_scope_changed: { label: 'Knowledge scope changed', icon: Database },
  knowledge_held: { label: 'Document held back', icon: Database },
  knowledge_released: { label: 'Document released', icon: Database },
  knowledge_sent: { label: 'Parts of documents sent', icon: Database },
  knowledge_check_started: { label: 'Knowledge check started', icon: Database },
  knowledge_check_ended: { label: 'Knowledge check ended', icon: Database },
  names_model_download_started: { label: 'Names model download started', icon: Download },
  knowledge_saved: { label: 'Knowledge saved', icon: Database },
  knowledge_saved_edited: { label: 'Saved result edited', icon: Database },
  knowledge_level_changed: { label: 'Security level changed', icon: Database },
  file_added: { label: 'File added', icon: FileUp },
  document_created: { label: 'Document written', icon: FileText },
  document_changed: { label: 'Document changed', icon: FileText },
  document_exported: { label: 'Document copy saved', icon: FileDown },
  document_deleted: { label: 'Document deleted', icon: Trash2 },
  file_used: { label: 'File used', icon: Database },
  file_removed: { label: 'File removed', icon: Trash2 },
  skill_installed: { label: 'Skill installed', icon: Package },
  skill_removed: { label: 'Skill removed', icon: Trash2 },
  skill_turned_on: { label: 'Skill turned on', icon: Power },
  skill_turned_off: { label: 'Skill turned off', icon: Power },
  skill_findings_deleted: { label: 'Skill findings deleted', icon: Trash2 },
  resource_linked: { label: 'Resource linked', icon: ArrowRightLeft },
  resource_unlinked: { label: 'Resource unlinked', icon: ArrowRightLeft },
  disclosure: { label: 'Disclosure', icon: ShieldAlert },
  web_search: { label: 'Web search', icon: ArrowRightLeft },
  media_requested: { label: 'Media requested', icon: ArrowRightLeft },
  media_completed: { label: 'Media completed', icon: Download },
  media_exported: { label: 'Media exported', icon: Download },
  media_deleted: { label: 'Media deleted', icon: Trash2 },
  recording_transcribed: { label: 'Recording transcribed', icon: FileAudio },
}

export const ACTOR_LABEL: Record<EvidenceEvent['actor'], string> = {
  user: 'User',
  app: 'AIOS (app)',
  operator: 'Operator',
}

/** `#0042` for any sequence number. */
export function formatSeq(seq: number): string {
  return `#${String(seq).padStart(4, '0')}`
}

/** `#0012–#0057` for a closed range. */
export function formatSeqRange(from: number, to: number): string {
  return from === to ? formatSeq(from) : `${formatSeq(from)}–${formatSeq(to)}`
}

export interface ContextLookups {
  conversationTitle: (id: string) => string | undefined
  projectName: (id: string) => string | undefined
  modelName: (digest?: string, entryId?: string) => string | undefined
}

const classLabel = (v: unknown) => (typeof v === 'string' && v in CLASS_META ? CLASS_META[v as Classification].label : typeof v === 'string' ? v : '')

const str = (v: unknown) => (v === undefined || v === null ? undefined : String(v))
const num = (v: unknown) => (typeof v === 'number' ? v : undefined)

/**
 * One line that says what the event was about without showing any content.
 * Conversation titles are looked up live; a deleted conversation reads as removed.
 */
export function eventContext(e: EvidenceEvent, lookups: ContextLookups): string {
  const p = e.payload ?? {}
  const conv = e.conversation_id ? lookups.conversationTitle(e.conversation_id) : undefined
  const project = e.project_id ? lookups.projectName(e.project_id) : undefined
  const model = lookups.modelName(e.model_digest, str(p.entry_id))

  switch (e.event_type) {
    case 'request': {
      const title = conv ?? 'Conversation removed'
      if (p.purpose === 'summary') return `${title} · background summary`
      if (p.regenerate === true) return `${title} · regenerated`
      if (p.status && p.status !== 'complete') return `${title} · ${String(p.status)}`
      return title
    }
    case 'model_installed':
      return `${model ?? 'Model'} · ${p.source === 'offline' ? 'offline import' : 'download'}${num(p.size_bytes) ? ` · ${formatBytes(num(p.size_bytes)!)}` : ''}`
    case 'model_deleted':
      return `${model ?? 'Model'} · removed from this computer`
    case 'project_created':
      return `${project ?? 'Project removed'} · ${classLabel(p.classification) || 'Sensitive'}${p.default === true ? ' · default project' : ''}`
    case 'project_reclassified': {
      const from = classLabel(p.from_class)
      const to = classLabel(p.to_class)
      const how = p.reviewed_copy === true ? 'reviewed copy' : 'in place'
      return from && to ? `${from} → ${to}, ${how}` : `${project ?? 'Project'} · class changed, ${how}`
    }
    case 'project_deleted': {
      const n = num(p.conversations)
      return `${project ?? 'Project removed'}${n !== undefined ? ` · ${n} conversation${n === 1 ? '' : 's'}` : ''}`
    }
    case 'conversation_deleted':
      return conv ?? 'Conversation removed'
    case 'provider_changed': {
      if (p.scope === 'project_default') return `Company AI for new conversations · ${p.enabled === true ? 'on' : 'off'}`
      const side = (v: unknown) => (v === 'company' ? 'Company' : v === 'resource' ? 'Linked AI model' : 'Local')
      const from = side(p.from)
      const to = side(p.to ?? e.provider)
      // history_sent (frozen evidence field) marks a move off this computer: nothing leaves at the move itself.
      const note = p.history_sent === true ? 'history goes with the next message' : 'nothing sent'
      return `${conv ? `${conv} · ` : ''}${from} → ${to} · ${note}`
    }
    case 'export': {
      if (p.kind === 'evidence') {
        const a = num(p.first_seq)
        const b = num(p.last_seq)
        return `Evidence · ${a !== undefined && b !== undefined ? formatSeqRange(a, b) : str(p.scope) ?? 'range'}${num(p.checkpoints) !== undefined ? ` · ${num(p.checkpoints)} checkpoint${num(p.checkpoints) === 1 ? '' : 's'}` : ''}`
      }
      if (p.kind === 'backup') return `Backup${num(p.size_bytes) ? ` · ${formatBytes(num(p.size_bytes)!)}` : ''}`
      return `Project package${p.file_name ? ` · ${String(p.file_name)}` : project ? ` · ${project}` : ''}`
    }
    case 'import': {
      const c = num(p.conversations)
      const m = num(p.messages)
      const parts = [`Project package`]
      if (c !== undefined) parts.push(`${c} conversation${c === 1 ? '' : 's'}`)
      if (m !== undefined) parts.push(`${m} message${m === 1 ? '' : 's'}`)
      if (p.remapped === true) parts.push('identifiers remapped')
      return parts.join(' · ')
    }
    case 'restore':
      return `From backup${p.backup_path ? ` · ${String(p.backup_path)}` : ''}${p.restored_tip ? ` · tip ${shortHash(String(p.restored_tip), 6, 4)}` : ''}`
    case 'continuation':
      return `Epoch ${num(p.epoch) ?? e.epoch}${p.new_signer_key_id ? ` · new signer ${shortHash(String(p.new_signer_key_id), 6, 4)}` : ''}`
    case 'key_rotation':
      return `Signer key rotated${p.new_signer_key_id ? ` · ${shortHash(String(p.new_signer_key_id), 6, 4)}` : ''}`
    case 'refusal':
      return str(p.reason) ?? 'Request refused'
    case 'install':
      return `AIOS ${str(p.app_version) ?? ''}${p.installer ? ` · ${String(p.installer)}` : ''}`.trim()
    case 'store_created':
      return `chats.db · schema v${str(p.schema_version) ?? '1'}`
    case 'recovery_package_written':
      return `Recovery Package v${str(p.package_version) ?? '1'}`
    case 'recovery_key_issued':
      return 'Shown once, never stored'
    case 'shutdown':
      return p.checkpoint === true ? 'Clean shutdown · checkpoint signed' : 'Clean shutdown'
    case 'knowledge_added': {
      const n = num(p.documents) ?? 0
      const missed = num(p.could_not_read) ?? 0
      const parts = [`${n} document${n === 1 ? '' : 's'} copied in`]
      if (missed > 0) parts.push(`${missed} unreadable`)
      if (str(p.collection)) parts.push(str(p.collection)!)
      if (num(p.size_bytes)) parts.push(formatBytes(num(p.size_bytes)!))
      return parts.join(' · ')
    }
    case 'knowledge_used':
      return [str(p.kind), `${num(p.documents) ?? 0} documents`, `${num(p.passages) ?? 0} passages`, `${num(p.searched) ?? 0} searched`, `${num(p.not_searched) ?? 0} not searched`].filter(Boolean).join(' · ')
    case 'knowledge_check_started':
      return `${num(p.documents) ?? 0} files to check`
    case 'knowledge_check_ended':
      return `${str(p.status) ?? ''} · ${num(p.read) ?? 0} of ${num(p.documents) ?? 0} read · found in ${num(p.found_in) ?? 0}`
    case 'knowledge_scope_changed':
      return p.auto_use ? 'collection used automatically' : 'collection left out of automatic use'
    case 'knowledge_held':
      return str(p.reason) ?? ''
    case 'knowledge_sent':
      return `${num(p.documents) ?? 0} documents · ${num(p.files) ?? 0} files · ${num(p.passages) ?? 0} parts · ${num(p.hidden) ?? 0} details hidden`
    case 'knowledge_saved':
      return [str(p.kind), p.update ? 'update' : 'new', `${num(p.answers) ?? 0} answers kept`, `${num(p.documents) ?? 0} documents`, `${num(p.web_pages) ?? 0} web pages`, `summary by ${str(p.summary_by) ?? 'none'}`].filter(Boolean).join(' · ')
    case 'knowledge_saved_edited':
      return 'saved result edited'
    case 'knowledge_level_changed':
      // R15: the scope, the two levels, how many documents and who; no names.
      return [str(p.scope), `${levelLabel(p.from)} → ${levelLabel(p.to)}`, pluralise(num(p.documents) ?? 0, 'document'), str(p.by) ? `by ${str(p.by)}` : ''].filter(Boolean).join(' · ')
    case 'file_added':
      return `${num(p.files) ?? 0} added · ${num(p.refused) ?? 0} refused`
    case 'file_used':
      return [`${num(p.files) ?? 0} files`, `${num(p.read) ?? 0} read`, p.local_only ? 'kept on this computer' : ''].filter(Boolean).join(' · ')
    case 'file_removed':
      return str(p.kind) ?? 'file'
    case 'document_created':
      return [str(p.kind), str(p.file_type), `${num(p.parts) ?? 0} parts`, str(p.provider)].filter(Boolean).join(' · ')
    case 'document_changed':
      return [str(p.file_type), `version ${num(p.version) ?? 0}`, str(p.op), `${num(p.sections_changed) ?? 0} changed`].filter(Boolean).join(' · ')
    case 'document_exported':
      return [str(p.source), str(p.file_type), formatBytes(num(p.size_bytes) ?? 0)].filter(Boolean).join(' · ')
    case 'document_deleted':
      return `${num(p.versions) ?? 1} versions deleted · saved copies untouched`
    case 'knowledge_removed': {
      const n = num(p.documents) ?? 1
      return `${n} document${n === 1 ? '' : 's'} removed${str(p.collection) ? ` · ${str(p.collection)}` : ''} · originals untouched`
    }
    case 'skill_installed':
      return [str(p.skill) ?? 'Skill', str(p.publisher), p.version ? `v${String(p.version)}` : undefined, str(p.licence)].filter(Boolean).join(' · ')
    case 'skill_removed':
      return `${str(p.skill) ?? 'Skill'} · removed`
    case 'skill_turned_on':
      return `${str(p.skill) ?? str(p.skill_id) ?? 'Skill'} · turned on`
    case 'skill_turned_off':
      return `${str(p.skill) ?? str(p.skill_id) ?? 'Skill'} · turned off, checks stopped`
    case 'skill_findings_deleted':
      return `${str(p.skill) ?? str(p.skill_id) ?? 'Skill'} · kept findings deleted, none recorded here`
    case 'resource_linked':
      return `${[str(p.resource) ?? 'Resource', str(p.provider)].filter(Boolean).join(' · ')} · linked, nothing sent`
    case 'resource_unlinked':
      return `${[str(p.resource) ?? 'Resource', str(p.provider)].filter(Boolean).join(' · ')} · unlinked`
    case 'disclosure':
      return `${conv ? `${conv} · ` : ''}${str(p.what) ?? 'content'} → ${[str(p.resource), str(p.provider)].filter(Boolean).join(' · ') || 'linked resource'} · allowed by the user`
    case 'web_search':
      return `${conv ? `${conv} · ` : ''}${str(p.provider) ?? 'search service'} · ${str(p.status) ?? 'ok'}${num(p.results) !== undefined ? ` · ${num(p.results)} results` : ''} · the words are not kept here`
    case 'media_requested':
      return [str(p.kind), str(p.model), num(p.width) && num(p.height) ? `${num(p.width)}×${num(p.height)}` : undefined, num(p.frames) ? `${num(p.frames)} frames` : undefined, 'company server']
        .filter(Boolean)
        .join(' · ')
    case 'media_completed':
      return [str(p.kind), str(p.status), str(p.error_code), num(p.size_bytes) ? formatBytes(num(p.size_bytes)!) : undefined].filter(Boolean).join(' · ')
    case 'media_exported':
      return [str(p.kind), 'copy saved outside the encrypted store', num(p.size_bytes) ? formatBytes(num(p.size_bytes)!) : undefined].filter(Boolean).join(' · ')
    case 'media_deleted':
      return `${str(p.kind) ?? 'media'} · deleted`
    case 'recording_transcribed':
      return [num(p.seconds) !== undefined ? `${num(p.seconds)} s of audio` : undefined, num(p.phrases) !== undefined ? `${num(p.phrases)} phrases` : undefined, p.stopped ? 'stopped early' : undefined, 'on this computer, text not recorded']
        .filter(Boolean)
        .join(' · ')
    default:
      return ''
  }
}

/** Payload values rendered for the detail sheet, in insertion order. */
export function payloadRows(e: EvidenceEvent): Array<{ key: string; value: string }> {
  const p = e.payload
  if (!p) return []
  return Object.entries(p).map(([key, v]) => ({
    key,
    value: v === null ? 'null' : typeof v === 'number' && key === 'size_bytes' ? `${v} (${formatBytes(v)})` : String(v),
  }))
}
