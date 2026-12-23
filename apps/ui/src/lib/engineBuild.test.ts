import { describe, expect, it } from 'vitest'
import type { Hardware } from './types'
import { gpuBuildName, graphicsMemoryClause, graphicsMemoryWords, onGpuBuild } from './words'

describe('engine build wording (ADR 0023)', () => {
  it('counts every GPU build as on the graphics card', () => {
    expect(onGpuBuild('vulkan')).toBe(true)
    expect(onGpuBuild('metal')).toBe(true)
    expect(onGpuBuild('cpu')).toBe(false)
    expect(onGpuBuild(null)).toBe(false)
  })

  it('names the GPU build the engine reports', () => {
    expect(gpuBuildName('metal')).toBe('Metal')
    expect(gpuBuildName('vulkan')).toBe('Vulkan')
  })
})

describe('graphics memory wording (ADR 0023)', () => {
  const base: Hardware = { cpu: '', cores: 8, ram_gb: 32, free_disk_gb: 100, os: '', recommended_tier: null }
  const card = { ...base, gpu: { name: 'Radeon', vram_gb: 8, driver_ok: true } }
  const apple = { ...base, gpu: { name: 'Apple M2 Pro graphics', vram_gb: 0, driver_ok: true }, unified_memory: true }

  it('names a card by its own memory and a shared one as shared, never "0 GB"', () => {
    expect(graphicsMemoryWords(card)).toBe('8 GB')
    expect(graphicsMemoryWords(apple)).toBe('Shared with the processor')
    expect(graphicsMemoryWords(base)).toBe('None')
  })

  it('adds the card to "needs more memory" only when it has memory of its own', () => {
    expect(graphicsMemoryClause(card)).toBe(', and 8 GB on the graphics card')
    expect(graphicsMemoryClause(apple)).toBe('')
    expect(graphicsMemoryClause(base)).toBe('')
  })
})
