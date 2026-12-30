import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { KnowledgeCollectionInfo, SecurityLevels } from '@aios/bridge-contract'
import { CLASS_META, LEVELS, levelRank } from '@/components/ui/chips'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { describeEvent } from '@/lib/activity'
import type { EvidenceEvent, KnowledgeDoc } from '@/lib/types'
import { eventContext } from '@/features/activity/verification/eventMeta'
import { autoAgainLine, collectionLevelOf, DocLevelDialog, LEVEL_LINES, optionsFor } from './Levels'
import { Library } from './Library'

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

  it('F14: Verification details name the levels, not their stored values', () => {
    const event = { seq: 9, event_type: 'knowledge_level_changed', actor: 'user', payload: { scope: 'collection', from: 'secret', to: 'top_secret', documents: 4, by: 'user' } } as unknown as EvidenceEvent
    const none = { conversationTitle: () => undefined, projectName: () => undefined, modelName: () => undefined }
    expect(eventContext(event, none)).toBe('collection · SECRET → TOP SECRET · 4 documents · by user')
    const odd = { ...event, payload: { scope: 'document', from: 'nonsense', documents: 1, by: 'user' } } as unknown as EvidenceEvent
    expect(eventContext(odd, none)).toBe('document · SECRET → SECRET · 1 document · by user')
  })

  it('F4, C1: leaving TOP SECRET says when Auto can use the collection again', () => {
    expect(autoAgainLine('top_secret', 'secret', true)).toBe('Auto can use this collection again.')
    expect(autoAgainLine('top_secret', 'secret', false)).toBeNull() // left out of Auto, as the person set it
    expect(autoAgainLine('secret', 'confidential', true)).toBeNull()
    expect(autoAgainLine(undefined, 'secret', true)).toBeNull() // the first load is no change
    expect(autoAgainLine('secret', 'top_secret', true)).toBeNull()
  })

  it('F6, R13: a collection shows its own level, not one of its raised documents', () => {
    const raised = [{ level: 'top_secret' }, { level: 'top_secret' }] as const
    const info = { name: 'Board', documents: 2, ready: 2, auto_use: true, summary: null, level: 'secret', own_level: 'secret', set_by_organisation: false } as const
    expect(collectionLevelOf(info, raised)).toBe('secret')
    // Held above its own level by the organisation (C17): the level it has, not the one it was given.
    expect(collectionLevelOf({ ...info, level: 'confidential', own_level: 'restricted', set_by_organisation: true }, raised)).toBe('confidential')
    // Until the collections load: the lowest of its documents (never below the collection), else SECRET.
    expect(collectionLevelOf(undefined, [{ level: 'top_secret', own_level: 'top_secret' }, { level: 'confidential', own_level: 'confidential' }])).toBe('confidential')
    expect(collectionLevelOf(undefined, [])).toBe('secret')
    // A document that was not raised has the collection's level (the fallback from 4735199).
    expect(collectionLevelOf(undefined, [{ level: 'top_secret', own_level: 'top_secret' }, { level: 'confidential', own_level: null }])).toBe('confidential')
    expect(collectionLevelOf(undefined, [{ level: 'top_secret', own_level: 'top_secret' }, { level: 'secret' }])).toBe('secret')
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

describe('Collection levels in the library (F1 to F4, F13, C1)', () => {
  const doc = (id: string): KnowledgeDoc => ({ id, name: `${id}.txt`, kind: 'txt', size_bytes: 100, collection: 'Board', origin: '', added_at: '2026-12-20T10:00:00Z', status: 'ready', level: 'secret' })
  const info = (over: Partial<KnowledgeCollectionInfo> = {}): KnowledgeCollectionInfo => ({ name: 'Board', documents: 3, ready: 3, auto_use: true, summary: null, level: 'secret', own_level: 'secret', set_by_organisation: false, ...over })
  // Opened from the keyboard: ArrowDown opens a Radix menu.
  const open = (el: HTMLElement) => fireEvent.keyDown(el, { key: 'ArrowDown' })
  const none = () => undefined

  let levels = LIST
  afterEach(() => {
    levels = LIST
  })
  let docs = ['a', 'b', 'c'].map(doc)
  afterEach(() => {
    docs = ['a', 'b', 'c'].map(doc)
  })
  function showLibrary(...lists: KnowledgeCollectionInfo[][]) {
    vi.spyOn(api.knowledge, 'levels').mockResolvedValue(levels)
    const collections = vi.spyOn(api.knowledge, 'collections')
    for (const list of lists.slice(0, -1)) collections.mockResolvedValueOnce(list)
    collections.mockResolvedValue(lists[lists.length - 1])
    const set = vi.spyOn(api.knowledge, 'setCollectionLevel').mockResolvedValue([])
    render(
      <MemoryRouter>
        <TooltipProvider>
          <Library docs={docs} query="" onQuery={none} filter="all" onFilter={none} run={null} leaving={new Set()} onAddFiles={none} onAsk={none} onOriginal={none} onRemove={none} onRemoveNow={none} onRetry={none} />
        </TooltipProvider>
      </MemoryRouter>,
    )
    return set
  }
  const levelButton = () => screen.findByRole('button', { name: /^Security level of Board/ })
  const item = async (label: string) => (await screen.findAllByRole('menuitemcheckbox')).find((i) => i.textContent?.startsWith(label))!

  it('F1, F2: the level sits after Used by Auto, and raising takes effect at once', async () => {
    const set = showLibrary([info()])
    const trigger = await levelButton()
    const auto = screen.getByRole('switch', { name: 'Use Board automatically' })
    expect(auto.compareDocumentPosition(trigger) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    open(trigger)
    fireEvent.click(await item('TOP SECRET'))
    await waitFor(() => expect(set).toHaveBeenCalledWith('Board', 'top_secret'))
    expect(screen.queryByText(/^Lower Board/)).toBeNull()
  })

  it('F3, C1: lowering asks first with the count, and then says Auto can use it again', async () => {
    const set = showLibrary([info({ level: 'top_secret', own_level: 'top_secret' })], [info()])
    await screen.findByText(LEVEL_LINES.topSecretAuto)
    open(await levelButton())
    fireEvent.click(await item('SECRET'))
    expect(set).not.toHaveBeenCalled()
    const ask = await screen.findByText('Lower Board to SECRET?')
    const dialog = ask.closest('[role="alertdialog"], [role="dialog"]') as HTMLElement
    expect(within(dialog).getByText(/This applies to 3 documents\./)).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lower the level' }))
    await waitFor(() => expect(set).toHaveBeenCalledWith('Board', 'secret', true))
    expect(await screen.findByText(LEVEL_LINES.autoAgain)).toBeTruthy()
  })

  it('F3: lowering to a level linked AI models may use says what is sent, before anything changes', async () => {
    levels = { ...LIST, levels: LIST.levels.map((l) => ({ ...l, choosable: true, why_not: null })) }
    const set = showLibrary([info()])
    open(await levelButton())
    await waitFor(async () => expect((await item('GENERAL RELEASE')).getAttribute('data-disabled')).toBeNull())
    fireEvent.click(await item('GENERAL RELEASE'))
    const dialog = (await screen.findByText('Lower Board to GENERAL RELEASE?')).closest('[role="alertdialog"], [role="dialog"]') as HTMLElement
    expect(within(dialog).getByText(/AIOS can miss one/)).toBeTruthy()
    expect(within(dialog).getByText('Names of people, companies and places are sent as they are written.')).toBeTruthy()
    expect(set).not.toHaveBeenCalled()
  })

  const withOwn = () => [{ ...doc('a'), level: 'top_secret', own_level: 'top_secret' } as KnowledgeDoc, { ...doc('b'), own_level: 'confidential' } as KnowledgeDoc, doc('c')]
  const asked = async () => (await screen.findByText('2 documents in Board have their own security level')).closest('[role="alertdialog"]') as HTMLElement

  it('raising a collection lists the documents with their own level, and keeps them all by default', async () => {
    docs = withOwn()
    const set = showLibrary([info()])
    open(await levelButton())
    fireEvent.click(await item('TOP SECRET'))
    const dialog = await asked()
    expect(set).not.toHaveBeenCalled()
    expect(within(dialog).getByText('Redundant with TOP SECRET, but counts again if the collection is lowered')).toBeTruthy()
    expect(within(dialog).queryByText(/^More restrictive/)).toBeNull()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Keep all and raise the collection' }))
    await waitFor(() => expect(set).toHaveBeenCalledWith('Board', 'top_secret'))
  })

  it('lowering removes only the own level the person picked, after both windows', async () => {
    docs = withOwn()
    const set = showLibrary([info()])
    open(await levelButton())
    fireEvent.click(await item('CONFIDENTIAL'))
    const dialog = await asked()
    expect(within(dialog).getByText('More restrictive than CONFIDENTIAL')).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove the own level of b.txt' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove 1 and continue' }))
    expect(set).not.toHaveBeenCalled()
    const last = (await screen.findByText('Lower Board to CONFIDENTIAL?')).closest('[role="alertdialog"]') as HTMLElement
    expect(within(last).getByText(/This applies to 2 documents\./)).toBeTruthy() // a.txt stays TOP SECRET
    fireEvent.click(within(last).getByRole('button', { name: 'Lower the level' }))
    await waitFor(() => expect(set).toHaveBeenCalledWith('Board', 'confidential', true, ['b']))
  })

  it('a redundant own level has an info mark that keeps or removes it', async () => {
    docs = withOwn()
    showLibrary([info()])
    const setDoc = vi.spyOn(api.knowledge, 'setDocLevel').mockResolvedValue(true)
    await levelButton()
    expect(screen.queryByRole('button', { name: 'Own security level of a.txt' })).toBeNull() // it counts, and shows its chip
    fireEvent.click(screen.getByRole('button', { name: 'Own security level of b.txt' }))
    expect(await screen.findByText(/its own security level, CONFIDENTIAL\. It is redundant with the collection's level, SECRET/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Keep' }))
    expect(setDoc).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Own security level of b.txt' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(setDoc).toHaveBeenCalledWith('b', null))
  })

  it('F4: a TOP SECRET collection locks Auto off and says why', async () => {
    showLibrary([info({ level: 'top_secret', own_level: 'top_secret' })])
    expect(await screen.findByText(LEVEL_LINES.topSecretAuto)).toBeTruthy()
    const auto = screen.getByRole('switch', { name: 'Use Board automatically' })
    expect(auto.getAttribute('aria-checked')).toBe('false')
    expect((auto as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('Left out of Auto')).toBeTruthy()
  })

  it('F13, C17: a level the organisation holds up shows a lock and says so', async () => {
    showLibrary([info({ level: 'confidential', own_level: 'restricted', set_by_organisation: true })])
    expect(await screen.findByText('Your organisation keeps documents at CONFIDENTIAL or above.')).toBeTruthy()
    expect((await levelButton()).getAttribute('aria-label')).toBe('Security level of Board: CONFIDENTIAL')
  })
})

describe('T16, D7: no screen calls a project Restricted', () => {
  const sources = import.meta.glob(['/src/**/*.tsx', '/src/**/*.ts', '!/src/**/*.test.*'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>
  it('the project label reads Sensitive everywhere', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(50)
    const shown = Object.entries(sources).flatMap(([file, text]) =>
      text
        .split('\n')
        .filter((line) => !/^\s*(\/\/|\*|\/\*)/.test(line))
        .filter((line) => /(['"`>]|:\s)Restricted\b/.test(line))
        .map((line) => `${file}: ${line.trim()}`),
    )
    expect(shown).toEqual([])
  })
})
