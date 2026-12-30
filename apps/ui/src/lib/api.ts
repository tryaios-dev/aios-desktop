/**
 * Endpoint façade: the seam between screens and the backend. One function per MVP 9.3 local API
 * endpoint. Every call goes to the backend through `window.aios` (`@/bridge`), and `@/bridge/live`
 * loads the backend's answers into the store the screens read. The renderer never holds a port or
 * a token (SR-08).
 *
 * Not in the backend yet, so refused with a plain message and nothing changed: resources.
 */
import { errorCode, type FolderPreview, type MaskChoice, type MaskPreview, type MaskPreviewInput, type MaskRecord, type MaskingSettings, type MaskingTerm, type NamesModel, type MediaCreate, type MediaItem, type PackageFile, type SavedDraft, type SavedInput, type SavedPatch, type SavedResult, type SkillFileCheck } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import {
  applySettings,
  applyStatus,
  change,
  loadMessages,
  messageFor,
  refreshConversation,
  refreshConversations,
  refreshDownloads,
  refreshEvents,
  refreshHealthQuietly,
  refreshKnowledge,
  refreshModels,
  refreshProjects,
  refreshSkills,
  refreshPrices,
  refreshSearchServices,
  refreshResources,
  refreshSettings,
  refreshStatus,
  refreshSystem,
  refreshWorkspace,
  reportFailure,
  toConversation,
  toKnowledgeDoc,
  toProject,
  watchAnswer,
} from '@/bridge/live'
import { useStore } from './store'
import { useExtras } from './extras'
import { networkActions } from './networkSecurity'
import { askAllowOnce, NOT_AS_SHOWN, type AllowOnceAnswer, type AskedAgain } from './allowOnce'
import { askHeld } from './webSearch'
import { searchFirst, searchesItself } from './webSearch'
import { kindOf } from '@/data/knowledge'
import type { KnowledgeMode } from '@/features/chat/knowledgeUse'
import type { AddedChatFiles, ChatFile, KnowledgeCheck, KnowledgeCollectionInfo, KnowledgeDetails, LibraryProgress, SearchModel, SecurityLevel, SecurityLevels } from '@aios/bridge-contract'
import type {
  BackupResult,
  Classification,
  Conversation,
  EvidenceExportResult,
  ExportResult,
  ImportResult,
  KnowledgeDoc,
  Project,
  ProviderType,
  SearchHit,
  Settings,
} from './types'

const s = () => useStore.getState()

/**
 * Search results about a detail the conversation hides go nowhere until the person chooses
 * (Document masking R16): the local AI reads them, or the detail is always sent here. What to send
 * again with, or null when nothing is sent. ``names``: empty when only the backend knew.
 */
async function afterHeld(id: string, names: string[], searchId: string | undefined): Promise<AskedAgain | null> {
  const choice = await askHeld(id, names)
  if (choice === 'cancel' || (choice === 'here' && !(await api.conversations.moveBack(id)))) return null
  if (choice === 'send') for (const name of names) if (!(await api.masking.choose(id, name, 'send'))) return null
  const why = choice === 'send' ? `${names.join(', ')} ${names.length === 1 ? 'is' : 'are'} now sent as written in this conversation, with the search results. Check what goes.` : ''
  return { why, searchId }
}

/** The refusal shown above the box goes once the conversation is answered or moves. */
function clearRefusal(id: string): void {
  if (s().resourceRefusal?.conversation_id === id) useStore.setState({ resourceRefusal: null })
}

export type SendResult =
  | { ok: true }
  | { ok: false; reason: 'no_model' | 'too_large' | 'busy' | 'company_unreachable' | 'model_missing' | 'not_allowed' | 'masking_failed' | 'search_cancelled' | 'error' | ResourceRefusal; detail?: string }

/** Why a linked cloud model did not answer; nothing was sent (Option 1, part 6). */
export type ResourceRefusal = 'resource_limit_reached' | 'resource_key_rejected' | 'resource_no_credit' | 'resource_busy' | 'resource_unreachable' | 'resource_not_linked'
const RESOURCE_REFUSALS: ReadonlySet<string> = new Set(['resource_limit_reached', 'resource_key_rejected', 'resource_no_credit', 'resource_busy', 'resource_unreachable', 'resource_not_linked'])
/** Why linking failed, shown inside the link dialog (null: shown as a toast). */
export type LinkRefusal = 'resource_key_missing' | 'resource_key_invalid' | 'resource_key_rejected'
const LINK_REFUSALS: ReadonlySet<string> = new Set(['resource_key_missing', 'resource_key_invalid', 'resource_key_rejected'])
export type LinkResult = { ok: true } | { ok: false; reason: LinkRefusal | null }
export type RestoreResult = { ok: true; epoch: number | null } | { ok: false; error: string }
export type ImportOutcome = { ok: true; result: ImportResult } | { ok: false; error: string; code?: string }

/** The settings a person can change; the rest are results of checks. */
export type SettingsChange = Partial<Pick<Settings, 'update_check' | 'catalogue_check' | 'safe_mode_cpu' | 'allow_web_search' | 'default_model_id' | 'voice_languages' | 'knowledge_auto'>>

/** Characters in a recovery key without hyphens: 8 groups of 4 (Recovery Package v1, §3). */
export const RECOVERY_KEY_LENGTH = 32
/** A key issued by AIOS 0.1.0: 9 groups of 4. Restore still accepts it. */
export const LEGACY_RECOVERY_KEY_LENGTH = 36

/** Suggested file name for a project file: the project name, safe as a file name on every OS. */
function packageFileName(projectId: string): string {
  const name = s().projects.find((p) => p.id === projectId)?.name ?? 'project'
  const safe =
    name
      .replace(/[^A-Za-z0-9 ._-]+/g, '')
      .trim()
      .replace(/\s+/g, '-')
      .toLowerCase() || 'project'
  return `${safe}.aiosproj`
}

/**
 * The company server dropped part-way through an answer: the words so far are saved (status
 * "partial"). Say so, and ask whether to carry on here (design: "Connection lost mid-answer").
 */
function offerContinueIfDropped(id: string, assistant: { id: string; status: string; provider: string } | undefined): void {
  if (!assistant || assistant.status !== 'partial' || assistant.provider !== 'company') return
  s().toast({ kind: 'caution', title: 'The connection to the company server dropped', description: 'The answer is saved as far as it got. You can continue on this computer.' })
  useStore.setState({ continueLocally: { conversation_id: id, partial_message_id: assistant.id } })
  void refreshSystem().catch(() => undefined)
}

const afterConversation = (id: string) => () => Promise.all([refreshConversation(id), refreshEvents()])

/** The first answers a short title is still written after (the backend's TITLE_TRIES). */
const TITLE_TRIES = 3
/**
 * After one of the first answers, the local model writes a short title in the background. Read the
 * conversation again a little later, so the new title shows in the list by itself.
 */
function refreshTitleSoon(id: string): void {
  const answers = s().messages.filter((m) => m.conversation_id === id && m.role === 'assistant').length
  if (answers > TITLE_TRIES) return
  // The title is written after the answer, when the engine is free: on a slow computer that can
  // take a while (found in the app: 13 s), so look again a few times.
  for (const wait of [3000, 8000, 15000, 30000, 60000]) setTimeout(() => void refreshConversation(id).catch(() => undefined), wait)
}

/**
 * The signed Activity record of an answer is written a few seconds after the answer (the evidence
 * writer). Look again a few times, so "Not recorded yet" turns into "See in Activity" by itself
 * instead of waiting for the next click.
 */
