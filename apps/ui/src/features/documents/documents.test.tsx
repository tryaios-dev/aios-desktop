import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WrittenDocument } from '@aios/bridge-contract'
import { TooltipProvider } from '@/components/ui/overlays'
import { describeEvent } from '@/lib/activity'
import { sentenceParts } from '@/features/activity/activityMeta'
import type { EvidenceEvent, Message } from '@/lib/types'
import { DeletedLine, DocumentCard, NoticeCard, PlanCard, VersionMenu, changedWords } from './Cards'
import { DocumentView } from './DocumentView'
import { CreateDocumentButton, SaveAsMenu, hasTable } from './Menus'
import { bridge } from '@/bridge'
import { refreshConversations, refreshProjects } from '@/bridge/live'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { askForDocument, changeDocument, planDocument, useDocuments } from './store'
import { useKnowledgeUse } from '@/features/chat/knowledgeUse'
import { titleLine } from './saving'
import { saveQuestionWords } from './DocumentDialogs'
import { splitSlide } from './print'

// jsdom has no PointerEvent: without it a pointer down carries no button, and Radix ignores it.
globalThis.PointerEvent ??= class extends MouseEvent {
  pointerType: string
  constructor(type: string, init: PointerEventInit = {}) {
    super(type, init)
    this.pointerType = init.pointerType ?? 'mouse'
  }
} as unknown as typeof PointerEvent
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useDocuments.setState({ pick: {}, view: null, editing: {}, running: {}, planning: {}, notices: {} })
})

const LEFT = { library_documents: 2, library_read_in_full: true, web_pages: 0, pictures: 1, tables_too_wide: 0, figures_as_text: 0, figures_as_text_examples: [], figures_not_found: [], details_hidden: 0 }

const DOC: WrittenDocument = {
  id: 'd1',
  conversation_id: 'c1',
  conversation_title: 'Supplier review Q4 2026',
  message_id: 'm2',
  kind: 'document',
  file_type: 'docx',
  title: 'Supplier review Q4 2026',
  status: 'done',
  version: 1,
  sections: 6,
  written: 6,
  pages: 5,
  plan: ['Summary', 'Costs', 'Delivery and payment terms', 'Risks', 'Recommendation', 'Next steps'].map((title) => ({ title, note: `${title} note` })),
  left_out: LEFT,
  versions: [{ number: 1, created_at: '2026-12-14T14:12:00Z', changed: null }],
  created_at: '2026-12-14T14:05:00Z',
  updated_at: '2026-12-14T14:12:00Z',
  audience: 'the board',
  language: 'en',
  provider: 'local',
}

const ANSWER = { id: 'm1', conversation_id: 'c1', role: 'assistant', content: 'Text', status: 'complete' } as Message

function show(node: React.ReactNode) {
  return render(
    <MemoryRouter>
      <TooltipProvider>{node}</TooltipProvider>
    </MemoryRouter>,
  )
}

const press = (el: HTMLElement) => fireEvent.pointerDown(el, { button: 0, ctrlKey: false, pointerType: 'mouse' })

