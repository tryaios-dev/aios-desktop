/**
 * "Allow once" (Resources page): before anything goes to a linked cloud AI model, the person sees
 * what would be sent and where, and allows it, every time. The question lives in the store and is
 * shown by GlobalDialogs; the answer comes back here.
 *
 * Prompt masking: the question also says which private details will be hidden (a preview from
 * the backend), and Review lets the person change that. Details they choose to send this time
 * only come back with the answer (``sendOnce``). If the check cannot be made, nothing is asked
 * and nothing is sent ("failed").
 *
 * Documents (Document masking specs F9 to F11): the question names each document parts of which
 * would go, and the answer carries the request that was shown (``preparedId``), so exactly that is
 * sent. "Answer on this computer" (``here``) asks the local AI instead. A question about the
 * library itself is answered by AIOS on this computer (``own``), so nothing is asked.
 */
import type { DocumentEstimate, DocumentKind, KnowledgeMode, MaskPreview } from '@aios/bridge-contract'
import { errorCode } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { useStore } from './store'

export interface AllowOnceAnswer {
  allowed: boolean
  sendOnce: string[]
  /** The request with parts of documents, as it was shown. */
  preparedId?: string
  /** Answer on this computer instead. Nothing is sent. */
  here?: boolean
  /** AIOS answers it itself; the conversation stays on its model. Nothing is sent. */
  own?: boolean
}

/** A request refused because it was no longer as shown: the window opens again with the reason. */
export interface AskedAgain {
  why: string
  /** The web search made for it, whose pages are used again. */
  searchId?: string
}

/** Refusals after which the person is shown the parts again (Document masking, Section 06). */
export const NOT_AS_SHOWN = new Set<string | undefined>(['prepare_again', 'prepare_expired'])

/** The documents a question is asked with: Use my knowledge, as chosen in the composer. */
export interface QuestionDocuments {
  ids: string[]
  mode?: KnowledgeMode
  /** The files of the conversation that go with it. */
  files?: string[]
  /** A web search already made for it, when it is asked again. */
  searchId?: string
}

export interface AllowOnceQuestion {
  conversation_id: string
  again: boolean
  /** The new message (a send), or null (Ask again: the last question). */
  text: string | null
  documents?: QuestionDocuments
  /** What will be hidden; null when the backend has no masking preview to give. */
  preview: MaskPreview | null
  sendOnce: string[]
  view: 'ask' | 'review'
  /** Why it is asked again. */
  why?: string
  /** Documents as output (R4): a document is several requests, asked for together. */
  document?: DocumentAsk | null
}

export interface DocumentAsk {
  kind: DocumentKind
  estimate: DocumentEstimate | null
  /** The plan's sections; null before there is a plan (the range is shown). */
  sections: number | null
}

let pending: ((answer: AllowOnceAnswer) => void) | null = null

/** The preview for a send or Ask again; "failed" when the check could not be made. */
export async function maskPreview(conversationId: string, again: boolean, text: string | null, sendOnce: string[] = [], documents: QuestionDocuments = { ids: [] }): Promise<MaskPreview | null | 'failed'> {
  try {
    return await bridge().conversations.maskingPreview(conversationId, {
      scope: again ? 'regenerate' : 'send',
      ...(text !== null ? { text } : {}),
      ...(sendOnce.length ? { send_once: sendOnce } : {}),
      ...(documents.ids.length ? { knowledge_ids: documents.ids } : {}),
      ...(documents.mode ? { knowledge_mode: documents.mode } : {}),
      ...(documents.files?.length ? { attachment_ids: documents.files } : {}),
      ...(documents.searchId ? { search_id: documents.searchId } : {}),
    })
  } catch (err) {
    return errorCode(err) === 'masking_failed' ? 'failed' : null
  }
}

/** Ask the person; resolves with "Allow once" or "Stay on this computer", or "failed". */
export async function askAllowOnce(conversationId: string, again = false, text: string | null = null, review = false, documents: QuestionDocuments = { ids: [] }, why?: string, document: DocumentAsk | null = null): Promise<AllowOnceAnswer | 'failed'> {
  pending?.({ allowed: false, sendOnce: [] }) // an older question that was never answered counts as no
  pending = null
  const preview = await maskPreview(conversationId, again, text, [], documents)
  if (preview === 'failed') return 'failed'
  if (preview?.here) return { allowed: false, sendOnce: [], own: true }
  const shown = preview?.applies ? preview : null
  useStore.setState({ allowOnce: { conversation_id: conversationId, again, text, documents, preview: shown, sendOnce: [], view: review && shown ? 'review' : 'ask', why, document } })
  return new Promise((resolve) => {
    pending = resolve
  })
}

export function answerAllowOnce(allowed: boolean, here = false): void {
  const question = useStore.getState().allowOnce
  useStore.setState({ allowOnce: null })
  const resolve = pending
  pending = null
  resolve?.({ allowed, sendOnce: allowed ? (question?.sendOnce ?? []) : [], here, ...(allowed && question?.preview?.prepared_id ? { preparedId: question.preview.prepared_id } : {}) })
}

/** Change the question while it is open (Review: a choice, a view). */
export function updateAllowOnce(patch: Partial<AllowOnceQuestion>): void {
  const question = useStore.getState().allowOnce
  if (question) useStore.setState({ allowOnce: { ...question, ...patch } })
}
