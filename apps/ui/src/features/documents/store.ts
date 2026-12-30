import { useEffect } from 'react'
import { create } from 'zustand'
import { errorCode, type DocumentEstimate, type DocumentKind, type DocumentPick, type DocumentPlanInput, type DocumentPlanUpdate, type DocumentProgress, type DocumentRun, type WrittenDocument } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { loadMessages, messageFor, refreshConversations, refreshEvents } from '@/bridge/live'
import { useKnowledgeUse } from '@/features/chat/knowledgeUse'
import { askAllowOnce } from '@/lib/allowOnce'
import type { ResourceRefusal } from '@/lib/api'
import { useStore } from '@/lib/store'
import type { Conversation, Message } from '@/lib/types'

/**
 * Documents as output v1.0. The documents of each conversation as the backend has them (nothing
 * of a document is kept in the window alone, R6), plus what is happening now: a plan being made,
 * a document being written or changed, and the view open beside the conversation.
 */

/** A request in progress before its card exists: the plan (F4) or a change (F10). */
export interface Planning {
  conversationId: string
  kind: DocumentKind
  /** "starting": the AI model is loading (design: Starting up). */
  phase: 'starting' | 'planning'
  question: string
  at: string
}

/** A card the window shows in place of a plan (C15, B9 failure) or under a card (C14). */
export type DocumentNotice =
  | { kind: 'local_only'; conversationId: string; question: string; input: DocumentPlanInput; at: string }
  | { kind: 'plan_failed'; conversationId: string; question: string; input: DocumentPlanInput; at: string }
  | { kind: 'limit'; conversationId: string; documentId: string }

export interface Running {
  documentId: string
  conversationId: string
  mode: 'write' | 'change'
  at: string
  /** For a change: the request, so the card can name what is written again. */
  request?: string
}

/** What Allow once allowed for a document (R4): a longer plan that costs more asks again. */
interface Allowed {
  sendOnce: string[]
  costHigh: number | null
}

interface DocumentsState {
  docs: Record<string, WrittenDocument>
  byConversation: Record<string, string[]>
  /** Create a document (F3): the kind picked for the next message, by conversation. */
  pick: Record<string, DocumentPick | null>
  /** The view beside the conversation (F7), with the version shown. */
  view: { conversationId: string; documentId: string; version: number | null; /** Read in the writing card: the section to show. */ section?: number | null } | null
  planning: Record<string, Planning | null>
  running: Record<string, Running | null>
  progress: Record<string, DocumentProgress>
  notices: Record<string, DocumentNotice | null>
  allowed: Record<string, Allowed>
  /** The plan form open on a card (F4). */
  editing: Record<string, boolean>
  setPick: (conversationId: string, pick: DocumentPick | null) => void
  open: (conversationId: string, documentId: string, version?: number | null, section?: number | null) => void
  close: () => void
  setEditing: (documentId: string, on: boolean) => void
  load: (conversationId: string) => Promise<void>
  refresh: (documentId: string) => Promise<WrittenDocument | null>
  clearNotice: (conversationId: string) => void
}