describe('Documents as output', () => {
  it('F1: Save as offers Word and PDF, and Excel only for an answer with a table', () => {
    show(<SaveAsMenu message={ANSWER} />)
    press(screen.getByRole('button', { name: /Save as/ }))
    expect(screen.getByText('Save this answer as')).toBeTruthy()
    expect(screen.getByText('Word document')).toBeTruthy()
    expect(screen.getByText('PDF')).toBeTruthy()
    expect(screen.queryByText('Excel workbook')).toBeNull()
    expect(screen.getByText('Made on this computer from the answer as shown. No AI is used, and nothing is sent.')).toBeTruthy()
    expect(hasTable('| a | b |\n|---|---|\n| 1 | 2 |')).toBe(true)
  })

  it('F3: Create a document picks a kind, shown as a chip that can be taken off', () => {
    show(<CreateDocumentButton conversationId="c1" />)
    press(screen.getByRole('button', { name: /Create a document/ }))
    fireEvent.click(screen.getByText('Presentation'))
    expect(useDocuments.getState().pick.c1).toBe('presentation')
    fireEvent.click(screen.getByRole('button', { name: 'Stop creating a presentation' }))
    expect(useDocuments.getState().pick.c1).toBeNull()
  })

  it('F4: the plan lists its sections and writes nothing until Write is pressed', () => {
    show(<PlanCard doc={{ ...DOC, status: 'plan', written: 0, pages: 0 }} />)
    expect(screen.getByText('6 sections · about 5 pages · for the board')).toBeTruthy()
    expect(screen.getByText('Nothing is written until you press Write.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Change the plan' }))
    expect(screen.getByText('Changing the plan')).toBeTruthy()
    expect(screen.getByText('Up to 20 sections. Write uses the plan as it is now.')).toBeTruthy()
  })

  it('F4: the first plan names the conversation, and the list shows it at once', async () => {
    await refreshProjects()
    await refreshConversations()
    const conv = useStore.getState().conversations.find((c) => c.current_provider === 'local')!
    const list = bridge().conversations.list
    vi.spyOn(bridge().conversations, 'list').mockImplementation(async (...args) =>
      (await list(...args)).map((c) => (c.id === conv.id ? { ...c, title: 'Office Security Report' } : c)),
    )
    await planDocument(conv, 'Write a report', { kind: 'document', asked_for: 'document' })
    await vi.waitFor(() => expect(useStore.getState().conversations.find((c) => c.id === conv.id)?.title).toBe('Office Security Report'))
  })

  it('F6, F13: the card says what it is, what it was written from and what was left out', () => {
    show(<DocumentCard doc={DOC} />)
    expect(screen.getByText('Word document · 6 sections · about 5 pages')).toBeTruthy()
    expect(screen.getByText('Written from 2 library documents, read in full · 1 picture left out')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Open' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save a copy' })).toBeTruthy()
  })

  it('F11: Versions in the More menu opens the list, and it stays open', async () => {
    show(<DocumentCard doc={DOC} />)
    press(screen.getByRole('button', { name: /^More for/ }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Versions' }))
    await screen.findByText(/AIOS keeps the last 10 versions/)
    await new Promise((r) => setTimeout(r, 400))
    expect(screen.queryByRole('menuitem', { name: 'Versions' })).toBeNull()
    expect(screen.getByText(/AIOS keeps the last 10 versions/)).toBeTruthy()
  })

  it('F8: no copy is saved from the versions list while the document is being written', () => {
    const save = () => screen.getByRole('button', { name: 'Save a copy of Version 1' }) as HTMLButtonElement
    show(<VersionMenu doc={{ ...DOC, status: 'writing', written: 3 }} onOpen={() => {}} open />)
    expect(save().disabled).toBe(true)
    cleanup()
    show(<VersionMenu doc={DOC} onOpen={() => {}} open />)
    expect(save().disabled).toBe(false)
    cleanup()
    // A change being written leaves the finished version to be saved.
    useDocuments.setState({ running: { c1: { documentId: 'd1', mode: 'change', at: '' } as never } })
    show(<VersionMenu doc={DOC} onOpen={() => {}} open />)
    expect(save().disabled).toBe(false)
  })

  it('F10: beside a change, the view names the section written again and the finished version can be saved', async () => {
    const at = { conversationId: 'c1', documentId: 'd1', version: null, section: null }
    useDocuments.setState({
      docs: { d1: DOC },
      view: at,
      running: { c1: { documentId: 'd1', mode: 'change', at: '' } as never },
      progress: { d1: { document_id: 'd1', status: 'done', active: true, phase: 'streaming', text: '', section: 2, changing: { op: 'change', sections: [{ number: 2, title: 'Costs' }] } } as never },
    })
    show(<DocumentView />)
    expect(screen.getByText('Word document · 6 sections · section 2 being written again')).toBeTruthy()
    const save = () => screen.getByRole('button', { name: 'Save a copy' }) as HTMLButtonElement
    expect(save().disabled).toBe(false)
    act(() => useDocuments.setState({ docs: { d1: { ...DOC, status: 'writing', written: 2 } }, running: { c1: { documentId: 'd1', mode: 'write', at: '' } as never } }))
    expect(screen.getByText('Word document · 2 of 6 sections written · section 3 being written')).toBeTruthy()
    expect(save().disabled).toBe(true)
  })

  it('F10: a view opened at the newest version goes on to the new one, an older version picked stays', async () => {
    const before = { ...DOC, version: 2 }
    const after = { ...DOC, version: 3 }
    vi.spyOn(bridge().documents, 'change').mockResolvedValue({ status: 'done', error: null, version: 3 })
    vi.spyOn(bridge().documents, 'get').mockResolvedValue(after)
    const viewAfterChange = async (version: number | null) => {
      useDocuments.setState({ docs: { d1: before }, view: { conversationId: 'c1', documentId: 'd1', version } })
      await changeDocument({ id: 'c1', current_provider: 'local' } as never, 'd1', 'Make section 2 shorter')
      return useDocuments.getState().view?.version
    }
    expect(await viewAfterChange(2)).toBe(null)
    expect(await viewAfterChange(null)).toBe(null)
    expect(await viewAfterChange(1)).toBe(1)
  })

  it('F10: a change with the same kind still picked changes the document, another kind makes a new one', async () => {
    const conversation = { id: 'c1', current_provider: 'local' } as never
    vi.spyOn(bridge().documents, 'intent').mockResolvedValue({ action: 'change', kind: 'document', file_type: 'docx', document_id: 'd1' } as never)
    vi.spyOn(bridge().documents, 'get').mockResolvedValue(DOC)
    const change = vi.spyOn(bridge().documents, 'change').mockResolvedValue({ status: 'done', error: null, version: 2 })
    const plan = vi.spyOn(bridge().documents, 'plan').mockRejectedValue(new Error('stop here'))
    useDocuments.setState({ docs: { d1: DOC }, pick: { c1: 'document' } })
    await askForDocument(conversation, 'Make section 2 shorter')
    expect(change).toHaveBeenCalledTimes(1)
    expect(plan).not.toHaveBeenCalled()
    expect(useDocuments.getState().pick.c1).toBeNull()
    useDocuments.setState({ pick: { c1: 'presentation' } })
    await askForDocument(conversation, 'Turn the report into slides')
    expect(change).toHaveBeenCalledTimes(1)
    expect(plan).toHaveBeenCalledTimes(1)
  })

  it('F10: when the AI wrote the same text again, AIOS says so and gives the words back', async () => {
    vi.spyOn(bridge().documents, 'get').mockResolvedValue(DOC)
    vi.spyOn(bridge().documents, 'change').mockResolvedValue({ status: 'failed', error: 'change_not_made', version: null })
    const toast = vi.spyOn(useStore.getState(), 'toast')
    useDocuments.setState({ docs: { d1: DOC } })
    expect(await changeDocument({ id: 'c1', current_provider: 'local' } as never, 'd1', 'Make section 2 shorter')).toEqual({ handled: true, ok: false, keepText: true })
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ title: 'Nothing was changed' }))
  })

  it('D6: speaker notes stay off the slide, also behind a point', () => {
    expect(splitSlide('- Locks\n- Tools for home **Notes:** Say why.')).toEqual({ body: '- Locks\n- Tools for home', notes: 'Say why.' })
    expect(splitSlide('- Locks\nNotes: On doors.\n- Tools')).toEqual({ body: '- Locks\n- Tools', notes: 'On doors.' })
    expect(splitSlide('- Take notes')).toEqual({ body: '- Take notes', notes: '' })
  })

  it('C12: no credit with the provider is said as it is, not as a plan that did not come', async () => {
    vi.spyOn(bridge().documents, 'plan').mockRejectedValue(new Error('resource_no_credit'))
    const conversation = { id: 'c1', project_id: 'p1', current_provider: 'local' } as never
    expect(await planDocument(conversation, 'Write a report', {})).toEqual({ handled: true, ok: false, keepText: true })
    expect(useStore.getState().resourceRefusal).toEqual({ conversation_id: 'c1', code: 'resource_no_credit' })
    expect(useDocuments.getState().notices.c1 ?? null).toBeNull()
    useStore.setState({ resourceRefusal: null })
  })

  it('C15: a document from My secure knowledge never asks to be sent to a linked model', async () => {
    const estimate = vi.spyOn(bridge().documents, 'estimate')
    vi.spyOn(bridge().documents, 'plan').mockRejectedValue(new Error('knowledge_local_only'))
    const conversation = { id: 'c1', project_id: 'p1', current_provider: 'resource' } as never
    await planDocument(conversation, 'Write a report', { knowledge_ids: ['k1'], knowledge_mode: 'chosen' })
    expect(estimate).not.toHaveBeenCalled()
    expect(useDocuments.getState().notices.c1?.kind).toBe('local_only')
  })

  it('B9: Answer normally, when no plan came, answers with the documents and files the request had', async () => {
    vi.spyOn(bridge().documents, 'plan').mockRejectedValue(new Error('plan_unavailable'))
    const conversation = { id: 'c1', project_id: 'p1', current_provider: 'local' } as never
    await planDocument(conversation, 'Write a report', { knowledge_ids: ['k1'], knowledge_mode: 'chosen', attachment_ids: ['f1'] })
    const notice = useDocuments.getState().notices.c1
    expect(notice?.kind).toBe('plan_failed')
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    show(<NoticeCard notice={notice!} />)
    fireEvent.click(screen.getByRole('button', { name: 'Answer normally' }))
    expect(send).toHaveBeenCalledWith('c1', 'Write a report', ['k1'], false, 'chosen', ['f1'])
  })

  it('F4: the question keeps the documents it was asked with once the plan is there', async () => {
    const conversation = { id: 'c1', project_id: 'p1', current_provider: 'local' } as never
    const question = { id: 'u1', conversation_id: 'c1', role: 'user', content: 'Write a report' } as never
    vi.spyOn(bridge().documents, 'plan').mockImplementation(async () => {
      // As the message box does when the passing message appears.
      const passing = useStore.getState().messages.at(-1)!
      useKnowledgeUse.getState().recordSent(passing.id, ['Notice Period and Page'])
      return { wanted: true, document_id: 'd1', message_id: 'm2', short: false }
    })
    vi.spyOn(bridge().documents, 'get').mockResolvedValue(DOC)
    vi.spyOn(bridge().conversations, 'messages').mockResolvedValue([question])
    await planDocument(conversation, 'Write a report', { knowledge_ids: ['k1'], knowledge_mode: 'chosen' })
    expect(useKnowledgeUse.getState().askedWith.u1).toEqual(['Notice Period and Page'])
    expect(useStore.getState().messages.some((m) => m.id.startsWith('sending-doc-'))).toBe(false)
    useKnowledgeUse.setState({ askedWith: {} })
  })

  it('C11: a stopped document says what Continue writes', () => {
    show(<DocumentCard doc={{ ...DOC, status: 'stopped', written: 2, sections: 6, updated_at: '2026-12-14T14:08:00Z' }} />)
    expect(screen.getByText('Not finished')).toBeTruthy()
    expect(screen.getByText('Word document · 2 of 6 sections written')).toBeTruthy()
    expect(screen.getByText(/Continue writes sections 3 to 6\./)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeTruthy()
  })

  it('F11: a version says what changed', () => {
    expect(changedWords(DOC, { op: 'change', sections: [{ number: 2, title: 'Costs' }] })).toBe('Section 2, Costs, written again.')
    expect(changedWords(DOC, null)).toBe('The first version, from the plan.')
  })

  it('R13: a deleted document leaves one line and nothing of what it said', () => {
    show(<DeletedLine />)
    expect(screen.getByText('Document deleted, with its versions. Copies you saved are not touched.')).toBeTruthy()
  })

  it('D9: the line under the title says who it is for and the date', () => {
    expect(titleLine('the board', '2026-12-14T14:05:00Z')).toBe('For the board · 14 December 2026')
    expect(titleLine('per il consiglio', '2026-12-14T14:05:00Z', 'it')).toBe('Per il consiglio · 14 dicembre 2026')
  })

  it('R12: Activity says what was written and saved, with no title or text', () => {
    const lookups = { projects: [], conversations: [], installed: [] } as never
    const created = { seq: 1, event_type: 'document_created', actor: 'user', payload: { kind: 'presentation', file_type: 'pptx', provider: 'local', parts: 8 } } as unknown as EvidenceEvent
    const line = describeEvent(created, lookups)
    const parts = sentenceParts(line)
    expect(`${parts.who} ${parts.rest}`).toBe('You asked for a presentation. The AI wrote it on this computer (PowerPoint, 8 slides).')
    const changed = { seq: 2, event_type: 'document_changed', actor: 'user', payload: { file_type: 'docx', kind: 'document', version: 2, section: 2, op: 'change' } } as unknown as EvidenceEvent
    expect(describeEvent(changed, lookups).what).toBe('Asked for a change. The AI wrote section 2 of a document again (Word, version 2)')
    const saved = { seq: 3, event_type: 'document_exported', actor: 'user', payload: { file_type: 'docx', size_bytes: 24_000, source: 'answer' } } as unknown as EvidenceEvent
    expect(describeEvent(saved, lookups).what).toBe('Saved a copy of an answer outside AIOS (Word, 23 KB)')
  })
})

