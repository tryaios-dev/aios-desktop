import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { useStore } from '@/lib/store'
import type { Conversation, LinkedResource, PriceList } from '@/lib/types'
import { formatCost, formatUsd } from '@/data/resources'
import { ResourceRefusal } from '@/features/chat/ResourceRefusal'
import { SIM_SEARCH_SERVICES } from '@/bridge/sim/searchServices'
import { ResourcesView } from './ResourcesView'

/** The backend's bundled price list, as GET /resources/prices gives it (shortened). */
const PRICES: PriceList = {
  checked: '2026-12-02',
  stale: false,
  providers: [
    {
      id: 'claude',
      provider: 'Anthropic',
      prices_url: 'https://www.anthropic.com/pricing',
      keys_url: 'https://platform.claude.com/settings/keys',
      keys_site: 'platform.claude.com',
      headline: 'claude-sonnet-5-5',
      note: null,
      models: [
        { id: 'claude-fable-5-2', name: 'Claude Fable 5.2', price_in: 8, price_out: 40 },
        { id: 'claude-opus-5-5', name: 'Claude Opus 5.5', price_in: 4, price_out: 20 },
        { id: 'claude-sonnet-5-5', name: 'Claude Sonnet 5.5', price_in: 2, price_out: 10 },
        { id: 'claude-haiku-5-5', name: 'Claude Haiku 5.5', price_in: 0.1, price_out: 0.5 },
      ],
    },
    { id: 'mistral', provider: 'Mistral AI', prices_url: 'https://mistral.ai/pricing', keys_url: 'https://console.mistral.ai/api-keys', keys_site: 'console.mistral.ai', headline: 'mistral-large-latest', note: null, models: [{ id: 'mistral-large-latest', name: 'Mistral Large 4', price_in: 0.7, price_out: 2.1 }] },
    { id: 'perplexity', provider: 'Perplexity AI', prices_url: 'https://docs.perplexity.ai/getting-started/pricing', keys_url: 'https://www.perplexity.ai/account/api/keys', keys_site: 'perplexity.ai', headline: null, note: 'Charged per token and per web search.', models: [] },
  ],
}

const initialStore = useStore.getState()
const initialExtras = useExtras.getState()

globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

beforeEach(() => {
  vi.spyOn(api.resources, 'loadPrices').mockImplementation(() => undefined)
  vi.spyOn(api.resources, 'loadSearchServices').mockImplementation(() => undefined)
  useExtras.setState({ priceList: PRICES, linkedResources: [], searchServices: SIM_SEARCH_SERVICES })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initialStore, true)
  useExtras.setState(initialExtras, true)
})

function page() {
  render(
    <MemoryRouter>
      <TooltipProvider>
        <ResourcesView />
      </TooltipProvider>
    </MemoryRouter>,
  )
}

