import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { useExtras } from '@/lib/extras'
import type { Conversation, InstalledModel, KnowledgeDoc, Message } from '@/lib/types'
import { Composer } from './Composer'
import { useKnowledgeUse } from './knowledgeUse'
import { useChatFiles } from '@/features/attachments/store'
import type { ChatFile } from '@aios/bridge-contract'

const MODEL: InstalledModel = {
  id: 'light',
  catalogue_entry_id: 'light',
  name: 'MiniCPM5 2B',
  file_path: 'light.gguf',
  artifact_digest: 'x',
  size_bytes: 1,
  context_length: 16384,
  licence: 'Apache-2.0',
  tier: 'small',
  installed_at: '2026-12-02T10:00:00Z',
  source: 'download',
}

const CONVERSATION: Conversation = {
  id: 'c1',
  project_id: 'p1',
  title: 'hi',
  classification_effective: 'restricted',
  classification_source: 'project',
  provider_mode: 'local',
  current_provider: 'local',
  model_id: 'light',
  archived: false,
  created_at: '2026-12-02T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
}

const initial = useStore.getState()

// jsdom has no ResizeObserver (the composer's box grows with its text).
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver
// Nor PointerEvent: without it a pointer down carries no button, and Radix ignores it.
globalThis.PointerEvent ??= class extends MouseEvent {
  pointerType: string
  constructor(type: string, init: PointerEventInit = {}) {
    super(type, init)
    this.pointerType = init.pointerType ?? 'mouse'
  }
} as unknown as typeof PointerEvent

beforeEach(() => {
  useStore.setState({ installedModels: [MODEL] })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initial, true)
})

function show() {
  render(
    <MemoryRouter>
      <TooltipProvider>
        <Composer conversation={CONVERSATION} />
      </TooltipProvider>
    </MemoryRouter>,
  )
  return screen.getByRole('button', { name: /AI model for this conversation/ })
}

/** Radix opens a menu on pointer down, which a disabled button still receives in Chromium. */
function press(el: HTMLElement) {
  fireEvent.pointerDown(el, { button: 0, ctrlKey: false, pointerType: 'mouse' })
}

describe('composer while an answer is being written', () => {
  it('opens the AI model menu when idle', () => {
    press(show())
    expect(screen.queryByText('AI model for this conversation')).not.toBeNull()
  })

  it('does not open the AI model menu while answering', () => {
    useStore.setState({ generation: { conversation_id: 'c1', message_id: 'm1', phase: 'streaming', provider: 'local' } })
    const button = show()
    expect(button).toHaveProperty('disabled', true)
    press(button)
    expect(screen.queryByText('AI model for this conversation')).toBeNull()
  })
})

describe('the message box when sending', () => {
  function type(words: string) {
    show()
    const box = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(box, { target: { value: words } })
    return box
  }

  it('empties as soon as the message goes, before the answer is done', async () => {
    let finish: (v: { ok: true }) => void = () => {}
    const send = vi.spyOn(api.conversations, 'send').mockReturnValue(new Promise((r) => (finish = r)))
    const box = type('hi how are you')
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    // false: not opened on Review; 'auto': Use my knowledge is on Auto unless changed (whole-library F1)
    // A quick check first: is this a request for a document (Documents as output, B7)? It is not.
    await waitFor(() => expect(send).toHaveBeenCalledWith('c1', 'hi how are you', [], false, 'auto', []))
    expect(box.value).toBe('') // the answer is still being written
    finish({ ok: true })
    await waitFor(() => expect(box.value).toBe(''))
  })

  it('sends Off and Chosen files as the person set them (whole-library F1)', async () => {
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    useKnowledgeUse.getState().setMode('c1', 'off')
    type('hello there')
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(send).toHaveBeenLastCalledWith('c1', 'hello there', [], false, 'off', []))
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1))
    useKnowledgeUse.getState().setMode('c1', 'chosen')
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'and now' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    // no document is ready in this test, so none is sent; the setting still goes with it
    await waitFor(() => expect(send).toHaveBeenLastCalledWith('c1', 'and now', [], false, 'chosen', []))
    useKnowledgeUse.setState({ mode: {}, chosen: {} })
  })

  it('gets the text back when the message could not be sent', async () => {
    vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: false, reason: 'error' })
    const box = type('hi how are you')
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(box.value).toBe('hi how are you'))
  })

  it('sends once when Enter is pressed twice quickly', async () => {
    const send = vi.spyOn(api.conversations, 'send').mockReturnValue(new Promise(() => {}))
    const box = type('hi how are you')
    fireEvent.keyDown(box, { key: 'Enter' })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1))
    await new Promise((r) => setTimeout(r, 50))
    expect(send).toHaveBeenCalledTimes(1)
  })
})

