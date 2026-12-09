import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { useStore } from '@/lib/store'
import { SIM_SEARCH_SERVICES } from '@/bridge/sim/searchServices'
import { SetupWizard } from './SetupWizard'

/** First-run setup, step 5 of 6: Web search (F2, R1). It can be skipped, and it sits between
 * Protect your work and Ready. */
const initialStore = useStore.getState()
const initialExtras = useExtras.getState()

function openAt(setup: { step: number; stepId?: string }) {
  useStore.setState((s) => ({ ui: { ...s.ui, setup: { ...setup, keyShownUnconfirmed: false } } }))
  render(<MemoryRouter><SetupWizard /></MemoryRouter>)
}

beforeEach(() => {
  vi.spyOn(api.models, 'packageFiles').mockResolvedValue([])
  vi.spyOn(api.resources, 'loadSearchServices').mockImplementation(() => undefined)
  vi.spyOn(api.system, 'benchmark').mockResolvedValue(undefined as never)
  useExtras.setState({ searchServices: SIM_SEARCH_SERVICES })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initialStore, true)
  useExtras.setState(initialExtras, true)
})

describe('setup step 5: Web search', () => {
  it('shows both services, says search stays off, and can be skipped', () => {
    openAt({ step: 4, stepId: 'search' })
    expect(screen.getByRole('heading', { name: 'Let your AI look things up' })).toBeTruthy()
    expect(within(screen.getByRole('region', { name: 'Staan' })).getByText('1,000 searches')).toBeTruthy()
    expect(within(screen.getByRole('region', { name: 'Brave Search' })).getByText('Many, beyond those three', { exact: false })).toBeTruthy()
    expect(screen.getByText('Search stays off until you switch it on in a conversation.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Skip for now' }))
    expect(useStore.getState().ui.setup.stepId).toBe('ready')
  })

  it('a step saved by number before this step existed still opens where it was', () => {
    openAt({ step: 4 }) // "Ready" was step 4 of the five
    expect(useStore.getState().ui.setup.stepId).toBe('ready')
    expect(screen.queryByRole('heading', { name: 'Let your AI look things up' })).toBeNull()
  })
})
