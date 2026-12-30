/**
 * Turns a recorded event into the sentence a person reads in Activity:
 * who did what, where, and when. The underlying record is unchanged;
 * "Verification details" shows it in full.
 */
import { resourceForModel, type Conversation, type EvidenceEvent, type InstalledModel, type Project } from './types'
import { CATALOGUE } from '@/data/catalogue'
import { formatBytes, pluralise } from './format'
import { sizeWord } from './words'
import { useExtras } from './extras'
import { levelLabel, levelRank } from '@/components/ui/chips'

export type ActivityKind = 'questions' | 'knowledge' | 'models' | 'extending' | 'projects' | 'safety' | 'sharing' | 'system'

export const ACTIVITY_KINDS: Array<{ key: ActivityKind; label: string }> = [
  { key: 'questions', label: 'Questions and answers' },
  { key: 'knowledge', label: 'Knowledge' },
  { key: 'projects', label: 'Projects' },
  { key: 'models', label: 'AI models' },
  { key: 'extending', label: 'Skills and resources' },
  { key: 'safety', label: 'Backups and recovery' },
  { key: 'sharing', label: 'Sharing and moving' },
  { key: 'system', label: 'AIOS itself' },
]

export interface ActivityLine {
  kind: ActivityKind
  who: 'You' | 'AIOS' | 'An operator'
  what: string
  /** Extra context after the sentence, for example the conversation title. */
  about?: string
  /** "This computer", "Company server", or the name of the provider something was sent to. */
  where: string
  /** True when information left this computer. */
  left: boolean
}

export interface ActivityLookups {
  projects: Project[]
  conversations: Conversation[]
  installed: InstalledModel[]
  /** Sequence numbers of the first question in each conversation, from `firstQuestions`. Without it no entry reads as a start. */
  firstQuestions?: ReadonlySet<number>
}

/** A question the person asked, as opposed to the summary AIOS writes for a long conversation. */
export function isQuestion(e: EvidenceEvent): boolean {
  return e.event_type === 'request' && e.payload?.purpose !== 'summary'
}

/**
 * The first question recorded in each conversation, worked out from the record itself.
 * That entry reads as starting the conversation; every later one reads as a question in it.
 */
export function firstQuestions(events: EvidenceEvent[]): Set<number> {
  const first = new Map<string, number>()
  for (const e of events) {
    if (!isQuestion(e) || !e.conversation_id) continue
    const seen = first.get(e.conversation_id)
    if (seen === undefined || e.seq < seen) first.set(e.conversation_id, e.seq)
  }
  return new Set(first.values())
}

function modelNameByDigest(digest: string | undefined, installed: InstalledModel[]): string | null {
  if (!digest) return null
  const m = installed.find((x) => x.artifact_digest === digest) ?? CATALOGUE.find((x) => x.artifact_digest === digest)
  return m ? `${sizeWord(m.tier)} · ${m.name}` : null
}

/** Sensitivity labels are written the way the chips show them: Sensitive (stored as restricted, Security levels D7), Internal, Public. */
const CLASS_WORDS: Record<string, string> = { restricted: 'Sensitive', internal: 'Internal', public: 'Public' }

function labelWord(value: unknown): string {
  const v = String(value ?? '')
  return CLASS_WORDS[v] ?? (v ? v.charAt(0).toUpperCase() + v.slice(1) : 'a new one')
}

/**
 * Each sentence starts with who did it ("You", "AIOS") and is written so the two read as one:
 * "You" + "Asked a question. The AI answered". No sequence numbers, fingerprints or internal names here.
 */
/** Evidence records a skill's id (no free text, SR-07); its name and publisher come from the list of skills. */
function skillOf(p: Record<string, unknown>): { name: string; publisher?: string } | undefined {
  if (typeof p.skill === 'string') return { name: p.skill, publisher: typeof p.publisher === 'string' ? p.publisher : undefined }
  const entry = useExtras.getState().skillCatalogue.find((x) => x.id === p.skill_id)
  return entry ? { name: entry.name, publisher: entry.publisher } : undefined
}

/** The kind of file, as Activity names it (R12). */
const DOCUMENT_FILE: Record<string, string> = { docx: 'Word', pdf: 'PDF', xlsx: 'Excel', pptx: 'PowerPoint' }

