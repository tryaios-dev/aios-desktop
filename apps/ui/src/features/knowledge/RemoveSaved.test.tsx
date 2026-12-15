import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { KnowledgeDoc } from '@/lib/types'
import { RemoveDialog } from './KnowledgeDialogs'
import { SAVED_COLLECTION, SAVED_KIND } from './helpers'

afterEach(cleanup)

function saved(deleted: boolean): KnowledgeDoc {
  return {
    id: 'd1',
    name: 'Notice periods',
    kind: SAVED_KIND,
    size_bytes: 200,
    collection: SAVED_COLLECTION,
    origin: '',
    added_at: '2026-12-14T10:00:00Z',
    status: 'ready',
    saved: { kind: 'conversation', project_name: 'Contracts', conversation_title: 'Notice periods', conversation_deleted: deleted, covers: 2 },
  }
}

describe('Removing a saved result (R21)', () => {
  it('says the conversation is not changed while it is there', () => {
    render(<RemoveDialog doc={saved(false)} open onOpenChange={() => {}} onConfirm={() => {}} />)
    expect(screen.getByText(/The conversation is not changed/)).toBeTruthy()
  })

  it('found in testing: does not speak of a conversation that was already deleted', () => {
    render(<RemoveDialog doc={saved(true)} open onOpenChange={() => {}} onConfirm={() => {}} />)
    expect(screen.queryByText(/The conversation is not changed/)).toBeNull()
    expect(screen.getByText('The documents it used stay in your knowledge.')).toBeTruthy()
  })
})