export const useDocuments = create<DocumentsState>((set) => ({
  docs: {},
  byConversation: {},
  pick: {},
  view: null,
  planning: {},
  running: {},
  progress: {},
  notices: {},
  allowed: {},
  editing: {},
  setPick: (conversationId, pick) => set((s) => ({ pick: { ...s.pick, [conversationId]: pick } })),
  open: (conversationId, documentId, version = null, section = null) => set({ view: { conversationId, documentId, version, section } }),
  close: () => set({ view: null }),
  setEditing: (documentId, on) => set((s) => ({ editing: { ...s.editing, [documentId]: on } })),
  load: async (conversationId) => {
    try {
      const list = await bridge().documents.list(conversationId)
      set((s) => {
        const docs = { ...s.docs }
        for (const d of list) docs[d.id] = d
        return { docs, byConversation: { ...s.byConversation, [conversationId]: list.map((d) => d.id) } }
      })
    } catch {
      // The cards say "not found" on their own; the conversation still opens.
    }
  },
  refresh: async (documentId) => {
    try {
      const doc = await bridge().documents.get(documentId)
      set((s) => {
        const ids = s.byConversation[doc.conversation_id] ?? []
        return {
          docs: { ...s.docs, [doc.id]: doc },
          byConversation: ids.includes(doc.id) ? s.byConversation : { ...s.byConversation, [doc.conversation_id]: [...ids, doc.id] },
        }
      })
      return doc
    } catch (err) {
      if (errorCode(err) === 'not_found' || errorCode(err) === 'document_not_found') {
        set((s) => {
          const docs = { ...s.docs }
          delete docs[documentId]
          return { docs }
        })
      }
      return null
    }
  },
  clearNotice: (conversationId) => set((s) => ({ notices: { ...s.notices, [conversationId]: null } })),
}))

/** The first version is still being written: no copy of it is saved yet. A change is different, the
    versions before it are finished and can be saved meanwhile. */
export function useBeingWritten(doc: WrittenDocument): boolean {
  return useDocuments((s) => doc.status === 'writing' || (s.running[doc.conversation_id]?.documentId === doc.id && s.running[doc.conversation_id]?.mode === 'write'))
}

/** Loads a conversation's documents when it opens. */
export function useConversationDocuments(conversationId: string): WrittenDocument[] {
  const load = useDocuments((s) => s.load)
  useEffect(() => {
    void load(conversationId)
  }, [conversationId, load])
  const ids = useDocuments((s) => s.byConversation[conversationId])
  const docs = useDocuments((s) => s.docs)
  return (ids ?? []).map((id) => docs[id]).filter((d): d is WrittenDocument => !!d)
}

const toast = (t: Parameters<ReturnType<typeof useStore.getState>['toast']>[0]) => useStore.getState().toast(t)
const patch = <K extends 'planning' | 'running' | 'notices'>(key: K, conversationId: string, value: DocumentsState[K][string]) =>
  useDocuments.setState((s) => ({ [key]: { ...s[key], [conversationId]: value } }) as Partial<DocumentsState>)

/** The question shows in the conversation at once, as a sent message does. */
function showQuestion(conversation: Conversation, text: string, askedFor: DocumentPick | null): () => void {
  const id = `sending-doc-${Date.now()}`
  const pending: Message = {
    id,
    conversation_id: conversation.id,
    role: 'user',
    content: text,
    classification_effective: conversation.classification_effective,
    classification_source: conversation.classification_source,
    status: 'complete',
    provider: conversation.current_provider,
    model_id: conversation.model_id,
    prompt_tokens: 0,
    completion_tokens: 0,
    created_at: new Date().toISOString(),
    asked_for: askedFor,
  }
  useStore.setState((s) => ({ messages: [...s.messages, pending] }))
  return () => {
    // "Asked with" was noted against this passing message: it goes on to the one that was kept.
    const names = useKnowledgeUse.getState().askedWith[id]
    const kept = useStore.getState().messages.filter((m) => m.conversation_id === conversation.id && m.role === 'user' && m.id !== id && m.content.trim() === text.trim()).at(-1)
    if (names && kept) useKnowledgeUse.getState().recordSent(kept.id, names)
    useStore.setState((s) => ({ messages: s.messages.filter((m) => m.id !== id) }))
  }
}

/** "Starting up" while the AI model loads, from the same generation state an answer uses. */
function watchStartingUp(conversationId: string): () => void {
  let done = false
  const tick = async () => {
    if (done) return
    try {
      const g = await bridge().conversations.generation(conversationId)
      const now = useDocuments.getState().planning[conversationId]
      if (!done && now) patch('planning', conversationId, { ...now, phase: g.phase === 'loading_engine' ? 'starting' : 'planning' })
    } catch {
      // The plan's own answer says what happened.
    }
    if (!done) setTimeout(() => void tick(), 700)
  }
  void tick()
  return () => {
    done = true
  }
}

