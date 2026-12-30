/**
 * Web search in a conversation (designs "AIOS Web Search", F3 to F6, F10). With Search the web on,
 * a question runs in rounds this window drives:
 *
 * 1. the conversation's own model suggests searches (nothing is searched yet);
 * 2. the check card shows the exact words: the person edits or removes them, then Search, Answer
 *    now or Cancel (Enter is Search). Only those words go to the search service (R2, T3);
 * 3. after reading the results the model may ask for more: every round is checked first (F5);
 * 4. the answer is written from what was found, with its sources (F7).
 *
 * The card lives in the store and is drawn in the conversation (features/chat/search); the
 * person's choice comes back here, as for "Allow once".
 */
import { errorCode } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { useExtras } from './extras'
import { useStore } from './store'
import { resourceForModel, type Conversation, type LinkedResource } from './types'

/** Perplexity searches the web itself: AIOS search is off in its conversations, so the person
 * does not search, and pay, twice (decision 6 of the flows document). */
export function searchesItself(conversation: Pick<Conversation, 'current_provider' | 'model_id'>, linked: LinkedResource[]): boolean {
  return conversation.current_provider === 'resource' && resourceForModel(linked, conversation.model_id)?.id === 'perplexity'
}

export type SearchStage = 'suggesting' | 'check' | 'searching' | 'failed'
export type SearchChoice = 'search' | 'answer' | 'cancel' | 'retry'

export interface SearchWord {
  text: string
  removed: boolean
  /** Holds a private detail from the conversation (or one hidden from a linked model): it would go
   * to the search service as written. */
  flagged: boolean
}

export interface WebSearchCard {
  conversation_id: string
  question: string
  /** Asking the last question again: the question is already shown above, so the card does not
   * repeat it. */
  again: boolean
  service: string
  language: string | null
  stage: SearchStage
  search_id: string | null
  words: SearchWord[]
  /** The model suggested nothing: the words are the person's own. */
  as_typed: boolean
  /** Rounds that ran (searched), for "Round 1 · 2 searches". */
  rounds: number
  searches_so_far: number
  pages_read: number
  /** While searching, and after: each search with "searching", "ok" or why it did not run. */
  running: Array<{ words: string; status: string; pages: number }>
  /** Why the round did not run: search_limit_reached, search_key_rejected, search_refused,
   * search_timeout or search_unreachable. */
  failed: string | null
  started_at: string
}

let pending: ((choice: SearchChoice) => void) | null = null
// Each search gets a number; Stop while the model is suggesting ends the search with that number
// (nothing listens for a choice then, so the answer it is waiting for is dropped when it comes).
let current = 0
let stopped = -1

const s = () => useStore.getState()

function set(patch: Partial<WebSearchCard>): void {
  const card = s().webSearch
  if (card) useStore.setState({ webSearch: { ...card, ...patch } })
}

function waitFor(): Promise<SearchChoice> {
  pending?.('cancel')
  return new Promise((resolve) => {
    pending = resolve
  })
}

export type HeldChoice = 'here' | 'send' | 'cancel'
let heldPending: ((choice: HeldChoice) => void) | null = null

/**
 * The searches were about a detail the conversation hides from the linked AI model (Document
 * masking R16). Their results would show who or what it is, masked or not, so they go nowhere
 * until the person chooses: answer on this computer, or always send the detail here.
 */
export function askHeld(conversationId: string, names: string[]): Promise<HeldChoice> {
  heldPending?.('cancel')
  useStore.setState({ heldSearch: { conversation_id: conversationId, names } })
  return new Promise((resolve) => {
    heldPending = resolve
  })
}

export function answerHeld(choice: HeldChoice): void {
  useStore.setState({ heldSearch: null })
  const resolve = heldPending
  heldPending = null
  resolve?.(choice)
}

/** The person's choice on the card. */
export function chooseOnCard(choice: SearchChoice): void {
  const resolve = pending
  pending = null
  if (resolve) {
    resolve(choice)
    return
  }
  // Stop while the model is suggesting: end now; nothing is searched or sent (seen on the VM).
  if (choice === 'cancel' && s().webSearch?.stage === 'suggesting') {
    stopped = current
    useStore.setState({ webSearch: null })
  }
}

/** Change the words of one search (they are sent exactly as they read). */
export function editWord(index: number, text: string): void {
  const card = s().webSearch
  if (!card) return
  set({ words: card.words.map((w, i) => (i === index ? { ...w, text } : w)) })
}

