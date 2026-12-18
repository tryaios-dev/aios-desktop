import { describe, expect, it } from 'vitest'
import type { CatalogueEntry, Hardware } from '@/lib/types'
import { cannotRunReason } from './tiers'

const entry = { entry_id: 'm', tier: 'medium', size_bytes: 5e9 } as CatalogueEntry
const hw = (gpu?: Hardware['gpu']): Hardware => ({
  cpu: '',
  cores: 4,
  ram_gb: 8,
  free_disk_gb: 100,
  os: '',
  recommended_tier: null,
  gpu,
  models: [{ entry_id: 'm', fit: 'no', runs_on: null, reason: 'memory', tokens_per_second: null, first_word_s: null, measured: false }],
})

describe('why a size cannot be used in setup', () => {
  it('names the graphics card memory when there is some', () => {
    expect(cannotRunReason(entry, hw({ name: 'GeForce', vram_gb: 4, driver_ok: true }))).toBe(
      'Needs more memory than this computer has (8 GB, and 4 GB on the graphics card).',
    )
  })
  it('leaves out a display adapter with no memory of its own, as in a VM', () => {
    expect(cannotRunReason(entry, hw({ name: 'Red Hat QXL controller', vram_gb: 0, driver_ok: true }))).toBe(
      'Needs more memory than this computer has (8 GB).',
    )
  })
})