export type DocumentAsk = { handled: false } | { handled: true; ok: boolean; keepText?: boolean }

const kindOfPick = (pick: DocumentPick | null | undefined): Pick<DocumentPlanInput, 'kind' | 'file_type'> =>
  pick === 'presentation' ? { kind: 'presentation', file_type: 'pptx' } : pick === 'workbook' ? { kind: 'document', file_type: 'xlsx' } : pick === 'document' ? { kind: 'document', file_type: 'docx' } : {}

/** Allow once for a document (R4): the range for the plan and the most sections AIOS proposes. */
async function allowDocument(conversationId: string, text: string, kind: DocumentKind, sections?: number): Promise<{ allowed: boolean; sendOnce: string[]; estimate: DocumentEstimate | null } | 'failed'> {
  let estimate: DocumentEstimate | null = null
  try {
    estimate = await bridge().documents.estimate(conversationId, kind, sections)
  } catch {
    estimate = null
  }
  const answer = await askAllowOnce(conversationId, false, text, false, undefined, undefined, { kind, estimate, sections: sections ?? null })
  if (answer === 'failed') return 'failed'
  return { ...answer, estimate }
}

/**
 * A message from the composer: a request for a document (B7, or Create a document, F3), a change
 * to one (F10), or an ordinary message (handled: false, sent as before).
 */
export async function askForDocument(conversation: Conversation, text: string, input: Omit<DocumentPlanInput, 'text'> = {}): Promise<DocumentAsk> {
  const state = useDocuments.getState()
  const pick = state.pick[conversation.id] ?? null
  let intent: Awaited<ReturnType<ReturnType<typeof bridge>['documents']['intent']>> = { action: null }
  try {
    intent = await bridge().documents.intent(conversation.id, text)
  } catch {
    if (!pick) return { handled: false }
  }
  if (!pick && !intent.action) return { handled: false }
  // "Make section 2 shorter" changes the document also with its own kind still picked (F10); with
  // another kind picked ("the report" as a presentation) it is a new document (F3).
  const picked = kindOfPick(pick)
  const sameKind = !pick || (picked.kind === intent.kind && (picked.file_type === intent.file_type || (pick === 'document' && intent.file_type === 'pdf')))
  if (intent.action === 'change' && intent.document_id && sameKind) {
    if (pick) state.setPick(conversation.id, null)
    return changeDocument(conversation, intent.document_id, text)
  }
  const kinds = pick ? kindOfPick(pick) : { kind: intent.kind ?? 'document', ...(intent.file_type ? { file_type: intent.file_type } : {}) }
  return planDocument(conversation, text, { ...input, ...kinds, ...(pick ? { asked_for: pick } : {}) })
}

