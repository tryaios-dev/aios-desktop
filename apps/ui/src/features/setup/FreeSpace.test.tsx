import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { SetupWizard } from './SetupWizard'

/** Not enough free space for the AI model: once the person frees some, AIOS measures again
 * instead of keeping the reading it took when setup opened. */
const entry = vi.hoisted(() => ({ entry_id: 'small-model', tier: 'small', name: 'Small', size_bytes: 3 * 1024 ** 3, mirror_url: 'https://huggingface.co/x/small.gguf', file_name: 'small.gguf', artifact_digest: 'a'.repeat(64), licence: 'Apache-2.0', quantisation_method: 'Q4_K_M' }))
vi.mock('./tiers', async (actual) => ({
  ...(await actual<typeof import('./tiers')>()),
  usableTier: (tier: string | null) => tier,
  tierEntry: () => entry,
}))
vi.mock('@/data/catalogue', async (actual) => ({
  ...(await actual<typeof import('@/data/catalogue')>()),
  catalogueEntry: (id: string | null | undefined) => (id === entry.entry_id ? entry : undefined),
}))
const initialStore = useStore.getState()
const freeGb = (gb: number) => useStore.setState((s) => ({ hardware: { ...s.hardware, free_disk_gb: gb } }))

beforeEach(() => {
  vi.spyOn(api.models, 'packageFiles').mockResolvedValue([])
  vi.spyOn(api.system, 'benchmark').mockResolvedValue(undefined as never)
  useStore.setState((s) => ({
    hardware: { ...s.hardware, ram_gb: 32, cores: 8, recommended_tier: 'small', recommended_entry_id: entry.entry_id },
    ui: { ...s.ui, setup: { step: 2, stepId: 'setting-up', keyShownUnconfirmed: false } },
  }))
  freeGb(1)
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useStore.setState(initialStore, true)
})

describe('setup: free space measured again', () => {
  it('Try again measures the free space again, and downloads once there is room', async () => {
    const download = vi.spyOn(api.models, 'download').mockImplementation(() => undefined)
    const recheck = vi.spyOn(api.system, 'recheck').mockImplementation(async () => freeGb(500))
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><SetupWizard /></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText(/^Free about \d+ GB, then try again/)).toBeTruthy()
    expect(download).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(download).toHaveBeenCalledWith(entry.entry_id))
    expect(recheck).toHaveBeenCalled()
  })
})
