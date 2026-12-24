import { act, cleanup, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/overlays'
import { useStore } from '@/lib/store'
import type { Conversation, InstalledModel, Message, Project } from '@/lib/types'

// Ready for testing S5: count how often an answer's Markdown is rendered (and so parsed again).
const renders = vi.hoisted(() => ({ count: 0 }))
vi.mock('./Markdown', async (importOriginal) => {
  const real = await importOriginal<typeof import('./Markdown')>()
  return {
    ...real,
    Markdown: (props: Parameters<typeof real.Markdown>[0]) => {
      renders.count++
      return real.Markdown(props)
    },
  }
})
const { ChatPane } = await import('./ChatPane')

const MODEL: InstalledModel = {
  id: 'light',
  catalogue_entry_id: 'light',
  name: 'MiniCPM5 2B',
  file_path: 'light.gguf',
  artifact_digest: 'x',
  size_bytes: 1,
  context_length: 16384,
  licence: 'Apache-2.0',
  tier: 'small',
  installed_at: '2026-12-02T10:00:00Z',
  source: 'download',
}
const CONVERSATION: Conversation = {
  id: 'c1',
  project_id: 'p1',
  title: 'Long conversation',
  classification_effective: 'restricted',
  classification_source: 'project',
  provider_mode: 'local',
  current_provider: 'local',
  model_id: 'light',
  archived: false,
  created_at: '2026-12-02T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
}
const PROJECT = { id: 'p1', name: 'Project', classification: 'restricted', archived: false } as Project

function message(i: number, role: 'user' | 'assistant', extra: Partial<Message> = {}): Message {
  return {
    id: `m${i}`,
    conversation_id: 'c1',
    role,
    content: role === 'user' ? `Question ${i}` : `An **answer** with a list:\n\n- one\n- two\n\nNumber ${i}.`,
    classification_effective: 'restricted',
    classification_source: 'project',
    status: 'complete',
    provider: 'local',
    model_id: 'light',
    prompt_tokens: 0,
    completion_tokens: 0,
    created_at: `2026-12-02T10:${String(i).padStart(2, '0')}:00Z`,
    ...extra,
  }
}

const ANSWERS = 20
const initial = useStore.getState()

// jsdom has no ResizeObserver (the composer's box grows with its text).
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

beforeEach(() => {
  const messages: Message[] = []
  for (let i = 0; i < ANSWERS * 2; i += 2) messages.push(message(i, 'user'), message(i + 1, 'assistant'))
  messages.push(message(98, 'user'), message(99, 'assistant', { content: 'The', status: 'streaming' }))
  useStore.setState({
    installedModels: [MODEL],
    conversations: [CONVERSATION],
    messages,
    generation: { conversation_id: 'c1', message_id: 'm99', phase: 'streaming', provider: 'local' },
  })
})

afterEach(() => {
  cleanup()
  useStore.setState(initial, true)
})

/** One poll of watchAnswer: the generation is read again and the answer so far replaces the old one. */
function tick(text: string) {
  useStore.setState((s) => ({
    generation: { conversation_id: 'c1', message_id: 'm99', phase: 'streaming', provider: 'local' },
    messages: s.messages.map((m) => (m.id === 'm99' ? { ...m, content: text } : m)),
  }))
}

describe('ready for testing s5: only the answer being written is drawn again', () => {
  it('redraws one row per poll in a conversation of forty messages', () => {
    render(
      <MemoryRouter>
        <TooltipProvider>
          <ChatPane conversation={CONVERSATION} project={PROJECT} />
        </TooltipProvider>
      </MemoryRouter>,
    )
    renders.count = 0
    const polls = 5
    for (let i = 1; i <= polls; i++) act(() => tick(`The answer, word ${i}`))
    console.info(`S5: ${renders.count} Markdown renders for ${polls} polls over ${ANSWERS} earlier answers`)
    expect(renders.count).toBe(polls)
  })
})
