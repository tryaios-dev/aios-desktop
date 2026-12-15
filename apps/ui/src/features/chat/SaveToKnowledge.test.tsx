import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SavedDraft, SavedResult } from '@aios/bridge-contract'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { describeEvent } from '@/lib/activity'
import type { EvidenceEvent } from '@/lib/types'
import { SaveDialog } from './SaveToKnowledge'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const DRAFT: SavedDraft = {
  kind: 'conversation',
  conversation_id: 'c1',
  message_id: null,
  title: 'Notice periods',
  summary: {
    asked: 'What notice period the supply contract sets.',
    concluded: 'Ninety days, given in writing.',
    decided: 'Send the notice before 1 December.',
    still_open: 'Who signs the notice.',
  },
  summary_state: 'written',
  flagged: [],
  answers: [{ message_id: 'm2', question: 'What is the notice period?', answer: 'Ninety days [1].', kept: false }],
  sources: [
    { key: 'doc:d1', kind: 'document', name: 'Supply contract.pdf', doc_id: 'd1', places: ['page 4'], passages: 1, ticked: true },
    { key: 'web:https://example.org/late', kind: 'web', name: 'Late payment rules', url: 'https://example.org/late', service: 'brave', words: 'late payment', ticked: true, link_only: true },
  ],
  messages: 2,
  project_name: 'Contracts',
  saved: null,
}

function open(draft: Partial<SavedDraft> = {}, messageId?: string) {
  vi.spyOn(api.knowledge, 'savedDraft').mockResolvedValue({ ...DRAFT, ...draft })
  const save = vi.spyOn(api.knowledge, 'save').mockResolvedValue({ doc_id: 'k1' } as SavedResult)
  const onOpenChange = vi.fn()
  render(
    <MemoryRouter>
      <TooltipProvider>
        <SaveDialog open onOpenChange={onOpenChange} conversationId="c1" messageId={messageId} />
      </TooltipProvider>
    </MemoryRouter>,
  )
  return { save, onOpenChange }
}

describe('Save to my knowledge (v1.1)', () => {
  it('T17: the window shows the summary, answers and sources, and stores nothing before Save', async () => {
    const { save } = open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByDisplayValue('Ninety days, given in writing.')).toBeTruthy()
    expect(within(dialog).getByText('What is the notice period?')).toBeTruthy()
    expect(within(dialog).getByText('Supply contract.pdf')).toBeTruthy()
    expect(within(dialog).getByText('Late payment rules')).toBeTruthy()
    expect(within(dialog).getByText('Written on this computer. Nothing was sent.')).toBeTruthy()
    expect(within(dialog).getByText(/Web pages are kept as a link only/)).toBeTruthy()
    expect(save).not.toHaveBeenCalled() // R14
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1))
    expect(save.mock.calls[0]![0]).toMatchObject({
      conversation_id: 'c1',
      title: 'Notice periods',
      summary_edited: false,
      summary_by: 'aios',
      keep: [],
      sources: ['doc:d1', 'web:https://example.org/late'],
    })
  })

  it('T18, T20: a ticked answer is kept, an unticked source is left out, an edit is counted', async () => {
    const { save } = open()
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: /What is the notice period/ }))
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Late payment rules/ }))
    fireEvent.change(within(dialog).getByLabelText('Decided'), { target: { value: 'Send it in November.' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1))
    expect(save.mock.calls[0]![0]).toMatchObject({ keep: ['m2'], sources: ['doc:d1'], summary_edited: true })
    expect(save.mock.calls[0]![0].summary?.decided).toBe('Send it in November.')
  })

  it('R15: flags figures and names that are not in the conversation', async () => {
    open({ flagged: ['2031', 'Margaret'] })
    expect(await screen.findByText(/They are not in the conversation: 2031, Margaret/)).toBeTruthy()
  })

  it('C13: no clear result invents no conclusion, and the person may write one', async () => {
    const { save } = open({ summary: null, summary_state: 'no_result' })
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('No clear result')).toBeTruthy()
    expect((within(dialog).getByLabelText('Concluded') as HTMLTextAreaElement).value).toBe('')
    expect(within(dialog).getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
    fireEvent.change(within(dialog).getByLabelText('Concluded'), { target: { value: 'Nothing yet.' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1))
    expect(save.mock.calls[0]![0]).toMatchObject({ summary_by: 'person', summary_edited: true })
  })

  it('C15: without a local AI it says so and the person writes the summary', async () => {
    open({ summary: null, summary_state: 'no_local_ai' })
    expect(await screen.findByText('No AI on this computer')).toBeTruthy()
  })

  it('F19: one answer is saved with its question and no summary', async () => {
    const { save } = open({ kind: 'answer', message_id: 'm2', title: 'What is the notice period?', summary: null, summary_state: 'none', answers: [{ ...DRAFT.answers[0]!, kept: true }] }, 'm2')
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Save this answer to my knowledge')).toBeTruthy()
    expect(within(dialog).queryByLabelText('Concluded')).toBeNull()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1))
    expect(save.mock.calls[0]![0]).toMatchObject({ message_id: 'm2', summary: null, keep: ['m2'] })
  })

  it('F23: an earlier save opens as an Update', async () => {
    open({ saved: { doc_id: 'k1', at: '2026-12-10T09:00:00Z', newer: 3 }, summary_state: 'written' })
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Update the saved result')).toBeTruthy()
    expect(within(dialog).getByText(/3 messages came after it/)).toBeTruthy()
    expect(within(dialog).getByRole('button', { name: 'Update' })).toBeTruthy()
  })

  it('R22: Activity says what was saved without its title, summary or address', () => {
    const event = { seq: 5, event_type: 'knowledge_saved', actor: 'user', conversation_id: 'c1', payload: { doc_id: 'k1', kind: 'conversation', update: false, answers: 1, sources: 2 } } as unknown as EvidenceEvent
    const line = describeEvent(event, { projects: [], conversations: [], installed: [] } as never)
    expect(line.what).toBe('Saved a conversation to your secure knowledge, with 2 sources. Written on this computer')
  })
})
