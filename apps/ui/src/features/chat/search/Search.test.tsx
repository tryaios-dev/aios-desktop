import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { useStore } from '@/lib/store'
import { describeEvent } from '@/lib/activity'
import type { Conversation, EvidenceEvent } from '@/lib/types'
import type { WebSearchCard } from '@/lib/webSearch'
import { SearchCard } from './SearchCard'
import { SearchSwitch } from './SearchSwitch'
import { WebUsed } from './WebUsed'

const initialStore = useStore.getState()
const initialExtras = useExtras.getState()

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initialStore, true)
  useExtras.setState(initialExtras, true)
})

const CARD: WebSearchCard = {
  conversation_id: 'c1',
  question: 'How much notice does Sara Bianchi have to give Northwind Design?',
  again: false,
  service: 'staan',
  language: 'en-gb',
  stage: 'check',
  search_id: 's1',
  words: [
    { text: 'notice period when leaving a job UK', removed: false, flagged: false },
    { text: 'Northwind Design notice period policy', removed: false, flagged: true },
  ],
  as_typed: false,
  rounds: 0,
  searches_so_far: 0,
  pages_read: 0,
  running: [],
  failed: null,
  started_at: '2026-12-07T10:58:00Z',
}

function show(card: Partial<WebSearchCard> = {}, restricted = false) {
  useStore.setState({ webSearch: { ...CARD, ...card } })
  useExtras.setState({ linkedResources: [{ id: 'staan', kind: 'search', currency: 'EUR', linked_at: '', monthly_limit: 4, spent: 4, uses: 1000, language: 'en-gb', language_name: 'English (United Kingdom)' }] })
  render(
    <MemoryRouter>
      <TooltipProvider>
        <SearchCard conversationId="c1" restricted={restricted} linkedModel="Claude Sonnet 5.5" />
      </TooltipProvider>
    </MemoryRouter>,
  )
}

describe('the check card (F4, B7, R9)', () => {
  it('shows each search to edit or remove, says where the words go, and marks a hidden detail', () => {
    show({}, true)
    const card = screen.getByRole('region', { name: 'Web search' })
    expect(within(card).getByText('This will leave your computer')).toBeTruthy()
    expect(within(card).getByDisplayValue('notice period when leaving a job UK')).toBeTruthy()
    expect(within(card).getByText(/Only these words go to Staan, searched in English \(United Kingdom\)/)).toBeTruthy()
    expect(within(card).getByText(/A private detail from your conversation is in this search/)).toBeTruthy()
    expect(within(card).getByText(/Nothing from this project goes with the search/)).toBeTruthy()
    fireEvent.click(within(card).getByRole('button', { name: 'Remove search 2' }))
    expect(within(card).getByText('Removed')).toBeTruthy()
    fireEvent.click(within(card).getByRole('button', { name: 'Put back' }))
    expect(within(card).getByDisplayValue('Northwind Design notice period policy')).toBeTruthy()
  })

  it('at the limit, says so in the words used for an AI model and offers to answer without', () => {
    show({ stage: 'failed', failed: 'search_limit_reached', running: [{ words: 'UK bank holidays 2027', status: 'search_limit_reached', pages: 0 }] })
    expect(screen.getByText('Staan has reached the €4.00 monthly limit you set')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Change the limit' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Answer without searching' })).toBeTruthy()
  })
})

describe('an answer that used the web (F7)', () => {
  it('lists its sources and the words searched', () => {
    render(<WebUsed web={{ service: 'staan', searches: 2, words: ['UK bank holidays 2027', 'Scotland bank holidays 2027'], sources: [{ title: 'UK bank holidays', url: 'https://www.gov.uk/bank-holidays' }] }} />)
    expect(screen.getByText('Sources · 1')).toBeTruthy()
    expect(screen.getByText('gov.uk')).toBeTruthy()
    expect(screen.getByText('Sent to Staan, after you checked them')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull() // AIOS opens no page from the results (R4)
  })
})

describe('the switch under the message box (F1)', () => {
  const conversation = { id: 'c1', project_id: 'p1', title: 'T', classification_effective: 'internal', classification_source: 'project', provider_mode: 'local', current_provider: 'local', model_id: null, archived: false, created_at: '', updated_at: '', web_search: false } as Conversation

  it('asks to link a search service first, and stays off', () => {
    const set = vi.spyOn(api.conversations, 'setWebSearch')
    render(<MemoryRouter><SearchSwitch conversation={conversation} /></MemoryRouter>)
    fireEvent.click(screen.getByRole('switch', { name: 'Search the web' }))
    expect(screen.getByText('Link a search service first')).toBeTruthy()
    expect(set).not.toHaveBeenCalled()
  })

  it('cannot be pressed while web search is turned off in Settings', () => {
    useStore.setState((s) => ({ settings: { ...s.settings, allow_web_search: false } }))
    render(<MemoryRouter><SearchSwitch conversation={conversation} /></MemoryRouter>)
    expect((screen.getByRole('switch', { name: 'Search the web' }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('Activity (R8)', () => {
  it('shows a search as something that left this computer, without the words', () => {
    const event = { seq: 9, event_type: 'web_search', actor: 'user', conversation_id: 'c1', payload: { provider: 'staan', status: 'ok', results: 10 } } as unknown as EvidenceEvent
    const line = describeEvent(event, { projects: [], conversations: [{ id: 'c1', title: 'Bank holidays for 2027' }], installed: [] } as never)
    expect(line).toMatchObject({ who: 'You', what: 'Searched the web with Staan, after you checked the words', where: 'Staan', left: true })
    expect(line.about).toBe('Bank holidays for 2027 · The words are not kept here')
  })
})
