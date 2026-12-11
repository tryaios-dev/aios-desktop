import { afterEach, describe, expect, it, vi } from 'vitest'
import { simBridge } from '@/bridge/sim'
import { useStore } from './store'
import { checkedWords, chooseOnCard, editWord, removeWord, searchFirst } from './webSearch'

/** Web search in a conversation (F3 to F6): each round is checked first, and only the checked
 * words are sent (R2, T3). */
const initial = useStore.getState()

const suggestion = (words: string[], extra: Partial<{ done: boolean; as_typed: boolean; flagged: string[]; searches_so_far: number }> = {}) => ({
  search_id: 's1',
  service: 'staan',
  language: 'en-gb',
  words,
  as_typed: false,
  flagged: [],
  searches_so_far: 0,
  done: false,
  ...extra,
})

const card = () => useStore.getState().webSearch
const until = async (stage: string) => vi.waitFor(() => expect(card()?.stage).toBe(stage))

afterEach(() => {
  vi.restoreAllMocks()
  useStore.setState(initial, true)
})

describe('web search: check the words (F4, T3, T4)', () => {
  it('sends exactly the checked words: an edited one as edited, a removed one not at all', async () => {
    vi.spyOn(simBridge.conversations, 'searchSuggest')
      .mockResolvedValueOnce(suggestion(['UK bank holidays 2027', 'bank holidays 2027 England and Wales dates']))
      .mockResolvedValueOnce(suggestion([], { done: true, searches_so_far: 1 }))
    const run = vi.spyOn(simBridge.conversations, 'searchRun').mockResolvedValue({ search_id: 's1', results: [{ words: 'UK bank holidays 2027 London', status: 'ok', pages: 10 }], searches_so_far: 1, failed: null })
    const done = searchFirst('c1', 'Which bank holidays fall in 2027?', false, [])
    await until('check')
    editWord(0, 'UK bank holidays 2027 London')
    removeWord(1, true)
    expect(checkedWords(card()!)).toEqual(['UK bank holidays 2027 London'])
    chooseOnCard('search')
    expect(await done).toEqual({ searchId: 's1' })
    expect(run).toHaveBeenCalledWith('c1', 's1', ['UK bank holidays 2027 London'])
    expect(card()).toBeNull()
  })

  it('Cancel sends nothing and ends the turn; Answer now sends no further search', async () => {
    const suggest = vi.spyOn(simBridge.conversations, 'searchSuggest').mockResolvedValue(suggestion(['a b']))
    const run = vi.spyOn(simBridge.conversations, 'searchRun')
    const cancelled = searchFirst('c1', 'q', false, [])
    await until('check')
    chooseOnCard('cancel')
    expect(await cancelled).toBe('cancelled')
    const answered = searchFirst('c1', 'q', false, [])
    await until('check')
    chooseOnCard('answer')
    expect(await answered).toEqual({ searchId: null }) // nothing was found, so nothing goes with it
    expect(run).not.toHaveBeenCalled()
    expect(suggest).toHaveBeenCalledTimes(2)
  })
})

describe('web search: Stop while the model suggests', () => {
  it('ends the search at once, and what the model suggests later is dropped (seen on the VM)', async () => {
    let reply: (value: ReturnType<typeof suggestion>) => void = () => undefined
    vi.spyOn(simBridge.conversations, 'searchSuggest').mockReturnValue(new Promise((resolve) => (reply = resolve)))
    const run = vi.spyOn(simBridge.conversations, 'searchRun')
    const stopped = searchFirst('c1', 'q', false, [])
    await until('suggesting')
    chooseOnCard('cancel')
    expect(card()).toBeNull()
    reply(suggestion(['a b']))
    expect(await stopped).toBe('cancelled')
    expect(card()).toBeNull()
    expect(run).not.toHaveBeenCalled()
  })
})

describe('web search: when a search fails (F10, T8)', () => {
  it('says why, and Try again resends the same words with no second check', async () => {
    vi.spyOn(simBridge.conversations, 'searchSuggest')
      .mockResolvedValueOnce(suggestion(['UK bank holidays 2027']))
      .mockResolvedValueOnce(suggestion([], { done: true }))
    const run = vi
      .spyOn(simBridge.conversations, 'searchRun')
      .mockResolvedValueOnce({ search_id: 's1', results: [{ words: 'UK bank holidays 2027', status: 'search_unreachable', pages: 0 }], searches_so_far: 1, failed: 'search_unreachable' })
      .mockResolvedValueOnce({ search_id: 's1', results: [{ words: 'UK bank holidays 2027', status: 'ok', pages: 10 }], searches_so_far: 2, failed: null })
    const done = searchFirst('c1', 'q', false, [])
    await until('check')
    chooseOnCard('search')
    await until('failed')
    expect(card()?.failed).toBe('search_unreachable')
    chooseOnCard('retry')
    expect(await done).toEqual({ searchId: 's1' })
    expect(run.mock.calls.map((c) => c[2])).toEqual([['UK bank holidays 2027'], ['UK bank holidays 2027']])
  })
})
