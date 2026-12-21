import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

/** Settings on one platform: which one is read once, when the modules load. */
async function show(id: string) {
  vi.resetModules()
  vi.doMock('@/lib/platform', async (original) => {
    const actual = await original<typeof import('@/lib/platform')>()
    return { ...actual, platform: actual.PLATFORM_TEXT[id]! }
  })
  const { useStore } = await import('@/lib/store')
  const { PrivacySection } = await import('./PrivacySection')
  const { GeneralSection } = await import('./GeneralSection')
  const { AboutSection } = await import('./AboutSection')
  const updates = { id: 'update-feed', host: 'updates.example.eu', purpose: '', kind: 'fixed' as const, enabled: true }
  useStore.setState({ live: { allowlist: [updates], licences: [], databaseLocked: false } })
  render(
    <MemoryRouter>
      <PrivacySection />
      <GeneralSection />
      <AboutSection />
    </MemoryRouter>,
  )
  return document.body.textContent ?? ''
}

afterEach(() => {
  cleanup()
  vi.doUnmock('@/lib/platform')
})

describe('p6 what Settings says about update checks', () => {
  it.each(['linux', 'linux-flatpak'])('%s: where AIOS does not update itself, no screen says it checks for its own updates', async (id) => {
    const text = await show(id)
    expect(text).not.toMatch(/update feed|check(ing)? for updates|AIOS itself/i)
    expect(text).toContain('AIOS goes online only to check for new AI models and cloud prices')
  })

  it('there it still lists the model catalogue check, and the host the price list comes from', async () => {
    await show('linux')
    expect(screen.getAllByText('Model catalogue').length).toBeGreaterThan(0)
    expect(screen.getByText('Checking the prices of cloud AI models')).toBeTruthy()
    expect(screen.getAllByText('updates.example.eu').length).toBeGreaterThan(0)
  })

  it('Windows still says it checks for updates', async () => {
    const text = await show('windows')
    expect(text).toContain('Update feed')
    expect(text).toContain('Checking for updates and downloading them')
    expect(text).toContain('AIOS goes online only to check for updates')
  })
})
