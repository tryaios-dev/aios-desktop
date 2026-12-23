import { afterEach, describe, expect, it, vi } from 'vitest'
import { bridge } from '@/bridge'
import { api } from '@/lib/api'
import { useDocuments } from '@/features/documents/store'
import { askFromHome } from './ask'

const conversation = { id: 'c1', project_id: 'p1', current_provider: 'local' } as never

afterEach(() => {
  vi.restoreAllMocks()
  useDocuments.setState({ pick: {}, planning: {}, notices: {} })
})

describe('A question asked on Home', () => {
  it('is sent with Use my knowledge on Auto, as from the message box', async () => {
    vi.spyOn(bridge().documents, 'intent').mockResolvedValue({ action: null })
    const send = vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: true })
    expect(await askFromHome(conversation, 'What does the contract say about the notice period?')).toBe(true)
    expect(send).toHaveBeenCalledWith('c1', 'What does the contract say about the notice period?', [], false, 'auto')
  })

  it('B7: a request for a document gets a plan, with Use my knowledge on Auto, and is not sent as a message', async () => {
    vi.spyOn(bridge().documents, 'intent').mockResolvedValue({ action: 'create', kind: 'document', file_type: 'docx' })
    const plan = vi.spyOn(bridge().documents, 'plan').mockRejectedValue(new Error('stop here'))
    const send = vi.spyOn(api.conversations, 'send')
    await askFromHome(conversation, 'Write a Word report about the supply contract')
    expect(plan).toHaveBeenCalledWith('c1', expect.objectContaining({ text: 'Write a Word report about the supply contract', knowledge_mode: 'auto', kind: 'document', file_type: 'docx' }))
    expect(send).not.toHaveBeenCalled()
  })

  it('gives the words back when it could not be sent', async () => {
    vi.spyOn(bridge().documents, 'intent').mockResolvedValue({ action: null })
    vi.spyOn(api.conversations, 'send').mockResolvedValue({ ok: false, reason: 'not_allowed', detail: 'Nothing was sent.' })
    expect(await askFromHome(conversation, 'Hello')).toBe(false)
  })
})
