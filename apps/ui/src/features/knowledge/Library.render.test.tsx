import { act, cleanup, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/overlays'
import type { KnowledgeDoc } from '@/lib/types'

// Ready for testing S6: count how often a document's row is drawn (each row draws one FileTile).
const drawn = vi.hoisted(() => ({ count: 0 }))
vi.mock('./KnowledgeArt', async (importOriginal) => {
  const real = await importOriginal<typeof import('./KnowledgeArt')>()
  return {
    ...real,
    FileTile: (props: Parameters<typeof real.FileTile>[0]) => {
      drawn.count++
      return real.FileTile(props)
    },
  }
})
const { Library } = await import('./Library')

afterEach(cleanup)

const DOCS: KnowledgeDoc[] = Array.from({ length: 400 }, (_, i) => ({
  id: `d${i}`,
  name: `Report ${i}.pdf`,
  kind: 'PDF',
  size_bytes: 1000 + i,
  collection: `Folder ${i % 4}`,
  origin: `C:/x/Folder ${i % 4}`,
  added_at: '2026-12-01T09:00:00Z',
  status: 'ready',
}))

/** A fresh set of callbacks each time, as KnowledgeView makes them on every render. */
function library(docs: KnowledgeDoc[], query = '') {
  const noop = () => {}
  return (
    <MemoryRouter>
      <TooltipProvider>
        <Library docs={docs} query={query} onQuery={() => {}} filter="all" onFilter={() => {}} run={null} leaving={new Set()} onAddFiles={() => {}} onAsk={() => {}} onOriginal={noop} onRemove={() => {}} onRemoveNow={() => {}} onRetry={() => {}} />
      </TooltipProvider>
    </MemoryRouter>
  )
}

describe('ready for testing s6: a library of 400 documents', () => {
  it('draws every row once the list has settled', async () => {
    const view = render(library(DOCS))
    await act(async () => {})
    expect(view.container.querySelectorAll('li').length).toBe(400)
  })

  it('does not draw the rows again when the list is read again unchanged', async () => {
    const view = render(library(DOCS))
    await act(async () => {})
    drawn.count = 0
    view.rerender(library([...DOCS])) // a new list and new callbacks, the same documents
    await act(async () => {})
    expect(drawn.count).toBe(0)
  })

  it('draws only the row that changed', async () => {
    const view = render(library(DOCS))
    await act(async () => {})
    drawn.count = 0
    view.rerender(library(DOCS.map((d) => (d.id === 'd7' ? { ...d, status: 'failed' as const, problem: 'It could not be read.' } : d))))
    await act(async () => {})
    expect(drawn.count).toBe(1)
  })
})