export async function planDocument(conversation: Conversation, text: string, input: Omit<DocumentPlanInput, 'text'>): Promise<DocumentAsk> {
  const conversationId = conversation.id
  const kind: DocumentKind = input.kind ?? 'document'
  // Written from My secure knowledge it stays on this computer (C15): there is nothing to allow.
  const toResource = conversation.current_provider === 'resource' && !input.local && !input.knowledge_ids?.length
  let sendOnce: string[] = []
  let costHigh: number | null = null
  if (toResource) {
    const answer = await allowDocument(conversationId, text, kind)
    if (answer === 'failed') {
      toast({ kind: 'deny', title: 'Nothing was sent', description: 'AIOS could not check this message for private details, so it did not send it.' })
      return { handled: true, ok: false, keepText: true }
    }
    if (!answer.allowed) return { handled: true, ok: false, keepText: true }
    sendOnce = answer.sendOnce
    costHigh = answer.estimate?.cost_high ?? answer.estimate?.cost ?? null
  }
  patch('notices', conversationId, null)
  if (useStore.getState().resourceRefusal?.conversation_id === conversationId) useStore.setState({ resourceRefusal: null })
  patch('planning', conversationId, { conversationId, kind, phase: 'planning', question: text, at: new Date().toISOString() })
  const removeQuestion = showQuestion(conversation, text, input.asked_for ?? null)
  const stopWatching = watchStartingUp(conversationId)
  const finish = async () => {
    stopWatching()
    patch('planning', conversationId, null)
    await loadMessages(conversationId).catch(() => undefined)
    removeQuestion()
  }
  try {
    const result = await bridge().documents.plan(conversationId, { ...input, text, ...(toResource ? { allowed: true, send_once: sendOnce } : {}) })
    if (!result.wanted || !result.document_id) {
      // No file wanted after all (B9): the message is answered as any other.
      stopWatching()
      patch('planning', conversationId, null)
      removeQuestion()
      useDocuments.getState().setPick(conversationId, null)
      return { handled: false }
    }
    useDocuments.getState().setPick(conversationId, null)
    useDocuments.setState((s) => ({ allowed: { ...s.allowed, [result.document_id as string]: { sendOnce, costHigh } } }))
    await useDocuments.getState().refresh(result.document_id)
    await finish()
    // The first plan names the conversation (its title in the list and above it).
    void refreshConversations([conversation.project_id]).catch(() => undefined)
    void refreshEvents().catch(() => undefined)
    // A short request (C2: one table, one slide) is written at once, without a plan.
    if (result.short) void writeDocument(result.document_id)
    return { handled: true, ok: true }
  } catch (err) {
    const code = errorCode(err)
    await finish()
    if (code === 'knowledge_local_only') {
      patch('notices', conversationId, { kind: 'local_only', conversationId, question: text, input: { ...input, text }, at: new Date().toISOString() })
      return { handled: true, ok: true }
    }
    if (code in PROVIDER_WORDS) {
      // The same card as for an answer (Option 1): why, and the way on. The words are back in the box.
      useStore.setState({ resourceRefusal: { conversation_id: conversationId, code: code as ResourceRefusal } })
      return { handled: true, ok: false, keepText: true }
    }
    if (code === 'plan_unavailable') {
      patch('notices', conversationId, { kind: 'plan_failed', conversationId, question: text, input: { ...input, text }, at: new Date().toISOString() })
      return { handled: true, ok: true }
    }
    if (code === 'busy') {
      toast({ kind: 'caution', title: 'Waiting for the AI on this computer', description: 'It is finishing another answer. Send again when it is done.' })
      return { handled: true, ok: false, keepText: true }
    }
    toast({ kind: 'deny', title: 'The plan could not be made', description: messageFor(err) })
    return { handled: true, ok: false, keepText: true }
  }
}

/** Polls the part being written (F5) and the card, until it ends. */
function follow(documentId: string): () => void {
  let done = false
  const tick = async () => {
    if (done) return
    try {
      const [progress] = await Promise.all([bridge().documents.progress(documentId), useDocuments.getState().refresh(documentId)])
      if (!done) useDocuments.setState((s) => ({ progress: { ...s.progress, [documentId]: progress } }))
    } catch {
      // The run's own end says what happened.
    }
    if (!done) setTimeout(() => void tick(), 800)
  }
  void tick()
  return () => {
    done = true
  }
}

/** Why the provider did not write (part way, "Nothing was sent" would not be true). */
const PROVIDER_WORDS: Partial<Record<string, string>> = {
  resource_no_credit: 'Your account with the provider has no credit left.',
  resource_key_rejected: 'The provider refused the API key. Link it again on Add resources to my AI.',
  resource_busy: 'The provider is busy right now.',
  resource_unreachable: 'The provider can’t be reached. Check the internet connection.',
}