const EVIDENCE_LOOKS_MS = [1500, 3000, 6000, 10000]
function settleEvidence(id: string, step = 0): void {
  const pending = () => s().messages.some((m) => m.conversation_id === id && m.evidence_pending)
  if (step >= EVIDENCE_LOOKS_MS.length || !pending()) return
  setTimeout(() => {
    void Promise.all([loadMessages(id), refreshEvents()])
      .catch(() => undefined)
      .finally(() => settleEvidence(id, step + 1))
  }, EVIDENCE_LOOKS_MS[step])
}

async function updateSettings(patch: SettingsChange): Promise<void> {
  try {
    applySettings(await bridge().settings.update(patch))
    // The engine state comes from the backend, never from a guess (D-06).
    if (patch.safe_mode_cpu !== undefined) await refreshHealthQuietly()
  } catch (err) {
    reportFailure(err, 'Setting not saved')
  }
}

async function checkCatalogue(): Promise<{ ok: true } | { ok: false; error: string }> {
  try {
    await bridge().settings.checkCatalogue()
    return { ok: true }
  } catch (err) {
    const error =
      errorCode(err) === 'mirror_unavailable'
        ? 'The list of AI models can’t be checked in this build yet. The list that came with AIOS stays in use.'
        : messageFor(err)
    return { ok: false, error }
  } finally {
    await refreshSettings().catch(() => undefined)
  }
}

/** The last part of a path, whichever separator it uses. */
const nameOf = (path: string) => path.split(/[\\/]/).filter(Boolean).at(-1) ?? path

const PLACEHOLDER = 'adding:'
/** One brief moment as "being read", so the page can sum up the addition once it has ended. */
const SETTLE_MS = 60

/**
 * Add documents: they show as being copied while the backend copies and reads them, then the
 * library is reloaded. `names`: the files on their way in, when known (a folder is listed after).
 */
async function addKnowledge(names: string[], call: () => Promise<Parameters<typeof toKnowledgeDoc>[0][]>, collection?: string): Promise<void> {
  const at = new Date().toISOString()
  const before = new Set(useExtras.getState().knowledge.map((d) => d.id))
  const waiting = names.map((name, i) => ({
    id: `${PLACEHOLDER}${at}:${i}`,
    name,
    kind: kindOf(name),
    size_bytes: 0,
    collection: collection ?? 'Added one by one',
    origin: '',
    added_at: at,
    status: 'copying' as const,
  }))
  const without = (list: KnowledgeDoc[]) => list.filter((d) => !d.id.startsWith(PLACEHOLDER))
  if (waiting.length) useExtras.setState((x) => ({ knowledge: [...waiting, ...x.knowledge] }))
  try {
    const docs = (await call()).map(toKnowledgeDoc)
    const fresh = docs.filter((d) => !before.has(d.id))
    if (!fresh.length) {
      useExtras.setState((x) => ({ knowledge: without(x.knowledge) }))
      s().toast({ kind: 'info', title: 'Already in your secure knowledge', description: 'Those documents were added before. Nothing was copied twice.' })
      return
    }
    const ids = new Set(fresh.map((d) => d.id))
    const rest = (list: KnowledgeDoc[]) => without(list).filter((d) => !ids.has(d.id))
    useExtras.setState((x) => ({ knowledge: [...fresh.map((d) => ({ ...d, status: 'reading' as const })), ...rest(x.knowledge)] }))
    await new Promise((resolve) => window.setTimeout(resolve, SETTLE_MS))
    useExtras.setState((x) => ({ knowledge: [...fresh, ...rest(x.knowledge)] }))
    await Promise.all([refreshKnowledge(), refreshEvents()])
  } catch (err) {
    useExtras.setState((x) => ({ knowledge: without(x.knowledge) }))
    throw err
  }
}

/** The workspace the menu shows; new projects, imports and search go into it. */
const currentWorkspace = (): string | undefined => s().ui.workspaceId ?? undefined

/** Show another workspace: only its projects and their conversations are loaded. */
async function showWorkspace(id: string): Promise<void> {
  const st = s()
  st.setWorkspace(id)
  // Nothing of the workspace that was shown stays on screen while the new one loads.
  useStore.setState({ projects: [], conversations: [], messages: [], summaries: [] })
  if (st.ui.lastProjectId) st.setLastProject(null)
  await refreshProjects()
  await refreshConversations()
}

