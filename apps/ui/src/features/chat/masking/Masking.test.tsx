import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MaskPreview, MaskingSettings, NamesModel } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { MaskingSection } from '@/features/settings/MaskingSection'
import { MaskReview } from './MaskReview'
import { MaskSummary } from './MaskSummary'
import { MaskShield } from './MaskShield'
import { MaskLine } from './TypingMask'

// Radix menus need these in jsdom.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver
globalThis.PointerEvent ??= class extends MouseEvent {
  pointerType: string
  constructor(type: string, init: PointerEventInit = {}) {
    super(type, init)
    this.pointerType = init.pointerType ?? 'mouse'
  }
} as unknown as typeof PointerEvent

const initial = useStore.getState()
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initial, true)
})

const EMAIL = 'daniel.price@harbourline.example'
const PREVIEW: MaskPreview = {
  applies: true,
  messages: [
    {
      role: 'user',
      segments: [
        { text: 'Draft a welcome note for ' },
        { text: '[PERSON_1]', key: 'PERSON_1', category: 'PERSON', action: 'hidden', original: 'Sara Bianchi' },
        { text: '. Her manager is ' },
        { text: '[PERSON_2]', key: 'PERSON_2', category: 'PERSON', action: 'hidden', original: 'Tom Reed' },
        { text: '. Sign it from me, ' },
        { text: '[EMAIL_1]', key: 'EMAIL_1', category: 'EMAIL', action: 'hidden', original: EMAIL },
        { text: ', mobile ' },
        { text: '[PHONE_1]', key: 'PHONE_1', category: 'PHONE', action: 'hidden', original: '+44 7700 900123' },
        { text: '.' },
      ],
    },
  ],
  details: [
    { value: 'Sara Bianchi', category: 'PERSON', key: 'PERSON_1', action: 'hidden', locked: false, always_send: false, hidden_by_you: false },
    { value: 'Tom Reed', category: 'PERSON', key: 'PERSON_2', action: 'hidden', locked: false, always_send: false, hidden_by_you: false },
    { value: EMAIL, category: 'EMAIL', key: 'EMAIL_1', action: 'hidden', locked: false, always_send: false, hidden_by_you: false },
    { value: '+44 7700 900123', category: 'PHONE', key: 'PHONE_1', action: 'hidden', locked: false, always_send: false, hidden_by_you: false },
  ],
  hidden: 4,
  sent: 0,
  counts: { EMAIL: 1, PERSON: 2, PHONE: 1 },
  password: false,
}

describe('masking: what will be hidden, before sending', () => {
  it('says how many details will be hidden, by kind, with Review', () => {
    const review = vi.fn()
    render(<MaskSummary preview={PREVIEW} target="Claude" onReview={review} />)
    expect(screen.getByText('4 details will be hidden')).toBeTruthy()
    for (const chip of ['2 names', '1 email', '1 phone']) expect(screen.getByText(chip)).toBeTruthy()
    expect(screen.getByText(/Claude gets placeholders such as/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Review/ }))
    expect(review).toHaveBeenCalled()
  })

  it('says when nothing was found, honestly', () => {
    render(<MaskSummary preview={{ ...PREVIEW, details: [], hidden: 0, counts: {} }} target="Claude" onReview={() => undefined} />)
    expect(screen.getByText('No private details found')).toBeTruthy()
    expect(screen.getByText(/AIOS hides the private details it recognises/)).toBeTruthy()
  })

  it('warns calmly about a password, which is always hidden', () => {
    const password = { value: 'Winter2026!', category: 'PASSWORD', key: 'PASSWORD_1', action: 'hidden' as const, locked: true, always_send: false, hidden_by_you: false }
    render(<MaskSummary preview={{ ...PREVIEW, password: true, details: [password], hidden: 1, counts: { PASSWORD: 1 } }} target="Claude" onReview={() => undefined} />)
    expect(screen.getByText('A password was found')).toBeTruthy()
    expect(screen.getByText('1 password')).toBeTruthy()
  })

  it('counts the details across a whole conversation when moving it', () => {
    render(<MaskSummary preview={{ ...PREVIEW, hidden: 9 }} target="Claude" move onReview={() => undefined} />)
    expect(screen.getByText('9 details in this conversation will be hidden')).toBeTruthy()
  })

  it('shows the line under the message box', () => {
    const review = vi.fn()
    const { rerender } = render(<MaskLine preview={PREVIEW} failed={false} target="Claude" onReview={review} />)
    expect(screen.getByText('4 details will be hidden from Claude')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(review).toHaveBeenCalled()
    rerender(<MaskLine preview={null} failed target="Claude" onReview={review} />)
    expect(screen.getByText('Not checked')).toBeTruthy()
  })
})