async function run(documentId: string, mode: 'write' | 'change', go: () => Promise<DocumentRun>, request?: string): Promise<DocumentRun | null> {
  const doc = useDocuments.getState().docs[documentId] ?? (await useDocuments.getState().refresh(documentId))
  if (!doc) return null
  const conversationId = doc.conversation_id
  patch('running', conversationId, { documentId, conversationId, mode, request, at: new Date().toISOString() })
  patch('notices', conversationId, null)
  const stop = follow(documentId)
  try {
    const result = await go()
    if (result.status === 'failed' && result.error === 'resource_limit_reached') patch('notices', conversationId, { kind: 'limit', conversationId, documentId })
    else if (result.status === 'failed' && result.error === 'change_not_made') toast({ kind: 'caution', title: 'Nothing was changed', description: 'The AI wrote the same text again, so no new version was made. Ask in other words, such as “cut section 2 to 60 words”.' })
    else if (result.status === 'failed' && result.error && PROVIDER_WORDS[result.error])
      toast({ kind: 'deny', title: mode === 'change' ? 'The change was not written' : 'The document was not finished', description: `${PROVIDER_WORDS[result.error]} ${mode === 'change' ? 'The document is as it was.' : 'What was finished is kept. Press Continue when it is sorted out.'}` })
    else if (result.status === 'failed' && mode === 'change') toast({ kind: 'deny', title: 'The change was not written', description: 'The document is as it was. Send the change again.' })
    else if (result.status === 'failed') toast({ kind: 'deny', title: 'The document was not finished', description: 'The finished sections are kept. Press Continue to carry on.' })
    return result
  } catch (err) {
    const code = errorCode(err)
    if (code === 'resource_limit_reached') patch('notices', conversationId, { kind: 'limit', conversationId, documentId })
    else if (code === 'busy') toast({ kind: 'caution', title: 'Waiting for the AI on this computer', description: 'It is finishing another answer. Try again when it is done.' })
    else if (code === 'change_not_understood' || code === 'section_not_found') toast({ kind: 'caution', title: 'Which part should change?', description: 'Name the section or slide, such as “shorten section 2” or “rewrite the Risks slide”.' })
    else toast({ kind: 'deny', title: mode === 'change' ? 'The change was not written' : 'The document was not written', description: messageFor(err) })
    return null
  } finally {
    stop()
    patch('running', conversationId, null)
    useDocuments.setState((s) => {
      const progress = { ...s.progress }
      delete progress[documentId]
      return { progress }
    })
    const [now] = await Promise.all([useDocuments.getState().refresh(documentId), loadMessages(conversationId).catch(() => undefined)])
    // Opened at what was then the newest version: the view goes on to the new one. An older version
    // picked from the list stays.
    if (now && now.version > doc.version) useDocuments.setState((s) => (s.view?.documentId === documentId && s.view.version === doc.version ? { view: { ...s.view, version: null } } : {}))
    void refreshEvents().catch(() => undefined)
  }
}

function conversationOf(documentId: string): Conversation | undefined {
  const doc = useDocuments.getState().docs[documentId]
  return doc ? useStore.getState().conversations.find((c) => c.id === doc.conversation_id) : undefined
}

