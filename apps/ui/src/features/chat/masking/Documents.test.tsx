import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { KnowledgeCollectionInfo, KnowledgeDetails, MaskPreview, MaskRecord } from '@aios/bridge-contract'
import { GlobalDialogs } from '@/app/GlobalDialogs'
import { bridge } from '@/bridge'
import { KnowledgeFooter } from '@/features/chat/KnowledgeAnswer'
import { LinkedSwitch, PrivateDetailsDialog, PrivateLine } from '@/features/knowledge/PrivateDetails'
import { answerAllowOnce, askAllowOnce } from '@/lib/allowOnce'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { chooseOnCard } from '@/lib/webSearch'
import type { Conversation, KnowledgeDoc, Message } from '@/lib/types'
import { MaskRecordDialog } from './MaskRecordDialog'

const initial = useStore.getState()
beforeEach(() => useStore.setState({ conversations: [CONVERSATION] }))
afterEach(() => {
  answerAllowOnce(false)
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initial, true)
})

const CONVERSATION: Conversation = {
  id: 'c1',
  project_id: 'p1',
  title: 'Notice periods',
  classification_effective: 'internal',
  classification_source: 'project',
  provider_mode: 'local',
  current_provider: 'resource',
  model_id: 'claude-sonnet-5-5',
  archived: false,
  created_at: '2026-12-02T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
}
const PART = { label: 'Document 1, page 4', doc_id: 'd1', name: 'Supply contract.pdf', segments: [{ text: '[PERSON_1]', key: 'PERSON_1', category: 'PERSON', action: 'hidden' as const }, { text: ' may end it with 90 days.' }] }
const PREVIEW: MaskPreview = {
  applies: true,
  messages: [{ role: 'user', segments: [{ text: 'When can they end it?' }] }],
  details: [],
  hidden: 1,
  sent: 0,
  counts: { PERSON: 1 },
  password: false,
  documents: [
    { doc_id: 'd1', name: 'Supply contract.pdf', hidden: 14 },
    { doc_id: 'd2', name: 'Price list 2026.xlsx', hidden: 6 },
  ],
  parts: [PART],
  prepared_id: 'prepared-1',
  part_tokens: 1200,
  left_out: 0,
  blocked: [],
}
const NOTHING: MaskPreview = { ...PREVIEW, documents: [], parts: [], prepared_id: null, hidden: 0, counts: {} }

const show = () =>
  render(
    <MemoryRouter>
      <GlobalDialogs />
    </MemoryRouter>,
  )
const preview = (value: MaskPreview) => vi.spyOn(bridge().conversations, 'maskingPreview').mockResolvedValue(value)