describe('documents and files by where the conversation runs (Document masking F8, R17)', () => {
  const doc = { id: 'd1', name: 'Contract.pdf', kind: 'PDF', size_bytes: 1, collection: 'Contracts', origin: 'x', added_at: '2026-12-02T10:00:00Z', status: 'ready' } as KnowledgeDoc
  const file = { id: 'f1', name: 'Notes.txt', kind: 'Text', size_bytes: 1, pages: null, status: 'ready', problem: null, has_secret: false, kept: false } as unknown as ChatFile

  const before = { extras: useExtras.getState(), use: useKnowledgeUse.getState(), files: useChatFiles.getState() }
  afterEach(() => {
    useExtras.setState(before.extras, true)
    useKnowledgeUse.setState(before.use, true)
    useChatFiles.setState(before.files, true)
  })

  it.each([
    ['resource', ['d1'], ['f1']],
    ['local', ['d1'], ['f1']],
    ['company', [], ['f1']], // the backend sends nothing of a file to the company server
  ] as const)('on %s', async (current_provider, ids, files) => {
    const send = vi.spyOn(api.conversations, 'send').mockReturnValue(new Promise(() => {}))
    vi.spyOn(api.attachments, 'list').mockResolvedValue([file] as never)
    useExtras.setState({ knowledge: [doc] })
    useKnowledgeUse.setState({ mode: { c1: 'chosen' }, chosen: { c1: ['d1'] } })
    useChatFiles.setState({ files: { c1: [file] } } as never)
    render(
      <MemoryRouter>
        <TooltipProvider>
          <Composer conversation={{ ...CONVERSATION, current_provider }} />
        </TooltipProvider>
      </MemoryRouter>,
    )
    const box = screen.getByRole('textbox')
    fireEvent.change(box, { target: { value: 'What is the notice?' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(send).toHaveBeenCalled())
    expect(send).toHaveBeenCalledWith('c1', 'What is the notice?', ids, false, 'chosen', files)
  })
})

describe('the message box after the AI model changes', () => {
  const asked = (content: string) =>
    ({ id: 'u1', conversation_id: 'c1', role: 'user', content, status: 'complete', provider: 'local', model_id: 'light' }) as unknown as Message

  function shown(conversation: Conversation) {
    return (
      <MemoryRouter>
        <TooltipProvider>
          <Composer conversation={conversation} />
        </TooltipProvider>
      </MemoryRouter>
    )
  }

  it('puts the last question back in the box, ready to send to the new model', () => {
    useStore.setState({ messages: [asked('What is the YOLO and COCO ratio?')] })
    const { rerender } = render(shown(CONVERSATION))
    const box = screen.getByRole('textbox') as HTMLTextAreaElement
    expect(box.value).toBe('') // opening a conversation fills nothing
    box.blur() // the model menu had focus
    rerender(shown({ ...CONVERSATION, current_provider: 'resource', model_id: 'gemini-3.1-pro' }))
    expect(box.value).toBe('What is the YOLO and COCO ratio?')
    // ready for one press: the box has focus, with the cursor at the end
    expect(document.activeElement).toBe(box)
    expect(box.selectionStart).toBe(box.value.length)
    expect(box.selectionEnd).toBe(box.value.length)
  })

  it('does the same for another model on the same provider (setModel)', () => {
    const send = vi.spyOn(api.conversations, 'send')
    useStore.setState({ messages: [asked('Summarise the backup policy')] })
    const { rerender } = render(shown(CONVERSATION))
    const box = screen.getByRole('textbox') as HTMLTextAreaElement
    box.blur()
    rerender(shown({ ...CONVERSATION, model_id: 'medium' }))
    expect(box.value).toBe('Summarise the backup policy')
    expect(document.activeElement).toBe(box)
    expect(send).not.toHaveBeenCalled()
  })

  it('does not replace what the person is typing', () => {
    useStore.setState({ messages: [asked('What is the YOLO and COCO ratio?')] })
    const { rerender } = render(shown(CONVERSATION))
    const box = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(box, { target: { value: 'something new' } })
    rerender(shown({ ...CONVERSATION, model_id: 'other' }))
    expect(box.value).toBe('something new')
  })

  it('never sends it by itself', () => {
    const send = vi.spyOn(api.conversations, 'send')
    useStore.setState({ messages: [asked('hello')] })
    const { rerender } = render(shown(CONVERSATION))
    rerender(shown({ ...CONVERSATION, model_id: 'other' }))
    expect(send).not.toHaveBeenCalled()
  })
})


describe('Files in a conversation in the message box', () => {
  const FILE: ChatFile = {
    id: 'f1',
    conversation_id: 'c1',
    name: 'Supply contract.pdf',
    kind: 'PDF',
    size_bytes: 1000,
    pages: 42,
    status: 'ready',
    problem: null,
    has_secret: false,
    kept: false,
    added_at: '2026-12-15T10:00:00Z',
  }
  afterEach(() => useChatFiles.setState({ files: {}, refused: {}, problem: {} }))

  it('f1: the + button offers Add files and From My secure knowledge', () => {
    vi.spyOn(api.attachments, 'list').mockResolvedValue([])
    show()
    press(screen.getByRole('button', { name: 'Add files' }))
    expect(screen.getByRole('menuitem', { name: 'Add files' })).toBeTruthy()
    expect(screen.getByRole('menuitem', { name: 'From My secure knowledge' })).toBeTruthy()
  })

  it('f5, b10: the files that are Ready go with the question', async () => {
    vi.spyOn(api.attachments, 'list').mockResolvedValue([FILE])
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    show()
    await screen.findByLabelText('Supply contract.pdf, PDF · 42 pages, Ready')
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'What is the notice period?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(send).toHaveBeenLastCalledWith('c1', 'What is the notice period?', [], false, 'auto', ['f1']))
  })

  it('c1: Send waits while a file is Reading, names it, and goes once it is read', async () => {
    const list = vi.spyOn(api.attachments, 'list').mockResolvedValue([{ ...FILE, status: 'reading' }])
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    show()
    await screen.findByLabelText('Supply contract.pdf, PDF · 42 pages, Reading')
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'What is the notice period?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(send).not.toHaveBeenCalled()
    expect(await screen.findByText('Send waits: AIOS is still reading Supply contract.pdf.')).toBeTruthy()
    list.mockResolvedValue([FILE])
    await useChatFiles.getState().load('c1')
    await waitFor(() => expect(send).toHaveBeenCalledWith('c1', 'What is the notice period?', [], false, 'auto', ['f1']))
  })

  it('f2: a pasted file is added; pasted text stays text', async () => {
    vi.spyOn(api.attachments, 'list').mockResolvedValue([])
    const add = vi.spyOn(api.attachments, 'add').mockResolvedValue({ files: [], refused: [] })
    show()
    const box = screen.getByRole('textbox')
    const file = new File(['x'], 'notes.txt', { type: 'text/plain' })
    fireEvent.paste(box, { clipboardData: { files: [file], getData: () => '' } })
    expect(add).toHaveBeenCalledWith('c1', [file])
    fireEvent.paste(box, { clipboardData: { files: [], getData: () => 'hello' } })
    expect(add).toHaveBeenCalledTimes(1)
  })
})

describe('Security levels: a chosen document on another model (F7, C8)', () => {
  const DOC: KnowledgeDoc = {
    id: 'd1',
    name: 'Board minutes.pdf',
    kind: 'PDF',
    size_bytes: 1,
    collection: 'Board papers',
    origin: 'C:/x',
    added_at: '2026-12-02T10:00:00Z',
    status: 'ready',
    level: 'secret',
  }
  const AWAY: Conversation = { ...CONVERSATION, current_provider: 'company', provider_mode: 'company' }

  afterEach(() => {
    useKnowledgeUse.setState({ mode: {}, chosen: {} })
    useExtras.setState({ knowledge: [] })
  })

  it('f7: its chip names the level and says Stays on this computer; Answer on this computer is offered, and nothing is sent', async () => {
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    useStore.setState({ conversations: [AWAY] })
    useExtras.setState({ knowledge: [DOC] })
    useKnowledgeUse.getState().setMode('c1', 'chosen')
    useKnowledgeUse.getState().setChosen('c1', ['d1'])
    render(
      <MemoryRouter>
        <TooltipProvider>
          <Composer conversation={AWAY} />
        </TooltipProvider>
      </MemoryRouter>,
    )
    const chips = screen.getByRole('list', { name: 'Documents this conversation is using' })
    expect(chips.textContent).toContain('SECRET')
    expect(chips.textContent).toContain('Stays on this computer')
    expect(screen.getByRole('button', { name: 'Answer on this computer' })).toBeTruthy()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'what was decided' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(send).toHaveBeenCalled())
    expect(send.mock.calls[0]?.[2]).toEqual([]) // no knowledge_ids leave this computer
  })

  it('on a linked model, only a document whose level and private details allow it is not said to stay', async () => {
    const levels = (['restricted', 'general_release'] as const).map((level) => ({ level, label: '', words: '', choosable: true }))
    vi.spyOn(api.knowledge, 'levels').mockResolvedValue({ levels, lowest: null })
    const linked: Conversation = { ...CONVERSATION, current_provider: 'resource' }
    const clear = { checked: true, counts: {}, stays: [], held: [], released: false, kept: false }
    const doc = (id: string, over: Partial<KnowledgeDoc>): KnowledgeDoc => ({ ...DOC, id, name: `${id}.txt`, level: 'restricted', private: clear, ...over })
    useStore.setState({ conversations: [linked] })
    useExtras.setState({ knowledge: [doc('may-go', {}), doc('secret', { level: 'secret' }), doc('held', { private: { ...clear, stays: ['password'] } }), doc('unchecked', { private: { ...clear, checked: false } })] })
    useKnowledgeUse.getState().setMode('c1', 'chosen')
    useKnowledgeUse.getState().setChosen('c1', ['may-go', 'secret', 'held', 'unchecked'])
    render(
      <MemoryRouter>
        <TooltipProvider>
          <Composer conversation={linked} />
        </TooltipProvider>
      </MemoryRouter>,
    )
    const chip = (name: string) => screen.getByTitle(`${name}.txt`).closest('li')!.textContent
    await waitFor(() => expect(chip('may-go')).not.toContain('Stays on this computer'))
    for (const name of ['secret', 'held', 'unchecked']) expect(chip(name)).toContain('Stays on this computer')
  })
})

describe('Files in a conversation: From My secure knowledge (F11)', () => {
  it('f11: the + menu opens the list of documents and it stays open', async () => {
    vi.spyOn(api.attachments, 'list').mockResolvedValue([])
    show()
    press(screen.getByRole('button', { name: 'Add files' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'From My secure knowledge' }))
    await waitFor(() => expect(screen.getByText('You have not added any documents yet. Add them in My secure knowledge and they are listed here.')).toBeTruthy())
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByText('You have not added any documents yet. Add them in My secure knowledge and they are listed here.')).not.toBeNull()
    useKnowledgeUse.setState({ picker: null })
  })
})