/** Write, or Continue after Stop (F5, C11). A longer plan than was allowed asks again (R4). */
export async function writeDocument(documentId: string): Promise<DocumentRun | null> {
  const conv = conversationOf(documentId)
  const doc = useDocuments.getState().docs[documentId]
  let allowed = useDocuments.getState().allowed[documentId]
  if (conv?.current_provider === 'resource' && doc && doc.provider !== 'local') {
    let estimate: DocumentEstimate | null = null
    try {
      estimate = await bridge().documents.estimate(conv.id, doc.kind, Math.max(1, doc.sections - doc.written))
    } catch {
      estimate = null
    }
    const within = allowed && allowed.costHigh !== null && estimate?.cost != null && estimate.cost <= allowed.costHigh
    if (!within) {
      const answer = await allowDocument(conv.id, doc.title, doc.kind, Math.max(1, doc.sections - doc.written))
      if (answer === 'failed' || !answer.allowed) return null
      allowed = { sendOnce: answer.sendOnce, costHigh: answer.estimate?.cost ?? null }
      useDocuments.setState((s) => ({ allowed: { ...s.allowed, [documentId]: allowed as Allowed } }))
    }
  }
  const isResource = conv?.current_provider === 'resource' && doc?.provider !== 'local'
  return run(documentId, 'write', () => bridge().documents.write(documentId, isResource ? true : undefined, isResource ? allowed?.sendOnce : undefined))
}

/** A change by asking (F10): only that part is written again, as a new version. */
export async function changeDocument(conversation: Conversation, documentId: string, text: string): Promise<DocumentAsk> {
  let sendOnce: string[] | undefined
  const doc = useDocuments.getState().docs[documentId] ?? (await useDocuments.getState().refresh(documentId))
  const toResource = conversation.current_provider === 'resource' && doc?.provider !== 'local'
  if (toResource) {
    const answer = await allowDocument(conversation.id, text, doc?.kind ?? 'document', 1)
    if (answer === 'failed' || !answer.allowed) return { handled: true, ok: false, keepText: true }
    sendOnce = answer.sendOnce
  }
  const removeQuestion = showQuestion(conversation, text, null)
  const result = await run(documentId, 'change', () => bridge().documents.change(documentId, text, toResource ? true : undefined, sendOnce), text)
  removeQuestion()
  // A change that was not written keeps no message either: the words go back to the message box.
  const written = result !== null && result.status !== 'failed'
  return { handled: true, ok: written, keepText: !written }
}

export async function stopDocument(conversationId: string): Promise<void> {
  const running = useDocuments.getState().running[conversationId]
  if (running) {
    try {
      await bridge().documents.stop(running.documentId)
    } catch {
      // Already finished: the card shows how it ended.
    }
    return
  }
  // The plan or Starting up: Stop cancels the document (design: Starting up).
  if (useDocuments.getState().planning[conversationId]) await bridge().conversations.stop(conversationId).catch(() => undefined)
}

export async function updatePlan(documentId: string, plan: DocumentPlanUpdate): Promise<boolean> {
  try {
    await bridge().documents.updatePlan(documentId, plan)
    await useDocuments.getState().refresh(documentId)
    return true
  } catch (err) {
    toast({ kind: 'deny', title: 'The plan was not changed', description: messageFor(err) })
    return false
  }
}

export async function deleteDocument(documentId: string): Promise<boolean> {
  const doc = useDocuments.getState().docs[documentId]
  try {
    await bridge().documents.remove(documentId)
  } catch (err) {
    toast({ kind: 'deny', title: 'The document was not deleted', description: messageFor(err) })
    return false
  }
  useDocuments.setState((s) => {
    const docs = { ...s.docs }
    delete docs[documentId]
    const view = s.view?.documentId === documentId ? null : s.view
    const byConversation = doc ? { ...s.byConversation, [doc.conversation_id]: (s.byConversation[doc.conversation_id] ?? []).filter((id) => id !== documentId) } : s.byConversation
    return { docs, view, byConversation }
  })
  if (doc) await loadMessages(doc.conversation_id).catch(() => undefined)
  void refreshEvents().catch(() => undefined)
  return true
}

/** The kind of file in words, as the cards say it (design: "Word document"). */
export const FILE_WORDS: Record<string, string> = { docx: 'Word document', pdf: 'PDF', xlsx: 'Excel workbook', pptx: 'Presentation' }
export const SHORT_WORDS: Record<string, string> = { docx: 'Word', pdf: 'PDF', xlsx: 'Excel', pptx: 'PowerPoint' }