describe('masking: Review', () => {
  function review(preview = PREVIEW) {
    const onPick = vi.fn()
    const onAllow = vi.fn()
    render(<MaskReview open preview={preview} target="Claude" model="Claude Sonnet 5.5" onPick={onPick} onHide={() => undefined} onBack={() => undefined} onStay={() => undefined} onAllow={onAllow} />)
    return { onPick, onAllow }
  }

  it('shows the exact text the model gets, and every detail with its real value', () => {
    review()
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Check what will be sent')).toBeTruthy()
    expect(within(dialog).getAllByText('[PERSON_1]').length).toBe(2) // in the text and in its row
    expect(within(dialog).getByText('4 hidden')).toBeTruthy()
    expect(within(dialog).getByText('Sara Bianchi')).toBeTruthy()
    expect(within(dialog).getAllByText('Hidden').length).toBe(4)
  })

  it('offers three choices for a detail', async () => {
    const { onPick } = review()
    fireEvent.pointerDown(screen.getByRole('button', { name: 'What happens to Sara Bianchi' }), { button: 0, pointerType: 'mouse' })
    const menu = await screen.findByRole('menu')
    for (const choice of ['Keep hidden', 'Send this time', 'Always send in this conversation']) expect(within(menu).getByText(choice)).toBeTruthy()
    fireEvent.click(within(menu).getByText('Send this time'))
    expect(onPick).toHaveBeenCalledWith(PREVIEW.details[0], 'once')
  })

  it('shows a detail chosen to send in amber, and a password as always hidden', () => {
    const sara = { ...PREVIEW.details[0], action: 'sent' as const, key: null }
    const password = { value: 'Winter2026!', category: 'PASSWORD', key: 'PASSWORD_1', action: 'hidden' as const, locked: true, always_send: false, hidden_by_you: false }
    review({ ...PREVIEW, details: [sara, password], hidden: 1, sent: 1 })
    expect(screen.getByText('1 hidden · 1 sent as it is')).toBeTruthy()
    expect(screen.getByText('Sent as it is, this time only')).toBeTruthy()
    expect(screen.getByText('Sent this time')).toBeTruthy()
    expect(screen.getByText('Always hidden')).toBeTruthy()
  })
})

describe('masking: after sending', () => {
  it('shows a shield under the message and the record of what was received', async () => {
    useStore.setState({ messages: [] })
    const record = vi.spyOn(api.masking, 'record').mockResolvedValue({
      message_id: 'm1',
      sent_at: new Date().toISOString(),
      model_id: 'claude-sonnet-5-5',
      model_name: 'Claude Sonnet 5.5',
      text: [{ text: 'Write to ' }, { text: '[EMAIL_1]', key: 'EMAIL_1', category: 'EMAIL', action: 'hidden' }],
      placeholders: [{ key: 'EMAIL_1', value: EMAIL }],
      hidden: 1,
      sent_as_is: 0,
    })
    const message = { id: 'm1', conversation_id: 'c1', role: 'user' as const, content: `Write to ${EMAIL}`, classification_effective: 'internal' as const, classification_source: 'project' as const, status: 'complete' as const, provider: 'resource' as const, model_id: 'claude-sonnet-5-5', prompt_tokens: 0, completion_tokens: 0, created_at: new Date().toISOString(), hidden: 1, sent_as_is: 0 }
    render(<MaskShield message={message} />)
    fireEvent.click(screen.getByRole('button', { name: /1 detail hidden from/ }))
    await waitFor(() => expect(record).toHaveBeenCalledWith('c1', 'm1'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('What each placeholder stands for')).toBeTruthy()
    expect(within(dialog).getByText(EMAIL)).toBeTruthy()
    expect(within(dialog).getByText(/never written to Activity/)).toBeTruthy()
  })
})

describe('masking: Settings', () => {
  const SETTINGS: MaskingSettings = {
    categories: [
      { id: 'PASSWORD', on: true, locked: true, group: 'always_hidden' },
      { id: 'SECRET', on: true, locked: true, group: 'always_hidden' },
      { id: 'PERSON', on: true, locked: false, group: 'default' },
      { id: 'EMAIL', on: true, locked: false, group: 'default' },
      { id: 'PHONE', on: true, locked: false, group: 'default' },
      { id: 'IBAN', on: true, locked: true, group: 'default', by_organisation: true },
      { id: 'COMPANY', on: false, locked: false, group: 'off' },
    ],
    health_check: 'off',
    enabled: true,
    organisation_hide: [],
  }

  it('lists the four groups and switches one on', async () => {
    vi.spyOn(api.masking, 'settings').mockResolvedValue(SETTINGS)
    vi.spyOn(api.masking, 'terms').mockResolvedValue([])
    const update = vi.spyOn(api.masking, 'update').mockResolvedValue({ ...SETTINGS, categories: SETTINGS.categories.map((c) => (c.id === 'COMPANY' ? { ...c, on: true } : c)) })
    useStore.setState({ ui: { ...useStore.getState().ui, workspaceId: 'w1' } })
    render(
      <MemoryRouter>
        <MaskingSection />
      </MemoryRouter>,
    )
    expect(await screen.findByText('Hide private details before they are sent')).toBeTruthy()
    for (const group of ['Always hidden', 'Hidden unless you choose to send', 'Not hidden unless you switch it on', 'Your own lists']) expect(screen.getByText(group)).toBeTruthy()
    expect(screen.getByText('Set by your organisation')).toBeTruthy()
    fireEvent.click(screen.getByRole('switch', { name: 'Company names' }))
    await waitFor(() => expect(update).toHaveBeenCalledWith({ COMPANY: true }))
  })

  it('offers the better name finder, downloads it only on request and shows how far it is', async () => {
    const model: NamesModel = { state: 'not_installed', received_bytes: 0, total_bytes: 135_185_195, model: 'privaite' }
    vi.spyOn(api.masking, 'settings').mockResolvedValue(SETTINGS)
    vi.spyOn(api.masking, 'terms').mockResolvedValue([])
    const look = vi.spyOn(api.masking, 'namesModel').mockResolvedValue(model)
    const download = vi.spyOn(api.masking, 'downloadNamesModel').mockImplementation(async () => {
      const next: NamesModel = { ...model, state: 'downloading', received_bytes: 50 * 1024 * 1024 }
      look.mockResolvedValue(next)
      return next
    })
    render(
      <MemoryRouter>
        <MaskingSection />
      </MemoryRouter>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Download' }))
    expect(await screen.findByText('Downloading 50.0 MB of 128.9 MB')).toBeTruthy()
    expect(download).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Download' })).toBeNull()
  })
})