describe('Option 1: the list of AI models', () => {
  it('lists seven AI models at the providers’ own list prices in US dollars, with nothing crossed out', () => {
    page()
    expect(screen.getByText('7 AI models')).toBeTruthy()
    expect(screen.getByText(/checked 2 December 2026/)).toBeTruthy()
    const claude = screen.getByRole('list', { name: 'Prices for Claude' })
    expect(within(claude).getByText('$2')).toBeTruthy()
    expect(within(claude).getByText('$10')).toBeTruthy()
    expect(within(claude).getByText('Claude Sonnet 5.5. 3 more models at other prices.')).toBeTruthy()
    expect(within(screen.getByRole('list', { name: 'Prices for Mistral' })).getByText('$0.70')).toBeTruthy()
    expect(screen.getByText('Anthropic is based in the United States')).toBeTruthy()
    expect(screen.getByText('Needs your Anthropic API key')).toBeTruthy()
    expect(screen.getByText('Charged per token and per web search.')).toBeTruthy() // Perplexity: no list price
    expect(screen.getAllByText(/AIOS has no list price for this one/).length).toBe(2) // Perplexity and Hunyuan Video
    expect(screen.queryByText(/Save \d+%/)).toBeNull()
    expect(screen.queryByText('Popular')).toBeNull()
    expect(screen.queryByText('Computing power by the hour')).toBeNull()
    expect(screen.queryByText(/€/)).toBeNull()
  })

  it('keeps Hunyuan Video linkable for Images & video, outside the seven AI models', () => {
    page()
    expect(screen.getByText('Video in the cloud')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Link Hunyuan Video' })).toBeTruthy()
    expect(screen.getByText('fal.ai bills you for each video.')).toBeTruthy()
  })

  it('opens the provider’s own price page', () => {
    const open = vi.spyOn(api.resources, 'openPage').mockImplementation(() => undefined)
    page()
    fireEvent.click(screen.getByRole('button', { name: /See Anthropic’s prices/ }))
    expect(open).toHaveBeenCalledWith('https://www.anthropic.com/pricing')
  })

  it('says when the prices may be out of date, and checks again', async () => {
    const check = vi.spyOn(api.resources, 'checkPrices').mockResolvedValue(undefined)
    useExtras.setState({ priceList: { ...PRICES, checked: '2026-10-28', stale: true } })
    page()
    expect(screen.getByText('These prices may be out of date')).toBeTruthy()
    expect(screen.getByText(/AIOS last checked them on 28 October 2026/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Check again/ }))
    await waitFor(() => expect(check).toHaveBeenCalled())
  })
})

describe('Option 1: linking with an API key', () => {
  it('links in two steps and says when the provider refused the key', async () => {
    const link = vi.spyOn(api.resources, 'link').mockResolvedValue({ ok: false, reason: 'resource_key_rejected' })
    page()
    fireEvent.click(screen.getByRole('button', { name: 'Link Claude' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('You pay Anthropic directly.', { exact: false })).toBeTruthy()
    expect(within(dialog).getByText('Claude Haiku 5.5')).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: /Next: your API key/ }))
    expect(within(dialog).getByText('A Claude subscription is not an API key')).toBeTruthy()
    expect(within(dialog).getByRole('button', { name: /Open platform.claude.com/ })).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Link with the key I copied' }))
    await waitFor(() => expect(link).toHaveBeenCalledWith('claude', 25))
    expect(await within(dialog).findByText('Anthropic refused this API key')).toBeTruthy()
    expect(within(dialog).getByText(/Copy the current key from platform.claude.com and press Link again. Nothing was stored./)).toBeTruthy()
  })

  it('shows the linked model in US dollars, with Change limit', async () => {
    const linked: LinkedResource = { id: 'claude', name: 'Claude', linked_at: '2026-12-02T10:00:00Z', monthly_limit: 25, spent: 0.83, uses: 37, tokens_in: 184300, tokens_out: 46200 }
    useExtras.setState({ linkedResources: [linked] })
    const setLimit = vi.spyOn(api.resources, 'setLimit').mockResolvedValue(undefined)
    page()
    expect(screen.getByText('Anthropic · your API key')).toBeTruthy()
    expect(screen.getByText('$0.83')).toBeTruthy()
    expect(screen.getByText('$25.00')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Change limit' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('radio', { name: '$50' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(setLimit).toHaveBeenCalledWith('claude', 50))
  })
})