export function describeEvent(e: EvidenceEvent, l: ActivityLookups): ActivityLine {
  const who: ActivityLine['who'] = e.actor === 'user' ? 'You' : e.actor === 'operator' ? 'An operator' : 'AIOS'
  const project = l.projects.find((p) => p.id === e.project_id)?.name
  const conv = l.conversations.find((c) => c.id === e.conversation_id)
  const conversation = conv?.title
  const where: ActivityLine['where'] = e.provider === 'company' ? 'Company server' : e.provider === 'resource' ? 'A linked AI model' : 'This computer'
  const p = e.payload ?? {}
  const base = { who, where, left: e.provider === 'company' || e.provider === 'resource' }
  const model = modelNameByDigest(e.model_digest, l.installed)

  switch (e.event_type) {
    case 'request': {
      if (p.purpose === 'summary') return { ...base, kind: 'questions', who: 'AIOS', what: 'Summarised the earlier messages in a long conversation, so the AI can keep track of it', about: conversation }
      if (p.purpose === 'search_words') return { ...base, kind: 'questions', who: 'AIOS', what: 'Asked the AI what to search the web for. Nothing was searched until you checked the words', about: conversation }
      const ai = e.provider === 'company' ? 'The AI on the company server' : e.provider === 'resource' ? 'The linked cloud AI model' : 'The AI'
      // A conversation that arrived in a file or as a copy was not started by this question.
      const started = !p.regenerate && !!l.firstQuestions?.has(e.seq) && (!conv || conv.classification_source === 'project')
      const asked = p.regenerate ? 'Asked the same question again' : started ? (conversation ? `Started \u201c${conversation}\u201d and asked a question` : 'Started a conversation and asked a question') : 'Asked a question'
      if (p.status === 'stopped') return { ...base, kind: 'questions', what: `${asked}, then stopped the answer part-way`, about: conversation }
      const outcome = p.status === 'partial' ? 'The answer was cut off and saved as far as it got' : p.regenerate ? `${ai} gave a new answer` : `${ai} answered`
      // Prompt masking: counts only, never the values ("4 details hidden when sent to Claude").
      const hidden = e.provider === 'resource' ? maskedCount(p) : 0
      const masked = hidden > 0 ? `. ${hidden} ${hidden === 1 ? 'detail' : 'details'} hidden when sent to ${cloudName(p.model_id)}` : ''
      return { ...base, kind: 'questions', what: `${asked}. ${outcome}${masked}`, about: conversation }
    }
    case 'refusal':
      return { ...base, kind: 'questions', who: 'AIOS', what: 'Did not send a message to the AI because it was too long', about: conversation }
    case 'provider_changed':
      if (p.scope === 'project_default') return { ...base, kind: 'sharing', what: p.enabled ? 'Set new conversations in a project to run on the company server' : 'Set new conversations in a project to run on this computer again', about: project, left: false }
      return { ...base, kind: 'sharing', what: e.provider === 'company' ? 'Moved a conversation to the company server. Its history goes there with the next message' : e.provider === 'resource' ? 'Moved a conversation to a linked cloud AI model. Its history goes there with the next message' : 'Moved a conversation back to this computer. Nothing was sent', about: conversation }
    case 'project_created':
      return { ...base, kind: 'projects', what: p.default ? 'Created your first project' : 'Created a project', about: project }
    case 'project_reclassified':
      return { ...base, kind: 'projects', what: p.reviewed_copy ? `Made a copy of a project with a new sensitivity label, ${labelWord(p.to_class)}` : `Changed a project\u2019s sensitivity label to ${labelWord(p.to_class)}`, about: project }
    case 'project_deleted':
      return { ...base, kind: 'projects', what: typeof p.conversations === 'number' ? (p.conversations > 0 ? `Deleted a project and the ${pluralise(p.conversations, 'conversation')} in it` : 'Deleted an empty project') : 'Deleted a project and its conversations' }
    case 'conversation_created':
      return { ...base, kind: 'projects', what: 'Started a conversation', about: project }
    case 'conversation_deleted':
      return { ...base, kind: 'projects', what: 'Deleted a conversation', about: project }
    case 'disclosure_confirmed':
      if (p.purpose === 'media') return { ...base, kind: 'sharing', what: 'Agreed to send a description to the company server to make a picture or video', about: project }
      return { ...base, kind: 'sharing', what: 'Agreed to send a conversation to the company server', about: conversation }
    case 'web_search': {
      // R8: something left this computer, where it went and when, in which conversation. Never the words.
      const service = p.provider === 'brave' ? 'Brave Search' : p.provider === 'staan' ? 'Staan' : 'the search service'
      const ran = p.status === 'ok' || p.status === undefined
      return {
        ...base,
        kind: 'sharing',
        what: ran ? `Searched the web with ${service}, after you checked the words` : `A web search with ${service} did not run`,
        about: conversation ? `${conversation} · The words are not kept here` : 'The words are not kept here',
        where: service === 'the search service' ? 'A search service' : service,
        left: ran || p.status === 'search_timeout' || p.status === 'search_refused' || p.status === 'search_key_rejected',
      }
    }
    case 'media_requested': {
      const thing = p.kind === 'video' ? 'a video' : 'a picture'
      return { ...base, kind: 'sharing', what: `Asked the company server to make ${thing}. The description was sent there`, about: project, where: 'The company server', left: true }
    }
    case 'media_completed': {
      const thing = p.kind === 'video' ? 'video' : 'picture'
      const what =
        p.status === 'done'
          ? `The ${thing} was made and kept encrypted in the project`
          : p.status === 'cancelled'
            ? `Stopped making the ${thing}`
            : `The ${thing} could not be made`
      return { ...base, kind: 'sharing', who: p.status === 'cancelled' ? 'You' : 'AIOS', what, about: project }
    }
    case 'media_exported':
      return { ...base, kind: 'sharing', what: `Saved a copy of a ${p.kind === 'video' ? 'video' : 'picture'} outside AIOS`, about: typeof p.size_bytes === 'number' ? formatBytes(p.size_bytes) : project }
    case 'media_deleted':
      return { ...base, kind: 'projects', what: `Deleted a ${p.kind === 'video' ? 'video' : 'picture'}`, about: project }
    case 'recording_transcribed': {
      const minutes = typeof p.seconds === 'number' ? Math.max(1, Math.round(p.seconds / 60)) : null
      const length = minutes ? `a ${minutes}-minute recording` : 'a recording'
      return { ...base, kind: 'projects', what: `Turned ${length} into text on this computer${p.stopped ? ', stopping part way' : ''}, and put it in the message box. The text is not recorded here`, about: conversation }
    }
    case 'model_installed':
      return { ...base, kind: 'models', what: `Installed ${model ? `the AI model ${model}` : 'an AI model'}. AIOS checked it is the genuine, unmodified file`, about: typeof p.size_bytes === 'number' ? formatBytes(p.size_bytes) : undefined }
    case 'model_deleted':
      return { ...base, kind: 'models', what: `Removed ${model ? `the AI model ${model}` : 'an AI model'} from this computer` }
    case 'export':
      if (p.kind === 'backup') {
        const parts = [typeof p.conversations === 'number' ? pluralise(p.conversations, 'conversation') : null, typeof p.size_bytes === 'number' ? formatBytes(p.size_bytes) : null].filter(Boolean)
        return { ...base, kind: 'safety', what: 'Backed up your AIOS', about: parts.length ? parts.join(' · ') : undefined }
      }
      if (p.kind === 'evidence') return { ...base, kind: 'sharing', what: 'Saved a copy of the activity record that anyone can check', about: project }
      return { ...base, kind: 'sharing', what: 'Saved a project as a file', about: project }
    case 'import':
      return { ...base, kind: 'sharing', what: 'Added a project from a file', about: project }
    case 'restore':
      return { ...base, kind: 'safety', what: 'Restored your AIOS from a backup' }
    case 'continuation':
      return { ...base, kind: 'safety', who: 'AIOS', what: 'Carried on the activity record from where the backup ended' }
    case 'recovery_key_issued': {
      // A key the person asked for later (Settings) is theirs; the first one comes with setup.
      const reissued = !!p.reissued || e.actor === 'user'
      return { ...base, kind: 'safety', who: reissued ? 'You' : 'AIOS', what: reissued ? 'Created a new recovery key. Older backups still need the older key' : 'Created your recovery key and showed it to you during setup' }
    }
    case 'recovery_package_written':
      return { ...base, kind: 'safety', who: 'AIOS', what: 'Saved the recovery file that lets your recovery key open a backup' }
    case 'store_created':
      return { ...base, kind: 'system', who: 'AIOS', what: 'Set up secure storage for your conversations' }
    case 'install':
      return { ...base, kind: 'system', who: 'AIOS', what: `Was installed on this computer${p.app_version ? ` (version ${String(p.app_version)})` : ''}` }
    case 'key_rotation':
      return { ...base, kind: 'safety', who: 'AIOS', what: 'Replaced the key that seals the activity record' }
    case 'shutdown':
      return { ...base, kind: 'system', who: 'AIOS', what: 'Was closed, and sealed the activity record up to that point' }
    case 'knowledge_added': {
      const n = typeof p.documents === 'number' ? p.documents : 0
      const missed = typeof p.could_not_read === 'number' ? p.could_not_read : 0
      const added = n === 1 ? 'Added a document to your secure knowledge' : `Added ${n} documents to your secure knowledge`
      const what = n === 0 ? `Tried to add ${pluralise(missed, 'document')}, but AIOS could not read ${missed === 1 ? 'it' : 'them'}` : missed > 0 ? `${added}. AIOS could not read ${missed === 1 ? 'one other' : `${missed} others`}` : `${added}. The originals stayed where they were`
      return { ...base, kind: 'knowledge', what, about: typeof p.collection === 'string' ? p.collection : undefined }
    }
    case 'file_added': {
      const n = typeof p.files === 'number' ? p.files : 0
      const refused = typeof p.refused === 'number' ? p.refused : 0
      const added = n === 0 ? 'Added no file to a conversation' : `Added ${pluralise(n, 'file')} to a conversation, to read on this computer`
      return { ...base, kind: 'knowledge', what: refused > 0 ? `${added}. ${pluralise(refused, 'file')} could not be added` : added }
    }
    case 'file_used': {
      const n = typeof p.files === 'number' ? p.files : 0
      const read = typeof p.read === 'number' ? p.read : 0
      const what = p.local_only ? `Kept ${pluralise(n, 'file')} on this computer: the conversation runs on another AI model` : `Answered with ${pluralise(read, 'file')} from the conversation`
      return { ...base, kind: 'knowledge', what }
    }
    case 'file_removed':
      return { ...base, kind: 'knowledge', what: 'Removed a file from a conversation, with the text AIOS read from it' }
    // Documents as output (R12): ids, kinds and counts only, never a title or a word of the text.
    case 'document_created': {
      const file = DOCUMENT_FILE[String(p.file_type)] ?? 'Word'
      const parts = typeof p.parts === 'number' ? p.parts : 0
      const count = p.file_type === 'xlsx' ? pluralise(parts, 'table') : pluralise(parts, p.kind === 'presentation' ? 'slide' : 'section')
      const asked = p.kind === 'presentation' ? 'a presentation' : 'a document'
      const ran = e.provider === 'resource' ? 'with a linked AI model' : e.provider === 'company' ? 'on the company server' : 'on this computer'
      return { ...base, who: 'You', kind: 'questions', what: `Asked for ${asked}. The AI wrote it ${ran} (${file}, ${count})`, about: conversation }
    }
    case 'document_changed': {
      const file = DOCUMENT_FILE[String(p.file_type)] ?? 'Word'
      const version = typeof p.version === 'number' ? p.version : 2
      const part = p.kind === 'presentation' ? 'slide' : 'section'
      const what = typeof p.section === 'number' ? `${part} ${p.section} of a document again` : p.op === 'remove' ? `a document without a ${part}` : p.op === 'add' ? `a new ${part} into a document` : 'a document again'
      return { ...base, who: 'You', kind: 'questions', what: `Asked for a change. The AI wrote ${what} (${file}, version ${version})`, about: conversation }
    }
    case 'document_exported': {
      const file = DOCUMENT_FILE[String(p.file_type)] ?? 'Word'
      const size = typeof p.size_bytes === 'number' ? `, ${Math.max(1, Math.round(p.size_bytes / 1024))} KB` : ''
      return { ...base, who: 'You', kind: 'sharing', what: `Saved a copy of ${p.source === 'answer' ? 'an answer' : 'a document'} outside AIOS (${file}${size})`, about: conversation }
    }
    case 'document_deleted': {
      const versions = typeof p.versions === 'number' ? p.versions : 1
      return { ...base, who: 'You', kind: 'questions', what: `Deleted a document with ${versions === 1 ? 'its version' : `its ${versions} versions`}. Copies you saved are not touched`, about: conversation }
    }
    case 'knowledge_used': {
      const docs = typeof p.documents === 'number' ? p.documents : 0
      const searched = typeof p.searched === 'number' ? p.searched : 0
      const how: Record<string, string> = {
        answer: `Answered from ${pluralise(docs, 'document')} in your secure knowledge`,
        across: `Answered from ${pluralise(docs, 'document')} in your secure knowledge, across many files`,
        find: `Listed ${pluralise(docs, 'document')} from your secure knowledge`,
        summarise: 'Summarised your secure knowledge',
        chosen: `Answered from ${pluralise(docs, 'document')} you chose`,
      }
      // Chosen files are read, not searched for: no "Searched 0 documents" (found in testing).
      const what = p.kind === 'chosen' ? `${how.chosen}, on this computer` : `${how[String(p.kind)] ?? 'Used your secure knowledge'}. Searched ${pluralise(searched, 'document')}, on this computer`
      return { ...base, kind: 'knowledge', who: 'AIOS', what }
    }
    case 'knowledge_scope_changed':
      return { ...base, kind: 'knowledge', what: p.auto_use ? 'Let AIOS use a collection automatically again' : 'Left a collection out of automatic use' }
    case 'knowledge_held':
      return { ...base, kind: 'knowledge', what: p.reason === 'kept' ? 'Kept a document on this computer' : `A document stays on this computer: ${heldWords(p.reason)}` }
    case 'knowledge_released':
      return { ...base, kind: 'knowledge', what: 'Released a document for linked AI models' }
    case 'knowledge_sent': {
      const n = (v: unknown) => (typeof v === 'number' ? v : 0)
      const sent = [n(p.documents) ? pluralise(n(p.documents), 'document') : null, n(p.files) ? pluralise(n(p.files), 'file') : null].filter(Boolean).join(' and ')
      return { ...base, kind: 'knowledge', what: `Sent parts of ${sent} to a linked AI model, with ${pluralise(n(p.hidden), 'private detail')} hidden` }
    }
    case 'names_model_download_started':
      return { ...base, kind: 'system', what: 'Started the download of the better name finder. It runs on this computer' }
    case 'knowledge_check_started':
      return { ...base, kind: 'knowledge', what: `Started a check of ${pluralise(typeof p.documents === 'number' ? p.documents : 0, 'matching file')}` }
    case 'knowledge_check_ended': {
      const read = typeof p.read === 'number' ? p.read : 0
      const total = typeof p.documents === 'number' ? p.documents : 0
      const what = p.status === 'stopped' ? `Stopped a check after ${read} of ${pluralise(total, 'file')}` : `Finished a check of ${pluralise(total, 'file')}`
      return { ...base, kind: 'knowledge', what }
    }
    case 'knowledge_removed':
      // A saved result has no original (v1.1 R21); the conversation it came from is not changed.
      if (p.kind === 'saved-result') return { ...base, kind: 'knowledge', what: 'Removed a saved result from your secure knowledge. The conversation was not changed' }
      return { ...base, kind: 'knowledge', what: 'Removed a document from your secure knowledge. The original was not touched', about: typeof p.collection === 'string' ? p.collection : undefined }
    case 'knowledge_saved': {
      // Ids and counts only (R22): no title, summary or address.
      const thing = p.kind === 'answer' ? 'an answer' : 'a conversation'
      const sources = typeof p.sources === 'number' ? p.sources : 0
      const what = `${p.update ? 'Updated the saved result of' : 'Saved'} ${thing} to your secure knowledge, with ${pluralise(sources, 'source')}. Written on this computer`
      return { ...base, kind: 'knowledge', what }
    }
    case 'knowledge_saved_edited':
      return { ...base, kind: 'knowledge', what: 'Edited a saved result in your secure knowledge' }
    case 'knowledge_level_changed': {
      // Security levels R15: levels and a count, never a name.
      const docs = typeof p.documents === 'number' ? p.documents : 0
      const raised = levelRank(String(p.to)) > levelRank(String(p.from))
      const where = p.scope === 'document' ? 'a document' : `a collection of ${pluralise(docs, 'document')}`
      const who = p.by === 'aios' ? 'AIOS' : undefined
      return { ...base, kind: 'knowledge', ...(who ? { who } : {}), what: `${raised ? 'Raised' : 'Lowered'} the security level of ${where} from ${levelLabel(p.from)} to ${levelLabel(p.to)}` }
    }
    case 'skill_installed': {
      const s = skillOf(p)
      return { ...base, kind: 'extending', what: `Added the skill ${s ? `\u201c${s.name}\u201d` : ''} to your AI. AIOS checked it first`.replace('  ', ' '), about: s?.publisher }
    }
    case 'skill_removed': {
      const s = skillOf(p)
      return { ...base, kind: 'extending', what: `Removed the skill ${s ? `\u201c${s.name}\u201d` : ''} from your AI`.replace('  ', ' ') }
    }
    case 'skill_turned_off': {
      const s = skillOf(p)
      return { ...base, kind: 'extending', what: `Turned off ${s ? `the skill \u201c${s.name}\u201d` : 'a skill'}. It stopped checking at once` }
    }
    case 'skill_turned_on': {
      const s = skillOf(p)
      return { ...base, kind: 'extending', what: `Turned on ${s ? `the skill \u201c${s.name}\u201d` : 'a skill'}` }
    }
    case 'skill_findings_deleted': {
      const s = skillOf(p)
      return { ...base, kind: 'extending', what: `Deleted the findings kept by ${s ? `the skill \u201c${s.name}\u201d` : 'a skill'}` }
    }
    case 'resource_linked':
      return { ...base, kind: 'extending', what: `Linked ${p.resource ? String(p.resource) : 'a resource'} to your AI. Nothing was sent`, about: typeof p.provider === 'string' ? p.provider : undefined }
    case 'resource_unlinked':
      return { ...base, kind: 'extending', what: `Unlinked ${p.resource ? String(p.resource) : 'a resource'} from your AI`, about: typeof p.provider === 'string' ? p.provider : undefined }
    case 'disclosure':
      return { ...base, kind: 'sharing', what: `Sent ${p.what ? String(p.what) : 'part of a conversation'} to ${p.resource ? String(p.resource) : 'a linked resource'}, after you allowed it`, about: conversation, where: typeof p.provider === 'string' ? p.provider : 'A linked resource', left: true }
    default:
      return { ...base, kind: 'system', who: 'AIOS', what: 'Recorded something this version cannot describe in words' }
  }
}

