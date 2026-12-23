import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SecurityLevels } from '@aios/bridge-contract'
import { CLASS_META, LEVELS, levelRank } from '@/components/ui/chips'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { describeEvent } from '@/lib/activity'
import type { EvidenceEvent } from '@/lib/types'
import { DocLevelDialog, LEVEL_LINES, optionsFor } from './Levels'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const WITHOUT_DOOR = 'Not in this version of AIOS: it needs the masking for linked AI models.'
const LIST: SecurityLevels = {
  levels: LEVELS.map((level) => ({
    level,
    label: level.toUpperCase().replace('_', ' '),
    words: '',
    choosable: level !== 'restricted' && level !== 'general_release',
    why_not: level === 'restricted' || level === 'general_release' ? WITHOUT_DOOR : null,
  })),
  lowest: null,
}

function openDialog(collectionLevel: 'secret' | 'confidential', own: 'top_secret' | null = null) {
  vi.spyOn(api.knowledge, 'levels').mockResolvedValue(LIST)
  const set = vi.spyOn(api.knowledge, 'setDocLevel').mockResolvedValue(true)
  render(
    <TooltipProvider>
      <DocLevelDialog open onOpenChange={() => undefined} docId="d1" name="Contract.pdf" collectionLevel={collectionLevel} own={own} />
    </TooltipProvider>,
  )
  return set
}

const option = (dialog: HTMLElement, label: string) => within(dialog).getAllByRole('button').find((b) => b.textContent?.includes(label))!

describe('Security levels', () => {
  it('B2, C20: five levels from strictest; a level the window does not know counts as SECRET', () => {
    expect(LEVELS).toEqual(['top_secret', 'secret', 'confidential', 'restricted', 'general_release'])
    expect(levelRank('top_secret')).toBeGreaterThan(levelRank('secret'))
    expect(levelRank('secret')).toBeGreaterThan(levelRank('confidential'))
    expect(levelRank('nonsense')).toBe(levelRank('secret'))
    expect(levelRank(null)).toBe(levelRank('secret'))
  })

  it('D7, T16: the project label Restricted reads Sensitive', () => {
    expect(CLASS_META.restricted.label).toBe('Sensitive')
  })

  it('R15: Activity says what changed with levels and a count, never a name', () => {
    const event = { seq: 9, event_type: 'knowledge_level_changed', actor: 'user', payload: { scope: 'collection', from: 'secret', to: 'top_secret', documents: 4, by: 'user' } } as unknown as EvidenceEvent
    const line = describeEvent(event, { projects: [], conversations: [], installed: [] } as never)
    expect(line.what).toBe('Raised the security level of a collection of 4 documents from SECRET to TOP SECRET')
    const lowered = { ...event, payload: { scope: 'document', from: 'top_secret', to: 'secret', documents: 1, by: 'user' } } as unknown as EvidenceEvent
    expect(describeEvent(lowered, { projects: [], conversations: [], installed: [] } as never).what).toBe('Lowered the security level of a document from TOP SECRET to SECRET')
  })

  it('F10: the line for an answer that stays on this computer names its level', () => {
    expect(LEVEL_LINES.stays('secret')).toBe('This answer is SECRET, so it stays on this computer.')
  })

  it('C19, T15: RESTRICTED and GENERAL RELEASE cannot be chosen without the masking door, and say why', async () => {
    openDialog('secret')
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(option(dialog, 'RESTRICTED')).toBeTruthy())
    expect((option(dialog, 'RESTRICTED') as HTMLButtonElement).disabled).toBe(true)
    expect((option(dialog, 'GENERAL RELEASE') as HTMLButtonElement).disabled).toBe(true)
    // A collection's own list (no floor): the reason is the missing door.
    const out = optionsFor(LIST).filter((o) => !o.choosable)
    expect(out.map((o) => [o.level, o.why])).toEqual([
      ['restricted', WITHOUT_DOOR],
      ['general_release', WITHOUT_DOOR],
    ])
  })

  it('R13: a document is never set below its collection', async () => {
    openDialog('secret')
    const dialog = await screen.findByRole('dialog')
    expect((option(dialog, 'CONFIDENTIAL') as HTMLButtonElement).disabled).toBe(true)
    expect(within(dialog).getAllByText(/Never below its collection/).length).toBeGreaterThan(0)
  })

  it('F5, D5: raising a document takes effect at once, without asking', async () => {
    const set = openDialog('secret')
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(option(dialog, 'TOP SECRET'))
    await waitFor(() => expect(set).toHaveBeenCalledWith('d1', 'top_secret'))
  })

  it('R12: putting a raised document back asks first, and only then lowers it', async () => {
    const set = openDialog('secret', 'top_secret')
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(option(dialog, 'Same as the collection'))
    expect(set).not.toHaveBeenCalled()
    const ask = await screen.findByText('Lower Contract.pdf to SECRET?')
    const confirm = within(ask.closest('[role="alertdialog"], [role="dialog"]') as HTMLElement).getByRole('button', { name: 'Lower the level' })
    fireEvent.click(confirm)
    await waitFor(() => expect(set).toHaveBeenCalledWith('d1', null, true))
  })
})