describe('Web search: linking a search service (F2, R7, B4)', () => {
  it('links Staan with a search language and a limit in euros, the free part first', async () => {
    const link = vi.spyOn(api.resources, 'link').mockResolvedValue({ ok: true })
    page()
    fireEvent.click(screen.getByRole('button', { name: 'Link Staan' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Run by European Search Perspective, based in France.')).toBeTruthy()
    expect(within(dialog).getByText('The first 1,000 searches each month')).toBeTruthy()
    expect(within(dialog).getByText(/Only those words go to Staan/)).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: /Next: your Staan key/ }))
    expect(within(dialog).getByRole('radio', { name: '€4' }).getAttribute('aria-checked')).toBe('true')
    expect(within(dialog).queryByRole('radio', { name: 'No limit' })).toBeNull()
    expect(within(dialog).getByText(/At €4 you pay nothing/)).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('radio', { name: '€10' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Link with the key I copied' }))
    await waitFor(() => expect(link).toHaveBeenCalledWith('staan', 10, 'en-gb'))
  })

  it('says linking Brave unlinks Staan once the new key is checked', async () => {
    const staan: LinkedResource = { id: 'staan', name: 'Staan', kind: 'search', currency: 'EUR', linked_at: '2026-12-08T10:00:00Z', monthly_limit: 4, spent: 0, uses: 1, searches: 1, language: 'en-gb' }
    useExtras.setState({ linkedResources: [staan] })
    page()
    fireEvent.click(screen.getByRole('button', { name: 'Link Brave Search' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Staan is linked now')).toBeTruthy()
    expect(within(dialog).getByText(/Brave Search takes over and Staan is unlinked/)).toBeTruthy()
  })

  it('shows Staan’s month in euros with what is left to pay, and changes its language', async () => {
    const staan: LinkedResource = { id: 'staan', name: 'Staan', kind: 'search', currency: 'EUR', linked_at: '2026-12-08T10:00:00Z', monthly_limit: 10, spent: 4.96, uses: 1240, searches: 1240, to_pay: 0.96, language: 'en-gb', language_name: 'English (United Kingdom)' }
    useExtras.setState({ linkedResources: [staan] })
    const setLanguage = vi.spyOn(api.resources, 'setLanguage').mockResolvedValue(undefined)
    page()
    expect(screen.getByText('European Search Perspective · your Staan key')).toBeTruthy()
    expect(screen.getByText('€4.96')).toBeTruthy()
    expect(screen.getByText('€10.00')).toBeTruthy()
    expect(screen.getByText('1,240 searches · you pay about €0.96')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Change language' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/Used from your next search/)).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(setLanguage).toHaveBeenCalledWith('staan', 'en-gb'))
  })
})

describe('Option 1: when a linked model does not answer', () => {
  const conversation: Conversation = {
    id: 'c1',
    project_id: 'p1',
    title: 'Handbook rollout plan',
    classification_effective: 'internal',
    classification_source: 'project',
    provider_mode: 'local',
    current_provider: 'resource',
    model_id: 'claude-sonnet-5-5',
    archived: false,
    created_at: '2026-12-02T10:00:00Z',
    updated_at: '2026-12-02T10:00:00Z',
  }

  function banner(code: string) {
    useStore.setState({ resourceRefusal: { conversation_id: 'c1', code } })
    render(
      <MemoryRouter>
        <ResourceRefusal conversation={conversation} resourceId="claude" resourceName="Claude" />
      </MemoryRouter>,
    )
  }

  it('says the monthly limit is reached, and moves back to this computer', () => {
    useExtras.setState({ linkedResources: [{ id: 'claude', name: 'Claude', linked_at: '', monthly_limit: 10, spent: 10, uses: 3 }] })
    const move = vi.spyOn(api.conversations, 'setProvider').mockImplementation(() => undefined)
    banner('resource_limit_reached')
    expect(screen.getByText('Claude has reached the $10.00 monthly limit you set')).toBeTruthy()
    expect(screen.getByText(/Nothing was sent/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Change the limit' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Move back to this computer' }))
    expect(move).toHaveBeenCalledWith('c1', 'local', false)
  })

  it.each([
    ['resource_key_rejected', 'Anthropic refused the API key'],
    ['resource_no_credit', 'Your Anthropic account has no credit left.'],
    ['resource_busy', 'Anthropic is busy right now. Try again in a moment.'],
  ])('names why (%s)', (code, title) => {
    banner(code)
    expect(screen.getByText(title)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Move back to this computer' })).toBeTruthy()
  })
})

describe('Option 1: amounts', () => {
  it('writes prices and estimated costs as the design does', () => {
    expect(formatUsd(2)).toBe('$2')
    expect(formatUsd(0.7)).toBe('$0.70')
    expect(formatUsd(0.1)).toBe('$0.10')
    expect(formatCost(0.004)).toBe('less than $0.01')
    expect(formatCost(0.83)).toBe('$0.83')
  })
})