describe('documents in Allow once', () => {
  it('names each document with the details hidden in it, and sends what was shown (F9, B12)', async () => {
    const asked = preview(PREVIEW)
    show()
    const answer = askAllowOnce('c1', false, 'When can they end it?', false, { ids: ['d1', 'd2'], mode: 'chosen' })
    expect(await screen.findByText(/^Send parts of 2 documents to/)).toBeTruthy()
    expect(asked).toHaveBeenCalledWith('c1', { scope: 'send', text: 'When can they end it?', knowledge_ids: ['d1', 'd2'], knowledge_mode: 'chosen' })
    expect(screen.getByText('Supply contract.pdf')).toBeTruthy()
    expect(screen.getByText('14 details hidden')).toBeTruthy()
    expect(screen.getByText('6 details hidden')).toBeTruthy()
    expect(screen.getByText(/AIOS hides the private details it recognises. The rest of the text is sent./)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    expect(await answer).toMatchObject({ allowed: true, preparedId: 'prepared-1', here: false })
  })

  it('Review shows each part under its label, and says the name is not sent (F10)', async () => {
    preview(PREVIEW)
    show()
    void askAllowOnce('c1', false, 'When can they end it?', true)
    expect(await screen.findByText('Document 1, page 4')).toBeTruthy()
    expect(screen.getByText('Supply contract.pdf. The name is not sent.')).toBeTruthy()
    expect(screen.getByText('may end it with 90 days.', { exact: false })).toBeTruthy()
  })

  it.each([
    ['Stay on this computer', false],
    ['Answer on this computer', true],
  ])('%s sends nothing (F11)', async (button, here) => {
    preview(PREVIEW)
    show()
    const answer = askAllowOnce('c1', false, 'When can they end it?')
    fireEvent.click(await screen.findByRole('button', { name: button }))
    const given = await answer
    expect(given).toMatchObject({ allowed: false, here })
    expect(given).not.toHaveProperty('preparedId')
  })

  it('Answer on this computer brings the conversation back and asks the local AI', async () => {
    preview(PREVIEW)
    vi.spyOn(api.conversations, 'moveBack').mockResolvedValue(true)
    const send = vi.spyOn(bridge().conversations, 'send').mockRejectedValue(new Error('stop here'))
    show()
    const sent = api.conversations.send('c1', 'When can they end it?', ['d1'], false, 'chosen')
    fireEvent.click(await screen.findByRole('button', { name: 'Answer on this computer' }))
    await sent
    expect(api.conversations.moveBack).toHaveBeenCalledWith('c1')
    expect(send.mock.calls[0]?.slice(0, 4)).toEqual(['c1', 'When can they end it?', ['d1'], false])
    expect(send.mock.calls[0]?.[8]).toBeUndefined()
  })

  it('says why a chosen document stays here, and can release it (F14, C8)', async () => {
    const asked = preview({ ...NOTHING, blocked: [{ doc_id: 'd3', name: 'IT handover.docx', reason: 'password' }, { doc_id: 'd4', name: 'Staff.docx', reason: 'restricted' }] })
    const release = vi.spyOn(bridge().knowledge, 'setLinkedDocument').mockResolvedValue({} as never)
    show()
    void askAllowOnce('c1', false, 'Is it ready?', false, { ids: ['d3', 'd4'] })
    expect(await screen.findByText('Stays on this computer. A password or key was found in it.')).toBeTruthy()
    expect(screen.getByText(/This project is Restricted/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Answer on this computer' })).toBeTruthy()
    asked.mockResolvedValue(PREVIEW)
    fireEvent.click(screen.getByRole('button', { name: 'Release this document' }))
    await waitFor(() => expect(release).toHaveBeenCalledWith('d3', { released: true }))
    expect(await screen.findByText('14 details hidden')).toBeTruthy()
  })

  it('shows a name typed in lower case in its sentence, and hides that copy alone (B11)', async () => {
    const copy = { id: 'a'.repeat(32), value: 'rossi', name: 'Marco Rossi', key: null, before: 'Can you ask ', after: ' about the deposit?' }
    const asked = preview({ ...NOTHING, unsure: [copy, { ...copy, id: 'b'.repeat(32), before: 'Then ', after: ' left.' }] })
    const hide = vi.spyOn(bridge().conversations, 'maskingCopy').mockResolvedValue(undefined as never)
    show()
    const answer = askAllowOnce('c1', false, 'Can you ask rossi about the deposit? Then rossi left.')
    expect(await screen.findByText('Written in lower case: a name or a word?')).toBeTruthy()
    const rows = within(screen.getByRole('list', { name: 'Words that may be a name' })).getAllByRole('listitem')
    expect(rows[0].textContent).toContain('Can you ask rossi about the deposit?')
    expect(within(rows[0]).getByText('Sent as it is')).toBeTruthy()
    asked.mockResolvedValue({ ...NOTHING, prepared_id: 'prepared-2', unsure: [{ ...copy, key: 'PERSON_1' }, { ...copy, id: 'b'.repeat(32), before: 'Then ', after: ' left.' }] })
    fireEvent.click(within(rows[0]).getByRole('switch'))
    await waitFor(() => expect(hide).toHaveBeenCalledWith('c1', 'a'.repeat(32), true))
    expect(await screen.findByText('Hidden as [PERSON_1], like Marco Rossi')).toBeTruthy()
    expect(within(screen.getAllByRole('listitem')[1]).getByText('Sent as it is')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    expect(await answer).toMatchObject({ allowed: true, preparedId: 'prepared-2' })
  })

  it('a message with no documents is asked about as before', async () => {
    preview(NOTHING)
    show()
    void askAllowOnce('c1', false, 'Hello')
    expect(await screen.findByText(/^Send 1 message from “Notice periods”/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Answer on this computer' })).toBeNull()
  })

  const ask = { send: () => api.conversations.send('c1', 'When can they end it?', ['d1'], false, 'chosen'), regenerate: () => api.conversations.regenerate('c1', ['d1'], 'chosen') }

  it.each([
    ['send', 'prepare_again', /^Something changed since you checked/],
    ['send', 'prepare_expired', /^Ten minutes passed since you checked/],
    ['regenerate', 'prepare_again', /^Something changed since you checked/],
    ['regenerate', 'prepare_expired', /^Ten minutes passed since you checked/],
  ] as const)('%s refused with %s: the window opens again by itself and says why (Section 06)', async (call, code, why) => {
    const asked = preview(PREVIEW)
    const sent = vi.spyOn(bridge().conversations, call).mockRejectedValueOnce(new Error(code)).mockRejectedValue(new Error('stop here'))
    show()
    const done = ask[call]()
    fireEvent.click(await screen.findByRole('button', { name: 'Allow once' }))
    expect(await screen.findByText(why)).toBeTruthy()
    expect(sent).toHaveBeenCalledTimes(1)
    expect(asked).toHaveBeenCalledTimes(2) // the parts were picked again
    asked.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    await done
    expect(sent).toHaveBeenCalledTimes(2) // and only a second yes sends them
    expect(asked).not.toHaveBeenCalled()
  })

  it('asked again after a web search, it goes with the same pages and does not search twice (Section 06)', async () => {
    useStore.setState({ conversations: [{ ...CONVERSATION, web_search: true }] })
    preview(PREVIEW)
    const round = { search_id: 's1', service: 'staan', language: null, words: ['notice period'], as_typed: false, flagged: [], searches_so_far: 0, done: false }
    const suggest = vi.spyOn(bridge().conversations, 'searchSuggest').mockResolvedValueOnce(round).mockResolvedValue({ ...round, words: [], done: true })
    const run = vi.spyOn(bridge().conversations, 'searchRun').mockResolvedValue({ search_id: 's1', results: [{ words: 'notice period', status: 'ok', pages: 1 }], searches_so_far: 1, failed: null })
    const sent = vi.spyOn(bridge().conversations, 'send').mockRejectedValueOnce(new Error('prepare_again')).mockRejectedValue(new Error('stop here'))
    show()
    const done = ask.send()
    fireEvent.click(await screen.findByRole('button', { name: 'Allow once' }))
    await waitFor(() => expect(useStore.getState().webSearch?.stage).toBe('check'))
    chooseOnCard('search')
    await screen.findByText(/^Something changed since you checked/)
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    await done
    expect(suggest).toHaveBeenCalledTimes(2) // the round, then "nothing more to search for"
    expect(run).toHaveBeenCalledTimes(1)
    expect(sent.mock.calls.map((c) => c[6])).toEqual(['s1', 's1'])
  })

  it.each(['send', 'regenerate'] as const)('%s: a question about the library is answered here, and nothing is asked (F8)', async (call) => {
    useStore.setState({ conversations: [{ ...CONVERSATION, web_search: true }] })
    preview({ ...NOTHING, applies: false, here: true })
    const suggest = vi.spyOn(bridge().conversations, 'searchSuggest')
    const sent = vi.spyOn(bridge().conversations, call).mockRejectedValue(new Error('stop here'))
    show()
    await ask[call]()
    expect(screen.queryByRole('button', { name: 'Allow once' })).toBeNull()
    expect(suggest).not.toHaveBeenCalled()
    expect(sent.mock.calls[0]?.[call === 'send' ? 3 : 1]).toBe(false) // nothing was allowed: nothing may leave
  })

  describe('a search for a detail the conversation hides (R16)', () => {
    const round = { search_id: 's1', service: 'staan', language: null, words: ['Sara Bianchi Northwind'], as_typed: false, flagged: ['Sara Bianchi Northwind'], searches_so_far: 0, done: false }
    const searched = async () => {
      useStore.setState({ conversations: [{ ...CONVERSATION, web_search: true }] })
      preview(NOTHING)
      vi.spyOn(bridge().conversations, 'searchSuggest').mockResolvedValueOnce(round).mockResolvedValue({ ...round, words: [], flagged: [], done: true })
      vi.spyOn(bridge().conversations, 'searchRun').mockResolvedValue({ search_id: 's1', results: [{ words: 'Sara Bianchi Northwind', status: 'ok', pages: 3 }], searches_so_far: 1, failed: null, held: ['Sara Bianchi'] })
      const sent = vi.spyOn(bridge().conversations, 'send').mockRejectedValue(new Error('stop here'))
      show()
      const done = api.conversations.send('c1', 'Where does Sara Bianchi work now?')
      fireEvent.click(await screen.findByRole('button', { name: 'Allow once' }))
      await waitFor(() => expect(useStore.getState().webSearch?.stage).toBe('check'))
      chooseOnCard('search')
      expect(await screen.findByText('The results are about Sara Bianchi')).toBeTruthy()
      expect(sent).not.toHaveBeenCalled() // nothing goes until the person chooses
      return { done, sent }
    }

    it('always sending the name asks Allow once again, then sends the same results', async () => {
      const choose = vi.spyOn(bridge().conversations, 'maskingChoice').mockResolvedValue(undefined as never)
      const { done, sent } = await searched()
      fireEvent.click(screen.getByRole('button', { name: 'Always send Sara Bianchi in this conversation' }))
      fireEvent.click(await screen.findByRole('button', { name: 'Allow once' }))
      await done
      expect(choose).toHaveBeenCalledWith('c1', 'Sara Bianchi', 'send')
      expect(sent).toHaveBeenCalledTimes(1)
      expect(sent.mock.calls[0]?.[6]).toBe('s1')
    })

    it('answering on this computer brings the conversation back and sends the results there', async () => {
      vi.spyOn(api.conversations, 'moveBack').mockImplementation(async () => {
        useStore.setState({ conversations: [{ ...CONVERSATION, web_search: true, current_provider: 'local' }] })
        return true
      })
      const { done, sent } = await searched()
      fireEvent.click(screen.getByRole('button', { name: 'Answer on this computer' }))
      await done
      expect(api.conversations.moveBack).toHaveBeenCalledWith('c1')
      expect(sent.mock.calls[0]?.[6]).toBe('s1')
    })

    it('Ask again refused by AIOS: no "Always send" without a name, and Answer on this computer asks again here', async () => {
      preview(NOTHING)
      vi.spyOn(api.conversations, 'moveBack').mockImplementation(async () => {
        useStore.setState({ conversations: [{ ...CONVERSATION, current_provider: 'local' }] })
        return true
      })
      const again = vi.spyOn(bridge().conversations, 'regenerate').mockRejectedValueOnce(new Error('search_names_hidden')).mockRejectedValue(new Error('stop here'))
      show()
      const done = api.conversations.regenerate('c1')
      fireEvent.click(await screen.findByRole('button', { name: 'Allow once' }))
      expect(await screen.findByText('The results are about something this conversation hides')).toBeTruthy()
      expect(screen.queryByRole('button', { name: /^Always send/ })).toBeNull()
      fireEvent.click(screen.getByRole('button', { name: 'Answer on this computer' }))
      await done
      expect(api.conversations.moveBack).toHaveBeenCalledWith('c1')
      expect(again).toHaveBeenCalledTimes(2) // once refused, once on this computer, with no second Allow once
      expect(screen.queryByRole('button', { name: 'Allow once' })).toBeNull()
    })

    it("Don't send sends nothing", async () => {
      const { done, sent } = await searched()
      fireEvent.click(screen.getByRole('button', { name: "Don't send" }))
      expect(await done).toMatchObject({ ok: false, reason: 'search_cancelled' })
      expect(sent).not.toHaveBeenCalled()
    })
  })

  it('the record shows the parts as they were sent (F12)', () => {
    const record: MaskRecord = { message_id: 'm1', sent_at: '2026-12-02T10:00:00Z', model_id: 'x', model_name: 'X', text: [{ text: 'When can they end it?' }], parts: [PART], placeholders: [], hidden: 1, sent_as_is: 0 }
    render(<MaskRecordDialog open onOpenChange={() => undefined} record={record} target="Claude" />)
    expect(screen.getByText('Parts of documents that went with it')).toBeTruthy()
    expect(screen.getByText('Document 1, page 4')).toBeTruthy()
  })
})

describe('documents: under the answer', () => {
  const answer = (knowledge: Message['knowledge']): Message => ({
    id: 'm2', conversation_id: 'c1', role: 'assistant', content: '90 days.', classification_effective: 'internal', classification_source: 'project', status: 'complete', provider: 'resource', model_id: null, prompt_tokens: 0, completion_tokens: 0, created_at: '2026-12-02T10:00:00Z', knowledge, sources: [],
  })
  const footer = (knowledge: Message['knowledge']) => render(<MemoryRouter><KnowledgeFooter message={answer(knowledge)} isLast generating={false} onAskAgainWith={() => undefined} /></MemoryRouter>)

  it('says how many documents were left out (F13), and does not claim the answer stays here', () => {
    footer({ kind: 'answer', used: true, linked: true, left_out: 2 })
    expect(screen.getByText('2 documents stayed on this computer and were not used.')).toBeTruthy()
    expect(screen.queryByText(/it stays on this computer/)).toBeNull()
  })

  it('says when AIOS answered it here, and offers no way to send the file names (F8, R6)', () => {
    footer({ kind: 'find', used: true, here: true })
    expect(screen.getByText('Answered on this computer. Nothing was sent.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Send this answer too' })).toBeNull()
  })

  it('says when nothing from the documents was sent', () => {
    footer({ kind: 'answer', used: false, local_only: true, left_out: 1 })
    expect(screen.getByText('1 document stayed on this computer and was not used. Nothing from them was sent.')).toBeTruthy()
  })
})

describe('documents: My secure knowledge', () => {
  const INFO: KnowledgeCollectionInfo = { name: 'Contracts', documents: 38, ready: 38, auto_use: true, linked_use: false, linked_locked: false, stay_here: 0, checking: 38 }
  const DOC: KnowledgeDoc = {
    id: 'd1', name: 'IT handover.docx', kind: 'Word', size_bytes: 10, collection: 'Contracts', origin: 'x', added_at: '2026-12-02T10:00:00Z', status: 'ready',
    private: { checked: true, counts: { PERSON: 12, IBAN: 3, PASSWORD: 1 }, stays: ['password'], held: ['password'], released: false, kept: false },
  }

  it('asks once, in plain words, before linked AI models may use a collection (F1, F2)', async () => {
    const changed = vi.fn()
    const set = vi.spyOn(bridge().knowledge, 'setLinkedUse').mockResolvedValue([{ ...INFO, linked_use: true }])
    render(<LinkedSwitch info={INFO} onChange={changed} />)
    expect(screen.getByText('This computer only')).toBeTruthy()
    fireEvent.click(screen.getByRole('switch', { name: 'Linked AI models may use Contracts' }))
    const window = await screen.findByRole('alertdialog')
    expect(within(window).getByText('AIOS hides the private details it recognises. The rest of the text is sent.')).toBeTruthy()
    expect(within(window).getByText(/checks 38 documents on this computer first/)).toBeTruthy()
    expect(set).not.toHaveBeenCalled()
    fireEvent.click(within(window).getByRole('button', { name: 'Let them use it' }))
    await waitFor(() => expect(changed).toHaveBeenCalled())
    expect(set).toHaveBeenCalledWith('Contracts', true)
  })

  it('switches off without asking, and shows when the organisation locked it (C13)', async () => {
    const set = vi.spyOn(bridge().knowledge, 'setLinkedUse').mockResolvedValue([INFO])
    const { rerender } = render(<LinkedSwitch info={{ ...INFO, linked_use: true }} onChange={() => undefined} />)
    fireEvent.click(screen.getByRole('switch'))
    await waitFor(() => expect(set).toHaveBeenCalledWith('Contracts', false))
    rerender(<LinkedSwitch info={{ ...INFO, linked_use: true, linked_locked: true }} onChange={() => undefined} />)
    expect(screen.getByText('Your organisation keeps documents on this computer.')).toBeTruthy()
    expect(screen.getByRole<HTMLButtonElement>('switch').disabled).toBe(true)
  })

  it('lists the details by kind, says why a document stays, and releases it (F3, F6, F7)', async () => {
    const release = vi.spyOn(bridge().knowledge, 'setLinkedDocument').mockResolvedValue({} as never)
    render(<PrivateLine doc={DOC} />)
    expect(screen.getByText('Private details: 1 password, 12 names, 3 bank accounts.')).toBeTruthy()
    expect(screen.getByText('Stays on this computer')).toBeTruthy()
    expect(screen.getByText('A password or key was found. Release this document to use it with a linked AI model.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Release this document' }))
    await waitFor(() => expect(release).toHaveBeenCalledWith('d1', { released: true }))
  })

  it('shows each find in its sentence and corrects it (F4, F5)', async () => {
    const found: KnowledgeDetails = {
      doc_id: 'd1', total: 2, finds: [
        { value: 'Marco Rossi', kind: 'PERSON', times: 2, hidden: true, by: 'aios', locked: false, place: 'page 1', before: 'Ask ', after: ' for the key.' },
        { value: 'Autumn2026!', kind: 'PASSWORD', times: 1, hidden: true, by: 'aios', locked: true, place: 'page 1', before: 'password: ', after: '' },
      ],
    }
    vi.spyOn(bridge().knowledge, 'privateDetails').mockResolvedValue(found)
    const correct = vi.spyOn(bridge().knowledge, 'correctDetail').mockResolvedValue(found)
    render(<PrivateDetailsDialog doc={DOC} open onOpenChange={() => undefined} />)
    expect(await screen.findByText('Marco Rossi')).toBeTruthy()
    expect(screen.getByText('Always hidden')).toBeTruthy()
    fireEvent.click(screen.getByRole('switch', { name: 'Hide Marco Rossi' }))
    await waitFor(() => expect(correct).toHaveBeenCalledWith('d1', 'Marco Rossi', false))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Heron' } })
    fireEvent.click(screen.getByRole('button', { name: 'Hide it' }))
    await waitFor(() => expect(correct).toHaveBeenCalledWith('d1', 'Heron', true))
  })
})