export const api = {
  /** GET /health */
  health: () => s().health,

  /** GET /workspaces, POST /workspaces, PATCH /workspaces/{id} */
  workspaces: {
    list: () => s().workspaces,
    current: () => s().workspaces.find((w) => w.id === s().ui.workspaceId),
    /** Makes the workspace with its first project and switches to it. Throws with the words to show. */
    create: async (input: { name: string; firstProjectName: string }): Promise<{ workspaceId: string; projectId: string }> => {
      let created
      try {
        created = await bridge().workspaces.create({ name: input.name.trim(), first_project_name: input.firstProjectName.trim() })
      } catch (err) {
        throw new Error(messageFor(err))
      }
      await showWorkspace(created.workspace.id)
      s().setLastProject(created.project.id)
      return { workspaceId: created.workspace.id, projectId: created.project.id }
    },
    /** Throws with the words to show (a name that is taken stays in the dialog). */
    rename: async (id: string, name: string): Promise<void> => {
      try {
        await bridge().workspaces.rename(id, { name: name.trim() })
      } catch (err) {
        throw new Error(messageFor(err))
      }
      await refreshProjects()
    },
    switchTo: async (id: string): Promise<void> => {
      if (id === s().ui.workspaceId) return
      try {
        await showWorkspace(id)
      } catch (err) {
        reportFailure(err, 'Could not open that workspace')
      }
    },
  },

  /** GET /projects, POST /projects, PATCH /projects/{id}, DELETE /projects/{id} */
  projects: {
    list: () => s().projects,
    create: async (input: { name: string; classification: Classification }): Promise<Project | undefined> => {
      const created = await change('Project not created', () => bridge().projects.create({ ...input, workspace_id: currentWorkspace() }))
      return created && toProject(created)
    },
    rename: (id: string, name: string) => void change('Not renamed', () => bridge().projects.update(id, { name }), refreshProjects),
    archive: (id: string, archived = true) =>
      void change(archived ? 'Not archived' : 'Not restored', () => bridge().projects.update(id, { archived }), refreshProjects),
    remove: (id: string) => void change('Project not deleted', () => bridge().projects.remove(id)),
    /** Reclassify: lowering creates a reviewed copy with provenance (M-04). */
    reclassify: async (id: string, to: Classification): Promise<{ project: Project; reviewedCopy: boolean } | undefined> => {
      const out = await change('Sensitivity label not changed', () => bridge().projects.reclassify(id, to))
      return out && { project: toProject(out.project), reviewedCopy: out.reviewed_copy }
    },
    setCompanyAi: (id: string, enabled: boolean, confirmed: boolean) =>
      void change('Not changed', () => bridge().projects.setCompanyAi(id, enabled, confirmed), refreshProjects),
    /** POST /projects/{id}/export. The system save dialog asks where; the screen confirmed already. */
    exportPackage: async (id: string): Promise<ExportResult> => {
      let result
      try {
        result = await bridge().projects.exportPackage(id, { file_name: packageFileName(id), confirmed: true })
      } catch (err) {
        throw new Error(messageFor(err))
      }
      if (!result) throw new Error('No file was chosen. Nothing was written.')
      await refreshEvents()
      return result
    },
    /** The system open dialog for a .aiosproj file. Null when cancelled. */
    choosePackage: async (): Promise<{ file_name: string; size_bytes: number; path: string } | null> => bridge().projects.choosePackage(),
    /** POST /projects/import, for the file chosen with `choosePackage`. */
    importPackage: async (path?: string): Promise<ImportOutcome> => {
      if (!path) return { ok: false, error: 'No file was chosen. Nothing was added.' }
      try {
        const result = await bridge().projects.importPackage(path, currentWorkspace())
        await refreshWorkspace()
        return { ok: true, result }
      } catch (err) {
        return { ok: false, error: messageFor(err), code: errorCode(err) }
      }
    },
    /** GET /projects/{id}/evidence */
    evidence: (id: string) => s().events.filter((e) => e.project_id === id),
    /** POST /evidence/export (F-07): a save dialog, then the writer builds and signs the copy. */
    exportEvidence: async (scope: { project_id: string } | { from: string; to: string }): Promise<EvidenceExportResult> => {
      let result
      try {
        const input = 'project_id' in scope ? ({ scope: 'project', project_id: scope.project_id } as const) : ({ scope: 'range', from: scope.from, to: scope.to } as const)
        result = await bridge().evidence.export(input)
      } catch (err) {
        throw new Error(messageFor(err))
      }
      if (!result) throw new Error('No file was chosen. Nothing was written.')
      await refreshEvents()
      return result
    },
  },

  /** GET, POST, PATCH, DELETE /projects/{id}/conversations */
  conversations: {
    list: (projectId: string) => s().conversations.filter((c) => c.project_id === projectId),
    create: async (projectId: string, title?: string): Promise<Conversation | undefined> => {
      const created = await change(
        'Conversation not started',
        () => bridge().conversations.create(projectId, title),
        () => Promise.all([refreshConversations([projectId]), refreshEvents()]),
      )
      if (!created) return undefined
      const conv = toConversation(created)
      useStore.setState((st) => ({ conversations: [...st.conversations.filter((c) => c.id !== conv.id), conv] }))
      return conv
    },
    rename: (id: string, title: string) => void change('Not renamed', () => bridge().conversations.update(id, { title }), afterConversation(id)),
    archive: (id: string, archived = true) =>
      void change(archived ? 'Not archived' : 'Not restored', () => bridge().conversations.update(id, { archived }), afterConversation(id)),
    remove: (id: string) => void change('Conversation not deleted', () => bridge().conversations.remove(id)),
    /** Search the web, for this conversation only (F1). False when it could not be switched. */
    setWebSearch: async (id: string, on: boolean): Promise<boolean> => {
      const saved = await change(on ? 'Search the web not switched on' : 'Search the web not switched off', () => bridge().conversations.update(id, { web_search: on }), afterConversation(id))
      return saved !== undefined
    },
    setModel: (id: string, modelId: string) =>
      void change('AI model not changed', () => bridge().conversations.update(id, { model_id: modelId }), afterConversation(id)),
    /** The answer to "Which AI model should carry on?": the conversation continues on it. */
    chooseModel: async (id: string, modelId: string) => {
      const saved = await change('AI model not changed', () => bridge().conversations.update(id, { model_id: modelId }), afterConversation(id))
      if (saved) s().answerModelChoice(modelId) // a failure shows its reason and the dialog stays
    },
    /** POST /conversations/{id}/provider, with the confirmation rules (M-09). */
    /** ``resourceId``: which linked resource when moving to "resource" (default: the first linked);
     * ``modelId``: which of its models (default: its first). */
    setProvider: (id: string, to: ProviderType, confirmed: boolean, resourceId?: string, modelId?: string) =>
      void change(
        'Not moved',
        () => bridge().conversations.setProvider(id, to, confirmed, resourceId, modelId),
        async () => {
          clearRefusal(id)
          await afterConversation(id)()
          await loadMessages(id)
        },
      ),
    /** Back to this computer (never asks), and wait until it is done: true when moved. */
    moveBack: async (id: string): Promise<boolean> => {
      const done = await change(
        'Not moved',
        () => bridge().conversations.setProvider(id, 'local', false),
        async () => {
          clearRefusal(id)
          await afterConversation(id)()
          await loadMessages(id)
        },
      )
      return done !== undefined
    },
    /** GET /conversations/{id}/messages: loads them into the store when a conversation opens. */
    load: (id: string) => void loadMessages(id).catch((err: unknown) => reportFailure(err, 'Messages not loaded')),
    messages: (id: string) => s().messages.filter((m) => m.conversation_id === id),
    /** POST /conversations/{id}/messages */
    /** ``review``: open the question on Review (the line under the message box). */
    /** ``mode``: Use my knowledge (Auto, Chosen files or Off). */
    /** ``attachmentIds``: the files of this conversation that go with it (Files in a conversation B10). */
    /** ``askedAgain``: the last try was refused because it was no longer as shown. */
    send: async (
      id: string,
      text: string,
      knowledgeIds: string[] = [],
      review = false,
      mode?: KnowledgeMode,
      attachmentIds: string[] = [],
      askedAgain?: AskedAgain,
    ): Promise<SendResult> => {
      // A linked cloud AI model asks every time ("Allow once"); nothing is sent until it is allowed.
      // The question says which private details will be hidden; if that check cannot be made,
      // nothing is asked and nothing is sent.
      const toResource = s().conversations.find((c) => c.id === id)?.current_provider === 'resource'
      const answer: AllowOnceAnswer | 'failed' = toResource ? await askAllowOnce(id, false, text, review, { ids: knowledgeIds, mode, files: attachmentIds, searchId: askedAgain?.searchId }, askedAgain?.why) : { allowed: false, sendOnce: [] }
      if (answer === 'failed') return { ok: false, reason: 'masking_failed', detail: 'Nothing was sent.' }
      // "Answer on this computer" (F11): the conversation comes back here, which never asks.
      const here = !!answer.here && (await api.conversations.moveBack(id))
      const allowed = answer.allowed
      if (toResource && !allowed && !here && !answer.own) return { ok: false, reason: 'not_allowed', detail: 'Nothing was sent.' }
      const held = async (names: string[], sid: string | undefined): Promise<SendResult> => {
        const again = await afterHeld(id, names, sid)
        return again ? api.conversations.send(id, text, knowledgeIds, false, mode, attachmentIds, again) : { ok: false, reason: 'search_cancelled', detail: 'Nothing was sent.' }
      }
      // Search the web is on: the question is searched for first, each round checked (F3 to F6).
      let searchId = askedAgain?.searchId
      const conv = s().conversations.find((c) => c.id === id)
      if (!askedAgain && !answer.own && conv?.web_search && !searchesItself(conv, useExtras.getState().linkedResources)) {
        const searched = await searchFirst(id, text, allowed, answer.sendOnce, knowledgeIds)
        if (searched === 'cancelled') return { ok: false, reason: 'search_cancelled', detail: 'Nothing was sent.' }
        if ('error' in searched) return { ok: false, reason: searched.error === 'masking_failed' ? 'masking_failed' : 'error', detail: 'Nothing was sent.' }
        searchId = searched.searchId ?? undefined
        if (searched.held?.length && toResource && !here) return held(searched.held, searchId)
      }
      // The words appear as they are written; the stored messages replace them when it ends.
      const endLive = watchAnswer(id, text)
      try {
        const exchange = await bridge().conversations.send(
          id,
          text,
          knowledgeIds,
          allowed,
          answer.sendOnce,
          mode,
          searchId,
          attachmentIds.length ? attachmentIds : undefined,
          answer.preparedId,
        )
        endLive()
        clearRefusal(id)
        // refreshHealth: a graphics-card-to-processor fallback during this answer shows its notice now (D-06).
        await Promise.all([loadMessages(id), afterConversation(id)(), refreshHealthQuietly()])
        settleEvidence(id)
        refreshTitleSoon(id)
        offerContinueIfDropped(id, exchange?.assistant)
        return { ok: true }
      } catch (err) {
        endLive()
        await Promise.all([loadMessages(id), refreshEvents()]).catch(() => undefined) // a refusal is recorded
        const code = errorCode(err)
        if (code === 'message_too_large') return { ok: false, reason: 'too_large', detail: messageFor(err) }
        if (code === 'no_model') return { ok: false, reason: 'no_model', detail: messageFor(err) }
        if (code === 'model_missing') {
          // The conversation's AI model was removed. Another one never answers without asking (K-06):
          // the dialog asks which one carries on, and the message stays in the box.
          const removed = s().conversations.find((c) => c.id === id)?.model_id ?? ''
          useStore.setState({ modelChoice: { conversation_id: id, deleted_model_name: removed, pending_text: text } })
          return { ok: false, reason: 'model_missing', detail: messageFor(err) }
        }
        if (code === 'company_unreachable') {
          // Nothing was sent. The person chooses: carry on here, or stay and try later (M-09).
          useStore.setState({ continueLocally: { conversation_id: id, pending_text: text } })
          void refreshSystem().catch(() => undefined)
          return { ok: false, reason: 'company_unreachable', detail: messageFor(err) }
        }
        if (code === 'masking_failed') return { ok: false, reason: 'masking_failed', detail: messageFor(err) }
        if (code === 'search_names_hidden') return held([], searchId)
        if (NOT_AS_SHOWN.has(code)) return api.conversations.send(id, text, knowledgeIds, false, mode, attachmentIds, { why: messageFor(err), searchId })
        if (code && RESOURCE_REFUSALS.has(code)) {
          useStore.setState({ resourceRefusal: { conversation_id: id, code } })
          return { ok: false, reason: code as ResourceRefusal, detail: messageFor(err) }
        }
        return { ok: false, reason: 'error', detail: messageFor(err) }
      }
    },
    /** POST /conversations/{id}/stop for the answer being written now; the words so far are kept. */
    stop: () => {
      const answering = s().generation?.conversation_id
      if (!answering) return
      void bridge()
        .conversations.stop(answering)
        .catch((err: unknown) => {
          if (errorCode(err) !== 'not_generating') reportFailure(err, 'Not stopped')
        })
    },
    /** ``knowledgeIds``: the documents chosen in the composer, asked with again. */
    regenerate: async (id: string, knowledgeIds: string[] = [], mode?: KnowledgeMode, askedAgain?: AskedAgain): Promise<void> => {
      const toResource = s().conversations.find((c) => c.id === id)?.current_provider === 'resource'
      const answer: AllowOnceAnswer | 'failed' = toResource ? await askAllowOnce(id, true, null, false, { ids: knowledgeIds, mode, searchId: askedAgain?.searchId }, askedAgain?.why) : { allowed: false, sendOnce: [] }
      if (answer === 'failed') {
        useStore.getState().toast({ kind: 'deny', title: 'Not asked again', description: 'AIOS could not check this message, so it did not send it. Nothing left this computer.' })
        return
      }
      const here = !!answer.here && (await api.conversations.moveBack(id))
      const allowed = answer.allowed
      if (toResource && !allowed && !here && !answer.own) return
      const held = async (names: string[], sid: string | undefined): Promise<void> => {
        const again = await afterHeld(id, names, sid)
        if (again) return api.conversations.regenerate(id, knowledgeIds, mode, again)
      }
      // The answer used the web, but its page text is gone (the app was closed, or a day passed;
      // AIOS keeps it only in memory). With Search the web on, search again first, with the check.
      let searchId = askedAgain?.searchId
      const conv = s().conversations.find((c) => c.id === id)
      const mine = s().messages.filter((m) => m.conversation_id === id)
      const last = mine[mine.length - 1]
      const question = [...mine].reverse().find((m) => m.role === 'user')
      if (!askedAgain && !answer.own && conv?.web_search && last?.web && !last.web.pages_kept && question && s().settings.allow_web_search !== false && !searchesItself(conv, useExtras.getState().linkedResources)) {
        const searched = await searchFirst(id, question.content, allowed, answer.sendOnce, knowledgeIds, true)
        if (searched === 'cancelled') return
        if ('error' in searched) {
          useStore.getState().toast({ kind: 'deny', title: 'Not asked again', description: 'Nothing was sent.' })
          return
        }
        searchId = searched.searchId ?? undefined
        if (searched.held?.length && toResource && !here) return held(searched.held, searchId)
      }
      const endLive = watchAnswer(id, null, true)
      try {
        const exchange =
          searchId || answer.preparedId
            ? await bridge().conversations.regenerate(id, allowed, knowledgeIds, answer.sendOnce, mode, searchId, answer.preparedId)
            : await bridge().conversations.regenerate(id, allowed, knowledgeIds, answer.sendOnce, mode)
        endLive()
        clearRefusal(id)
        await loadMessages(id)
        await Promise.all([refreshEvents(), refreshHealthQuietly()])
        settleEvidence(id)
        offerContinueIfDropped(id, exchange?.assistant)
      } catch (err) {
        endLive()
        const code = errorCode(err)
        if (code && RESOURCE_REFUSALS.has(code)) {
          // The earlier answer is back (the backend took the new one back); say why above the box.
          await Promise.all([loadMessages(id), refreshEvents()]).catch(() => undefined)
          useStore.setState({ resourceRefusal: { conversation_id: id, code } })
        } else if (code === 'search_names_hidden') {
          await loadMessages(id).catch(() => undefined)
          return held([], searchId)
        } else if (NOT_AS_SHOWN.has(code)) {
          await loadMessages(id).catch(() => undefined)
          return api.conversations.regenerate(id, knowledgeIds, mode, { why: messageFor(err), searchId })
        } else {
          await loadMessages(id).catch(() => undefined) // the earlier answer, cleared when asked again
          reportFailure(err, 'Not asked again')
        }
      }
    },
    /** Ask again whether to carry on here with an answer the company server left unfinished. */
    offerContinueLocally: (id: string, partialMessageId: string) =>
      useStore.setState({ continueLocally: { conversation_id: id, partial_message_id: partialMessageId } }),
    /**
     * "Continue on this computer" (M-09): move to this computer (moving to Local never asks) and carry
     * on there: the message that could not be sent, or the answer that was cut off. The words show as
     * they are written. True when it was answered here.
     */
    continueLocally: async (id: string, input: { partialMessageId: string } | { text: string }): Promise<boolean> => {
      useStore.setState({ continueLocally: null })
      const endLive = watchAnswer(id, 'text' in input ? input.text : null)
      try {
        await bridge().conversations.continueLocally(id, input)
        endLive()
        await Promise.all([loadMessages(id), afterConversation(id)(), refreshHealthQuietly()])
        settleEvidence(id)
        s().toast({ kind: 'success', title: 'Carrying on on this computer', description: 'This conversation now runs on this computer. Nothing more is sent to the company server.' })
        return true
      } catch (err) {
        endLive()
        await Promise.all([loadMessages(id), afterConversation(id)()]).catch(() => undefined)
        reportFailure(err, 'Not carried on here')
        return false
      }
    },
  },

  /**
   * Hiding private details before they reach a cloud AI model: the preview under the message box,
   * in Allow once and the move question; the person's choices; the record of a sent message.
   */
  masking: {
    /** Null when nothing can be said (an error, or not on a cloud model); "failed": the check failed. */
    preview: async (id: string, input: MaskPreviewInput): Promise<MaskPreview | null | 'failed'> => {
      try {
        return await bridge().conversations.maskingPreview(id, input)
      } catch (err) {
        return errorCode(err) === 'masking_failed' ? 'failed' : null
      }
    },
    /** "Always send in this conversation" (send), "Hide this" (hide), or back to AIOS (null). */
    choose: async (id: string, value: string, choice: MaskChoice): Promise<boolean> => {
      try {
        await bridge().conversations.maskingChoice(id, value, choice)
        return true
      } catch (err) {
        reportFailure(err, 'Not changed')
        return false
      }
    },
    /** "Hide this one": one copy of a name typed in lower case (true), or as written again. */
    hideCopy: async (id: string, copy: string, hide: boolean): Promise<boolean> => {
      try {
        await bridge().conversations.maskingCopy(id, copy, hide)
        return true
      } catch (err) {
        reportFailure(err, 'Not changed')
        return false
      }
    },
    record: async (id: string, messageId: string): Promise<MaskRecord | null> => {
      try {
        return await bridge().conversations.maskingRecord(id, messageId)
      } catch (err) {
        reportFailure(err, 'Not shown')
        return null
      }
    },
    settings: async (): Promise<MaskingSettings | null> => {
      try {
        return await bridge().settings.masking()
      } catch {
        return null
      }
    },
    update: async (categories: Record<string, boolean>): Promise<MaskingSettings | null> => {
      try {
        return await bridge().settings.updateMasking(categories)
      } catch (err) {
        reportFailure(err, 'Not changed')
        return null
      }
    },
    /** The better names model (Settings, Privacy). */
    namesModel: async (): Promise<NamesModel | null> => {
      try {
        return await bridge().settings.namesModel()
      } catch {
        return null
      }
    },
    downloadNamesModel: async (): Promise<NamesModel | null> => {
      try {
        return await bridge().settings.downloadNamesModel()
      } catch (err) {
        reportFailure(err, 'Not downloaded')
        return null
      }
    },
    terms: async (workspaceId: string): Promise<MaskingTerm[]> => {
      try {
        return await bridge().settings.maskingTerms(workspaceId)
      } catch {
        return []
      }
    },
    /** "Always hide" (hide) or "Never hide" (allow), for every conversation of the workspace. */
    addTerm: async (workspaceId: string, term: string, kind: 'hide' | 'allow'): Promise<MaskingTerm | null> => {
      try {
        return await bridge().settings.addMaskingTerm(workspaceId, term, kind)
      } catch (err) {
        reportFailure(err, 'Not added')
        return null
      }
    },
    removeTerm: async (workspaceId: string, termId: string): Promise<boolean> => {
      try {
        await bridge().settings.removeMaskingTerm(workspaceId, termId)
        return true
      } catch (err) {
        reportFailure(err, 'Not removed')
        return false
      }
    },
  },

  /** GET /providers/status */
  providers: {
    status: () => ({ local_ready: s().health.engine === 'ready' || s().health.engine === 'idle_unloaded', company: s().health.company }),
  },

  /** GET /system/hardware, POST /system/benchmark */
  system: {
    hardware: () => s().hardware,
    /** Measures this computer again: free space changes when the person removes files. */
    recheck: (): Promise<void> => refreshModels(true),
    /** Starts the AI model with the default one and times a short answer. The result is kept by the backend. */
    benchmark: async (): Promise<void> => {
      try {
        await bridge().models.benchmark()
      } catch (err) {
        reportFailure(err, 'Speed test not run')
      }
      await Promise.all([refreshModels().catch(() => undefined), refreshHealthQuietly()])
    },
    dismissFallbackNotice: () => s().dismissFallbackNotice(),
    /** POST /system/support-bundle: the system save dialog asks where, the backend zips the logs. */
    supportBundle: async (): Promise<{ ok: true; file_name: string; path: string } | { ok: false; cancelled: boolean; error: string }> => {
      try {
        const bundle = await bridge().system.supportBundle()
        if (!bundle) return { ok: false, cancelled: true, error: '' }
        return { ok: true, file_name: bundle.file_name, path: bundle.path }
      } catch (err) {
        return { ok: false, cancelled: false, error: messageFor(err) }
      }
    },
  },

  /** GET /models, POST /models/downloads, POST /models/import, DELETE /models/{id} */
  models: {
    installed: () => s().installedModels,
    /** From the AI model's publisher, resumable. Progress is polled into the store until it is checked and installed. */
    download: (entryId: string) =>
      void bridge()
        .models.download(entryId)
        .then(() => refreshDownloads())
        .catch((err: unknown) => reportFailure(err, 'Download not started')),
    pause: (entryId: string) =>
      void bridge()
        .models.pauseDownload(entryId)
        .then(() => refreshDownloads())
        .catch((err: unknown) => reportFailure(err, 'Download not paused')),
    resume: (entryId: string) =>
      void bridge()
        .models.resumeDownload(entryId)
        .then(() => refreshDownloads())
        .catch((err: unknown) => reportFailure(err, 'Download not carried on')),
    /** "Try again" while the publisher cannot be reached: ask now instead of waiting for the next
     * automatic attempt. A download still waiting is paused first, then carried on from its saved part. */
    retryNow: (entryId: string) =>
      void (async () => {
        if (s().downloads[entryId]?.status === 'downloading') await bridge().models.pauseDownload(entryId)
        await bridge().models.resumeDownload(entryId)
      })()
        .then(() => refreshDownloads())
        .catch((err: unknown) => reportFailure(err, 'Download not carried on')),
    cancel: (entryId: string) =>
      void bridge()
        .models.cancelDownload(entryId)
        .then(() => refreshDownloads())
        .catch((err: unknown) => reportFailure(err, 'Download not cancelled')),
    /** Pick a .gguf file; it is installed only if it is this catalogue entry byte for byte. */
    importOffline: async (entryId: string): Promise<void> => {
      const file = await bridge().models.chooseFile()
      if (!file) return
      s().toast({ kind: 'info', title: 'Checking the AI model file', description: `${file.file_name} is checked against the list of AI models.` })
      const model = await change('AI model not installed', () => bridge().models.importFile(file.path, entryId), () =>
        Promise.all([refreshModels(), refreshEvents(), refreshSettings()]),
      )
      if (model) s().toast({ kind: 'success', title: `${model.name} installed`, description: 'AIOS checked it is the genuine, unmodified file.' })
    },
    /** Model files that came with the installer (offline package, MVP 10.1); none outside the desktop app. */
    packageFiles: async (): Promise<PackageFile[]> => bridge().models.packageFiles().catch(() => []),
    /**
     * Offline package (MVP 10.1): each model file that came with the installer is checked like an import
     * (size, fingerprint, review) and installed; one that fails is removed and the reason shown. True when
     * `entryId` is installed from it, so nothing needs downloading.
     */
    installFromPackage: async (entryId: string): Promise<boolean> => {
      const files = await api.models.packageFiles()
      let wanted = false
      for (const file of files) {
        const model = await change(`${file.file_name} was not installed`, () => bridge().models.installPackageFile(file.file_name), async () => undefined)
        if (model?.id === entryId) wanted = true
        if (model) s().toast({ kind: 'success', title: `${model.name} installed`, description: 'From the installer package. AIOS checked it is the genuine, unmodified file.' })
      }
      if (files.length) await Promise.all([refreshModels(), refreshEvents(), refreshSettings()])
      return wanted
    },
    remove: async (id: string): Promise<{ ok: true } | { ok: false; reason: string }> => {
      try {
        await bridge().models.remove(id)
        await Promise.all([refreshModels(), refreshEvents(), refreshSettings()])
        return { ok: true }
      } catch (err) {
        return { ok: false, reason: messageFor(err) }
      }
    },
    setDefault: (id: string | null) => {
      s().setDefaultModel(id)
      void updateSettings({ default_model_id: id })
    },
  },

  /** GET /search?q= */
  search: async (q: string): Promise<SearchHit[]> => bridge().search.query(q, currentWorkspace()),

  /** GET, PATCH /settings; the update check runs in Electron main's updater */
  settings: {
    get: () => s().settings,
    update: updateSettings,
    /** "Check now": a new version of AIOS and newly listed AI models. */
    checkForUpdates: async (): Promise<void> => {
      try {
        applySettings(await bridge().settings.checkForUpdates())
      } catch (err) {
        reportFailure(err, 'Update check failed')
      }
      // The bundled list of AI models stays in use when it cannot be checked; the update result is what was asked.
      await checkCatalogue()
    },
    /** POST /models/catalogue/check: ask which list of AI models the publisher offers (runs even while the daily check is off). */
    checkCatalogue,
    /** The desktop app installs an update when AIOS closes (Electron main's updater). */
    /** "Install when I close AIOS" (M-18): the signed update installs when AIOS closes. */
    installUpdate: async (): Promise<void> => {
      try {
        const { scheduled } = await bridge().settings.installUpdate()
        const version = s().settings.update_available?.version
        if (scheduled) {
          useStore.setState({ updateScheduled: true })
          s().toast({ kind: 'success', title: `AIOS ${version ?? ''} installs when you close AIOS`.replace('  ', ' '), description: 'Your data is backed up first and put back if anything goes wrong. Keep working until then.' })
        } else {
          s().toast({ kind: 'info', title: 'There is no update to install', description: 'Check now looks for a new version of AIOS. Nothing was changed.' })
        }
      } catch (err) {
        reportFailure(err, 'The update was not set to install')
      }
    },
    dismissUpdateNotice: () => s().dismissUpdateNotice(),
  },

  /** Backup (decision D3): PUT /backup/location, POST /backup. */
  backup: {
    /** The system folder dialog, then the folder is saved as where backups go. */
    chooseLocation: async (): Promise<void> => {
      try {
        const folder = await bridge().setup.chooseBackupLocation()
        if (folder) applyStatus(await bridge().setup.setBackupLocation(folder))
      } catch (err) {
        reportFailure(err, 'Backup folder not saved')
      }
    },
    /** "Set up later": no backup folder (PUT /backup/location with null). */
    setUpLater: async (): Promise<void> => {
      try {
        applyStatus(await bridge().setup.setBackupLocation(null))
      } catch (err) {
        reportFailure(err, 'Backup folder not saved')
      }
    },
    /** Back up now: a new folder in the chosen location that restore accepts as it is. */
    run: async (): Promise<{ ok: true; result: BackupResult } | { ok: false; error: string }> => {
      try {
        const done = await bridge().setup.backup()
        await Promise.all([refreshStatus(), refreshEvents()])
        return { ok: true, result: { path: done.path, size_bytes: done.size_bytes, at: done.at, conversations: done.conversations } }
      } catch (err) {
        await refreshStatus().catch(() => undefined)
        // The drive was unplugged or the network folder is gone: name the folder (design 0.9.4).
        const folder = s().settings.backup_location
        if (errorCode(err) === 'backup_location_unavailable' && folder) {
          return { ok: false, error: `AIOS could not reach ${folder}. Check the drive is connected, then try again. Nothing was changed.` }
        }
        return { ok: false, error: messageFor(err) }
      }
    },
  },

  /** Recovery key (decision D4): POST /recovery-key. The key is shown once and kept nowhere. */
  recoveryKey: {
    /** "Save as a file" (test findings, issue 10): the system Save dialog, one .txt file. */
    saveAsFile: async (key: string): Promise<boolean> => {
      try {
        const saved = await bridge().setup.saveRecoveryKey(key)
        if (saved) s().toast({ kind: 'success', title: 'Recovery key saved', description: 'AIOS keeps no copy. Keep the file somewhere safe, not next to your backups.' })
        return saved
      } catch (err) {
        reportFailure(err, 'The recovery key was not saved')
        return false
      }
    },
    createNew: async (): Promise<string | null> => {
      try {
        const created = await bridge().setup.newRecoveryKey()
        await Promise.all([refreshStatus(), refreshEvents()])
        return created.recovery_key
      } catch (err) {
        reportFailure(err, 'No new recovery key')
        return null
      }
    },
  },

  /** POST /restore */
  restore: async (input: { backup_path: string; recovery_key: string }): Promise<RestoreResult> => {
    try {
      // The Restore screen asks before it gets here.
      const restored = await bridge().setup.restore({ backup_path: input.backup_path, recovery_key: input.recovery_key, confirmed: true })
      await refreshStatus()
      await refreshSettings()
      await refreshWorkspace()
      return { ok: true, epoch: restored.epoch ?? null }
    } catch (err) {
      return { ok: false, error: messageFor(err) }
    }
  },

  /** The system folder dialog for the backup to restore from. Null when cancelled. */
  chooseBackupFolder: async (): Promise<string | null> => (await bridge().setup.chooseBackupFolder())?.path ?? null,

  /** Add resources to my AI: GET /resources, POST /resources/{id}/link, DELETE /resources/{id}. The API key
   * is read from the clipboard by Electron main; this window never sees it (invariant 3). */
  resources: {
    /**
     * Links with the API key the person copied. A key that does not look like one, or that the
     * provider refused, comes back as its code for the link dialog to show; other failures are a toast.
     */
    link: async (id: string, monthlyLimit: number | null, language?: string): Promise<LinkResult> => {
      try {
        await bridge().resources.link(id, monthlyLimit, language)
      } catch (err) {
        const code = errorCode(err)
        if (code && LINK_REFUSALS.has(code)) return { ok: false, reason: code as LinkRefusal }
        reportFailure(err, 'Not linked')
        return { ok: false, reason: null }
      }
      await Promise.all([refreshResources(), refreshEvents()]).catch(() => undefined)
      return { ok: true }
    },
    unlink: (id: string) => change('Not unlinked', () => bridge().resources.unlink(id), () => Promise.all([refreshResources(), refreshEvents(), refreshConversations()])),
    /** PATCH /resources/{id}: a new monthly limit in the resource's currency; null: no limit. */
    setLimit: (id: string, monthlyLimit: number | null) => change('Limit not changed', () => bridge().resources.setLimit(id, monthlyLimit), () => refreshResources()),
    /** PATCH /resources/{id}/language: a web search service's search language, from the next search. */
    setLanguage: (id: string, language: string) => change('Language not changed', () => bridge().resources.setLanguage(id, language), () => refreshResources()),
    /** GET /resources/search-services */
    loadSearchServices: () => void refreshSearchServices().catch((err: unknown) => reportFailure(err, 'Search services not loaded')),
    /** GET /resources/prices */
    loadPrices: () => void refreshPrices().catch((err: unknown) => reportFailure(err, 'Prices not loaded')),
    /** POST /resources/prices/check (Check again) */
    checkPrices: () => refreshPrices(true).catch((err: unknown) => reportFailure(err, 'Prices not checked')),
    /** A provider's own page (prices or API keys) in the browser. */
    openPage: (url: string) => void bridge().resources.openPage(url).catch(() => undefined),
  },

  /** Add skills to my AI: GET /skills, POST /skills/{id}, PUT /skills/{id}/enabled, DELETE /skills/{id}, POST /skills/file. */
  skills: {
    install: (id: string) => change('Skill not added', () => bridge().skills.install(id), () => Promise.all([refreshSkills(), refreshEvents()])),
    setEnabled: (id: string, enabled: boolean) => {
      // The switch moves at once; the backend's answer follows.
      useExtras.setState((x) => ({ installedSkills: x.installedSkills.map((k) => (k.id === id ? { ...k, enabled } : k)) }))
      // Switching a skill that keeps findings is noted in Activity.
      return change('Skill not changed', () => bridge().skills.setEnabled(id, enabled), () => Promise.all([refreshSkills(), refreshEvents()]))
    },
    remove: (id: string) => change('Skill not removed', () => bridge().skills.remove(id), () => Promise.all([refreshSkills(), refreshEvents()])),
    /** The system file dialog; null when cancelled. */
    chooseFile: async (): Promise<string | null> => {
      try {
        return await bridge().skills.chooseFile()
      } catch (err) {
        reportFailure(err, 'Skill file not chosen')
        return null
      }
    },
    /** What the file holds, read by the backend. Nothing is added yet. */
    checkFile: async (path: string): Promise<SkillFileCheck | null> => {
      try {
        return await bridge().skills.checkFile(path)
      } catch (err) {
        reportFailure(err, 'Skill file not read')
        return null
      }
    },
    installFile: (path: string) => change('Skill not added', () => bridge().skills.installFile(path), () => Promise.all([refreshSkills(), refreshEvents()])),
  },

  /**
   * Network security: GET /network-security, POST /network-security/check, POST .../findings/{id}/explain,
   * DELETE /network-security/findings. The backend reads this computer; nothing here changes it.
   */
  networkSecurity: {
    ...networkActions,
    deleteFindings: async () => {
      await networkActions.deleteFindings()
      await refreshEvents()
    },
  },

  /**
   * My secure knowledge: GET /knowledge, POST /knowledge, POST /knowledge/folder,
   * POST /knowledge/{id}/retry, DELETE /knowledge/{id}. Files are copied into the encrypted store;
   * the originals are never moved or changed.
   */
  /** Files in a conversation v1.0. The backend reads them on this computer; the window gets only
   * what the chips show (never the text, never where a file is). */
  attachments: {
    list: (conversationId: string): Promise<ChatFile[]> => bridge().attachments.list(conversationId),
    /** The + button's Add files: the system dialog opens in Electron main. null: cancelled. */
    pick: (conversationId: string): Promise<AddedChatFiles | null> => bridge().attachments.pick(conversationId),
    /** Files dropped on the conversation or pasted into the box (File objects). */
    add: (conversationId: string, files: readonly File[]): Promise<AddedChatFiles> => bridge().attachments.add(conversationId, files),
    remove: (conversationId: string, fileId: string): Promise<void> => bridge().attachments.remove(conversationId, fileId),
    keep: (conversationId: string, fileId: string): Promise<ChatFile> => bridge().attachments.keep(conversationId, fileId),
  },
  knowledge: {
    /** Read the list again (how far the local model has read each document in full). */
    refresh: (): Promise<void> => refreshKnowledge().catch(() => undefined),
    /** The system file dialog, then the chosen files are copied in and read. */
    addFiles: async (): Promise<void> => {
      try {
        const paths = await bridge().knowledge.chooseFiles()
        if (paths?.length) await addKnowledge(paths.map((p) => nameOf(p)), () => bridge().knowledge.addFiles(paths))
      } catch (err) {
        reportFailure(err, 'Files not added')
      }
    },
    /** The system folder dialog, then what adding it would copy. Nothing is added yet. */
    chooseFolder: async (): Promise<FolderPreview | null> => {
      try {
        const folder = await bridge().knowledge.chooseFolder()
        return folder ? await bridge().knowledge.previewFolder(folder) : null
      } catch (err) {
        reportFailure(err, 'Folder not read')
        return null
      }
    },
    /** Everything in the folder comes in as one collection. */
    addFolder: async (preview: FolderPreview): Promise<void> => {
      const fresh = preview.files.filter((f) => !f.already).map((f) => f.name)
      try {
        await addKnowledge(fresh, () => bridge().knowledge.addFolder(preview.path), preview.name)
      } catch (err) {
        reportFailure(err, 'Folder not added')
      }
    },
    /** Files and folders dropped on the page: loose files together, each folder as its own collection. */
    addDropped: async (batches: { collection: string; path?: string; files: { name: string; path?: string }[] }[]): Promise<void> => {
      const known = batches.flatMap((b) => (b.path ? [] : b.files.filter((f) => f.path)))
      if (!known.length && !batches.some((b) => b.path)) {
        s().toast({ kind: 'info', title: 'Nothing to add', description: 'AIOS could not find those files on this computer.' })
        return
      }
      try {
        if (known.length) {
          const paths = known.map((f) => f.path!)
          await addKnowledge(known.map((f) => f.name), () => bridge().knowledge.addFiles(paths))
        }
        for (const batch of batches) if (batch.path) await addKnowledge([], () => bridge().knowledge.addFolder(batch.path!), batch.collection)
      } catch (err) {
        reportFailure(err, 'Not added')
      }
    },
    /** Where a dropped file is on this computer (desktop app); "" when it is not known. */
    pathOf: (file: File): string => {
      try {
        return bridge().knowledge.pathOf(file)
      } catch {
        return ''
      }
    },
    // A failed reload of the activity record must not report a removal that happened as failed.
    remove: (id: string) =>
      change('Document not removed', () => bridge().knowledge.remove(id), () => Promise.all([refreshKnowledge(), refreshEvents().catch(() => undefined)])),
    retry: async (id: string): Promise<void> => {
      // Shown as being read while AIOS reads the encrypted copy again.
      useExtras.setState((x) => ({ knowledge: x.knowledge.map((d) => (d.id === id ? { ...d, status: 'reading' as const, problem: undefined } : d)) }))
      try {
        const doc = toKnowledgeDoc(await bridge().knowledge.retry(id))
        useExtras.setState((x) => ({ knowledge: x.knowledge.map((d) => (d.id === id ? doc : d)) }))
      } catch (err) {
        await refreshKnowledge().catch(() => undefined)
        reportFailure(err, 'Not read again')
      }
    },
    /** The search model for meaning search (B5). */
    searchModel: async (): Promise<SearchModel | null> => {
      try {
        return await bridge().knowledge.searchModel()
      } catch {
        return null
      }
    },
    downloadSearchModel: async (): Promise<SearchModel | null> => {
      try {
        return await bridge().knowledge.downloadSearchModel()
      } catch (err) {
        reportFailure(err, 'Search model not downloaded')
        return null
      }
    },
    /** How many files are at each stage: one bar for the whole library (F10). */
    progress: async (): Promise<LibraryProgress | null> => {
      try {
        return await bridge().knowledge.progress()
      } catch {
        return null
      }
    },
    /** Collections, and whether Auto may use each (R11). */
    collections: async (): Promise<KnowledgeCollectionInfo[]> => {
      try {
        return await bridge().knowledge.collections()
      } catch {
        return []
      }
    },
    /** The private details AIOS found in a document, each in its sentence. */
    privateDetails: async (id: string): Promise<KnowledgeDetails | null> => {
      try {
        return await bridge().knowledge.privateDetails(id)
      } catch (err) {
        reportFailure(err, 'Private details not shown')
        return null
      }
    },
    /** Hide a value in the whole document (true), do not hide it (false), or as AIOS found it. */
    correctDetail: async (id: string, value: string, hidden: boolean | null): Promise<KnowledgeDetails | null> => {
      try {
        const out = await bridge().knowledge.correctDetail(id, value, hidden)
        void refreshKnowledge().catch(() => undefined)
        return out
      } catch (err) {
        reportFailure(err, 'Not changed')
        return null
      }
    },
    /** Release a held-back document, or keep a document on this computer. */
    setLinkedDocument: async (id: string, change: { released?: boolean; kept?: boolean }): Promise<boolean> => {
      try {
        await bridge().knowledge.setLinkedDocument(id, change)
        await Promise.all([refreshKnowledge(), refreshEvents()]).catch(() => undefined)
        return true
      } catch (err) {
        reportFailure(err, 'Not changed')
        return false
      }
    },
    /** Leave a collection out of automatic use, or use it again. */
    setAutoUse: async (name: string, autoUse: boolean): Promise<KnowledgeCollectionInfo[] | null> => {
      try {
        const out = await bridge().knowledge.setAutoUse(name, autoUse)
        void refreshEvents().catch(() => undefined)
        return out
      } catch (err) {
        reportFailure(err, 'Not changed')
        return null
      }
    },
    /** Security levels: the five levels for the picker, and which can be chosen (F1, F13, C19). */
    levels: async (): Promise<SecurityLevels | null> => {
      try {
        return await bridge().knowledge.levels()
      } catch {
        return null
      }
    },
    /** A collection's level (F2, F3): raising at once, lowering after the window asked. */
    setCollectionLevel: async (name: string, level: SecurityLevel, confirmed = false, removeOwn: string[] = []): Promise<KnowledgeCollectionInfo[] | null> => {
      try {
        const out = await bridge().knowledge.setCollectionLevel(name, level, confirmed, removeOwn)
        // The lists follow in the background: the window does not wait for Activity to reload.
        void Promise.all([refreshKnowledge(), refreshEvents()]).catch(() => undefined)
        return out
      } catch (err) {
        reportFailure(err, 'Security level not changed')
        return null
      }
    },
    /** Raise one document above its collection, or put it back with null (F5, R13). */
    setDocLevel: async (id: string, level: SecurityLevel | null, confirmed = false): Promise<boolean> => {
      try {
        await bridge().knowledge.setDocLevel(id, level, confirmed)
        void Promise.all([refreshKnowledge(), refreshEvents()]).catch(() => undefined)
        return true
      } catch (err) {
        reportFailure(err, 'Security level not changed')
        return false
      }
    },
    /** Save to my knowledge (v1.1): what the save window shows. The local AI writes the summary;
     * nothing is stored (R14). ``messageId``: one answer (F19). Throws, so the window can say why. */
    savedDraft: (conversationId: string, messageId?: string): Promise<SavedDraft> => bridge().knowledge.savedDraft(conversationId, messageId),
    /** Save, or Update the earlier save (B21); the conversation, its answers and the library follow. */
    save: async (input: SavedInput): Promise<SavedResult | null> => {
      try {
        const out = await bridge().knowledge.save(input)
        const conv = useStore.getState().conversations.find((c) => c.id === input.conversation_id)
        await Promise.all([
          refreshConversations(conv ? [conv.project_id] : undefined),
          loadMessages(input.conversation_id),
          refreshKnowledge(),
          refreshEvents(),
        ]).catch(() => undefined)
        return out
      } catch (err) {
        reportFailure(err, 'Not saved to your knowledge')
        return null
      }
    },
    saved: async (docId: string): Promise<SavedResult | null> => {
      try {
        return await bridge().knowledge.saved(docId)
      } catch {
        return null
      }
    },
    /** Edit a saved result's title or summary in the library (F24). */
    editSaved: async (docId: string, patch: SavedPatch): Promise<SavedResult | null> => {
      try {
        const out = await bridge().knowledge.editSaved(docId, patch)
        await Promise.all([refreshKnowledge(), refreshEvents()]).catch(() => undefined)
        return out
      } catch (err) {
        reportFailure(err, 'Not changed')
        return null
      }
    },
    /** How many saved results name a document as a source (C16); 0 when it cannot be read. */
    savedLinks: async (docId: string): Promise<number> => {
      try {
        return await bridge().knowledge.savedLinks(docId)
      } catch {
        return 0
      }
    },
  },
  /** Checks across many files (whole-library spec F11). */
  checks: {
    start: async (conversationId: string, messageId: string): Promise<KnowledgeCheck | null> => {
      try {
        return await bridge().conversations.startCheck(conversationId, messageId)
      } catch (err) {
        reportFailure(err, 'Check not started')
        return null
      }
    },
    list: async (conversationId: string): Promise<KnowledgeCheck[]> => {
      try {
        return await bridge().conversations.checks(conversationId)
      } catch {
        return []
      }
    },
    /** Send an answer written from documents to another model too (R3), or keep it back. */
    addAnswer: async (conversationId: string, messageId: string, added: boolean): Promise<void> => {
      try {
        await bridge().conversations.addAnswer(conversationId, messageId, added)
        await loadMessages(conversationId)
      } catch (err) {
        reportFailure(err, 'Not changed')
      }
    },
    stop: async (conversationId: string, checkId: string): Promise<KnowledgeCheck | null> => {
      try {
        return await bridge().conversations.stopCheck(conversationId, checkId)
      } catch (err) {
        reportFailure(err, 'Check not stopped')
        return null
      }
    },
  },

  /** GET /setup/status, POST /setup/store, POST /setup/complete */
  firstRun: {
    /** Creates the store; the key comes back exactly once. */
    issueRecoveryKey: async (): Promise<{ ok: true; key: string } | { ok: false; alreadyIssued: boolean; error: string }> => {
      try {
        const created = await bridge().setup.createStore()
        useStore.setState((st) => ({
          recoveryKey: created.recovery_key,
          stream: { ...st.stream, stream_id: created.stream_id, signer_key_id: created.signing_key_id },
        }))
        return { ok: true, key: created.recovery_key }
      } catch (err) {
        // The storage was created while setting up (or before AIOS was closed) and its key is not
        // in this window any more: the keys are wrapped again under a new key, shown once.
        if (errorCode(err) === 'store_exists') {
          try {
            const fresh = await bridge().setup.newRecoveryKey()
            useStore.setState({ recoveryKey: fresh.recovery_key })
            return { ok: true, key: fresh.recovery_key }
          } catch (again) {
            return { ok: false, alreadyIssued: true, error: messageFor(again) }
          }
        }
        return { ok: false, alreadyIssued: errorCode(err) === 'store_exists', error: messageFor(err) }
      }
    },
    setProgress: (patch: { step?: number; stepId?: string; keyShownUnconfirmed?: boolean }) => s().setSetupProgress(patch),
    complete: async (): Promise<boolean> => {
      try {
        const done = await bridge().setup.complete()
        await refreshStatus()
        await refreshWorkspace()
        useStore.setState((st) => ({ ui: { ...st.ui, firstRunComplete: true, lastProjectId: done.default_project_id } }))
        return true
      } catch (err) {
        reportFailure(err, 'Setup could not finish')
        return false
      }
    },
  },

  /**
   * Pictures and videos made on the company's GPU server (R-7). The screen keeps its own list
   * (`features/media/useMedia`); these calls report failures as toasts and return undefined.
   */
  media: {
    status: () => bridge().media.status(),
    list: (projectId: string) => bridge().media.list(projectId),
    get: (id: string) => bridge().media.get(id),
    content: (id: string) => bridge().media.content(id),
    /** `confirmation_required` is returned, not shown, so the screen can ask first. */
    create: async (projectId: string, input: MediaCreate): Promise<{ ok: true; item: MediaItem } | { ok: false; code: string }> => {
      try {
        const item = await bridge().media.create(projectId, input)
        void refreshEvents()
        return { ok: true, item }
      } catch (err) {
        const code = errorCode(err)
        if (code !== 'confirmation_required') reportFailure(err, input.kind === 'video' ? 'Video not started' : 'Picture not started')
        return { ok: false, code }
      }
    },
    cancel: (id: string) => change('Not stopped', () => bridge().media.cancel(id), refreshEvents),
    save: async (id: string): Promise<boolean> => {
      const saved = await change('Not saved', () => bridge().media.save(id), refreshEvents)
      if (saved) s().toast({ kind: 'success', title: 'Saved', description: saved.path })
      return !!saved
    },
    remove: async (id: string): Promise<boolean> => {
      const done = await change('Not deleted', async () => {
        await bridge().media.remove(id)
        return true
      }, refreshEvents)
      return !!done
    },
  },
}