/* ------------------------------------------------------------------ */
/* Illustrations for a new installation                                 */
/* ------------------------------------------------------------------ */

/**
 * Four sentences for the "What you will see here" guide in Activity. They are made by
 * `describeEvent` from stand-in events, so the wording is always the wording real entries get.
 * Nothing here is recorded, and nothing here is ever put in the real list.
 */
export function exampleLines(): ActivityLine[] {
  const light = CATALOGUE.find((m) => m.tier === 'small') ?? CATALOGUE[0]
  const stand = (seq: number, event_type: EvidenceEvent['event_type'], rest: Partial<EvidenceEvent>): EvidenceEvent => ({ seq, format_version: 1, stream_id: 'example', epoch: 0, ts: '', event_type, actor: 'user', prev_hash: '', event_hash: '', ...rest }) as EvidenceEvent
  const conversation = { id: 'example-conversation', title: 'Reply to the landlord', classification_source: 'project' } as Conversation
  const lookups: ActivityLookups = { projects: [], conversations: [conversation], installed: [], firstQuestions: new Set([-1]) }
  const events = [
    stand(-1, 'request', { conversation_id: conversation.id, provider: 'local', payload: { status: 'complete' } }),
    stand(-2, 'export', { payload: { kind: 'backup' } }),
    // The list of AI models comes from the backend; before it has loaded there is no model to name.
    ...(light ? [stand(-3, 'model_installed', { model_digest: light.artifact_digest })] : []),
    stand(-4, 'refusal', { actor: 'app', provider: 'local' }),
  ]
  return events.map((e) => ({ ...describeEvent(e, lookups), about: undefined }))
}

/** How many private details a send hid from a cloud model (``masked_<kind>`` counts; ages are only rounded). */
function maskedCount(payload: Record<string, unknown>): number {
  return Object.entries(payload).reduce((n, [key, value]) => (key.startsWith('masked_') && key !== 'masked_age' && typeof value === 'number' ? n + value : n), 0)
}

/** "Claude": the linked resource that answers with this model, if it is still linked. */
function cloudName(modelId: unknown): string {
  const id = typeof modelId === 'string' ? modelId : null
  return resourceForModel(useExtras.getState().linkedResources, id)?.name ?? 'the cloud AI model'
}

/** Why a document stays here, from the reasons in the event ("password-health"). */
function heldWords(reason: unknown): string {
  const words = { password: 'a password or key was found', health: 'health details were found', kept: 'you keep it here' }
  const found = String(reason ?? '').split('-').map((r) => words[r as keyof typeof words]).filter(Boolean)
  return found.join(', and ') || 'it is held back'
}