describe('The question before a copy leaves AIOS (C19, Security levels F12)', () => {
  it('names Save as and Save a copy for what they are', () => {
    const asAnswer = saveQuestionWords({ project: 'Board', sensitive: false, level: 'confidential', action: 'save_as' })
    expect(asAnswer.title).toBe('Save this answer outside AIOS?')
    expect(asAnswer.confirmLabel).toBe('Save as a file')
    const copy = saveQuestionWords({ project: 'Board', sensitive: false, level: 'confidential', action: 'copy' })
    expect(copy.title).toBe('Save a copy outside AIOS?')
    expect(copy.confirmLabel).toBe('Save a copy')
    expect(copy.description).toContain('What it holds is CONFIDENTIAL.')
    expect(copy.description).toContain('Keep it somewhere that suits the level CONFIDENTIAL.')
  })

  it('reads plainly when no level is given', () => {
    const plain = saveQuestionWords({ project: 'Board', sensitive: false, level: null, action: 'copy' })
    expect(plain.description).toContain('It holds material from your documents.')
    expect(plain.description).toContain('Keep it somewhere that suits what it holds.')
    expect(plain.description).not.toContain('the level it has')
    const sensitive = saveQuestionWords({ project: 'Board', sensitive: true, level: null, action: 'copy' })
    expect(sensitive.description).toContain('Board is a Sensitive project.')
    expect(sensitive.description).toContain('Keep it somewhere that suits its Sensitive label.')
  })
})