/** Remove a search, or put it back, until Search is pressed. */
export function removeWord(index: number, removed: boolean): void {
  const card = s().webSearch
  if (!card) return
  set({ words: card.words.map((w, i) => (i === index ? { ...w, removed } : w)) })
}

/** The searches that would be sent now: the ones not removed, with something in them. */
export function checkedWords(card: WebSearchCard): string[] {
  return card.words.filter((w) => !w.removed).map((w) => w.text.trim().replace(/\s+/g, ' ')).filter(Boolean)
}

/** ``held``: details the conversation hides that the searches were about (R16). */
export type WebSearchOutcome = { searchId: string | null; held?: string[] } | 'cancelled' | { error: string }

/**
 * Search for a question before it is answered. Resolves with the search to answer from (null:
 * answer without searching), "cancelled" (nothing is sent and the turn ends), or an error code
 * that stops the send (for example Allow once refused by the backend). ``knowledgeIds``: the
 * documents chosen in the composer; a search holding a private detail from them is marked.
 */
export async function searchFirst(conversationId: string, question: string, allowed: boolean, sendOnce: string[], knowledgeIds: string[] = [], again = false): Promise<WebSearchOutcome> {
  const linked = useExtras.getState().linkedResources.find((r) => r.kind === 'search')
  const me = ++current
  useStore.setState({
    webSearch: {
      conversation_id: conversationId,
      question,
      again,
      service: linked?.id ?? 'staan',
      language: linked?.language ?? null,
      stage: 'suggesting',
      search_id: null,
      words: [],
      as_typed: false,
      rounds: 0,
      searches_so_far: 0,
      pages_read: 0,
      running: [],
      failed: null,
      started_at: new Date().toISOString(),
    },
  })
  let searchId: string | null = null
  let found = false
  let held: string[] = []
  const outcome = () => ({ searchId: found ? searchId : null, ...(held.length ? { held } : {}) })
  const finish = (outcome: WebSearchOutcome): WebSearchOutcome => {
    if (current !== me) return 'cancelled' // stopped, or a newer search took the card
    pending = null
    useStore.setState({ webSearch: null })
    return outcome
  }
  const ended = () => stopped === me || current !== me
  for (;;) {
    set({ stage: 'suggesting', failed: null })
    let suggestion
    try {
      suggestion = await bridge().conversations.searchSuggest(conversationId, { text: question, ...(searchId ? { searchId } : {}), allowed, sendOnce, ...(knowledgeIds.length ? { knowledgeIds } : {}) })
    } catch (err) {
      if (ended()) return 'cancelled'
      const code = errorCode(err) ?? 'error'
      // The model could not be asked, or search was switched off meanwhile: answer from what was found.
      if (code === 'masking_failed' || code === 'allow_once_required' || code === 'resource_limit_reached') return finish({ error: code })
      return finish(outcome())
    }
    if (ended()) return 'cancelled'
    searchId = suggestion.search_id
    set({ search_id: searchId, service: suggestion.service, language: suggestion.language, searches_so_far: suggestion.searches_so_far })
    if (suggestion.done || suggestion.words.length === 0) break
    set({
      stage: 'check',
      as_typed: suggestion.as_typed,
      words: suggestion.words.map((text) => ({ text, removed: false, flagged: suggestion.flagged.includes(text) })),
      running: [],
    })
    const choice = await waitFor()
    if (choice === 'cancel') return finish('cancelled')
    if (choice === 'answer') break
    const card = s().webSearch
    const words = card ? checkedWords(card) : []
    if (!words.length) break
    // Run the round; a round that did not run can be tried again with the same words, no second check.
    for (;;) {
      set({ stage: 'searching', failed: null, running: words.map((w) => ({ words: w, status: 'searching', pages: 0 })) })
      let failed: string | null = null
      try {
        const ran = await bridge().conversations.searchRun(conversationId, searchId, words)
        const pages = ran.results.reduce((n, r) => n + r.pages, 0)
        set({ running: ran.results, searches_so_far: ran.searches_so_far, rounds: (s().webSearch?.rounds ?? 0) + 1, pages_read: (s().webSearch?.pages_read ?? 0) + pages })
        if (ran.results.some((r) => r.status === 'ok')) found = true
        held = [...new Set([...held, ...(ran.held ?? [])])]
        failed = ran.failed
      } catch (err) {
        failed = errorCode(err) ?? 'search_unreachable'
      }
      if (!failed) break
      set({ stage: 'failed', failed })
      const next = await waitFor()
      if (next === 'cancel') return finish('cancelled')
      if (next === 'answer') return finish(outcome())
    }
  }
  return finish(outcome())
}
