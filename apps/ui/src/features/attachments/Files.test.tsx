import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChatFile } from '@aios/bridge-contract'
import { TooltipProvider } from '@/components/ui/overlays'
import { api } from '@/lib/api'
import { FileChips, FilesRead, SentFiles, kindAndSize, readLine } from './Files'
import { useChatFiles } from './store'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useChatFiles.setState({ files: {}, refused: {}, problem: {} })
})

function file(over: Partial<ChatFile>): ChatFile {
  return {
    id: 'f1',
    conversation_id: 'c1',
    name: 'Supply contract.pdf',
    kind: 'PDF',
    size_bytes: 420_000,
    pages: 42,
    status: 'ready',
    problem: null,
    has_secret: false,
    kept: false,
    added_at: '2026-12-15T10:00:00Z',
    ...over,
  }
}

async function show(files: ChatFile[], refused: { name: string; reason: string }[] = []) {
  vi.spyOn(api.attachments, 'list').mockResolvedValue(files)
  useChatFiles.setState({ files: { c1: files }, refused: { c1: refused } })
  await act(async () => {
    render(
      <TooltipProvider>
        <FileChips conversationId="c1" />
      </TooltipProvider>,
    )
  })
}

describe('Files in a conversation: the chips (F3, F4)', () => {
  it('f3: each chip shows the name, the kind and size, and Reading, Ready or Could not be read', async () => {
    await show([
      file({}),
      file({ id: 'f2', name: 'Prices 2026.xlsx', kind: 'Excel', pages: null, size_bytes: 96 * 1024, status: 'reading' }),
      file({ id: 'f3', name: 'Scan 0412.pdf', pages: null, status: 'failed', problem: 'This file has no text in it (it may be a scanned picture), so there is nothing for AIOS to read yet.' }),
    ])
    expect(screen.getByLabelText('Supply contract.pdf, PDF · 42 pages, Ready')).toBeTruthy()
    expect(screen.getByLabelText(/^Prices 2026\.xlsx, Excel · 96(\.0)? KB, Reading$/)).toBeTruthy()
    expect(screen.getByLabelText(/^Scan 0412\.pdf, PDF · .*, Could not be read$/)).toBeTruthy()
    // f4: the reason in one sentence, as My secure knowledge says it
    expect(screen.getByText(/has no text in it \(it may be a scanned picture\)/)).toBeTruthy()
  })

  it('f3: the cross removes the file (its text goes in the backend, R9)', async () => {
    const remove = vi.spyOn(api.attachments, 'remove').mockResolvedValue(undefined)
    await show([file({})])
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Remove Supply contract.pdf' }))
    })
    expect(remove).toHaveBeenCalledWith('c1', 'f1')
    expect(screen.queryByText('Supply contract.pdf')).toBeNull()
  })

  it('t2: a refused file shows its reason and can be cleared; nothing of it is kept', async () => {
    await show([], [{ name: 'photo.png', reason: 'This is a picture. AIOS reads documents with text in them in this version.' }])
    expect(screen.getByLabelText('photo.png, could not be read')).toBeTruthy()
    expect(screen.getByText(/This is a picture\./)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Clear photo.png' }))
    expect(screen.queryByText('photo.png')).toBeNull()
  })

  it('r6, c12: a file that holds a password or key says it is never sent', async () => {
    await show([file({ has_secret: true })])
    expect(screen.getByText('It holds a password or key. It is never sent to another AI model.')).toBeTruthy()
  })

  it('c6: every chip control is a button a keyboard and a screen reader reach', async () => {
    await show([file({})])
    expect(screen.getByRole('button', { name: 'Supply contract.pdf' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Remove Supply contract.pdf' })).toBeTruthy()
  })
})

describe('Files in a conversation: on the messages (F7, F8, C19)', () => {
  it('f8: one line for each file says what the AI was given', () => {
    render(
      <FilesRead
        files={[
          { file_id: 'f1', name: 'Supply contract.pdf', kind: 'PDF', read: 'pages 7, 8 and 12 of 42' },
          { file_id: 'f2', name: 'Notes.txt', kind: 'Text', read: 'Read in full' },
        ]}
      />,
    )
    expect(screen.getByText('Supply contract.pdf: pages 7, 8 and 12 of 42 read.')).toBeTruthy()
    expect(screen.getByText('Notes.txt: Read in full.')).toBeTruthy()
  })

  it('c5, r10: a summary of a long file says it was made from parts', () => {
    expect(readLine({ file_id: 'f1', name: 'A.pdf', kind: 'PDF', read: 'A summary from pages 1 to 3 and 9 of 20' })).toBe('A.pdf: A summary from pages 1 to 3 and 9 of 20 read.')
    expect(readLine({ file_id: 'f1', name: 'A.pdf', kind: 'PDF', read: 'Not sent: files are used with the AI on this computer only' })).toBe('A.pdf: Not sent: files are used with the AI on this computer only.')
  })

  it('f7, c19: a sent question shows its files, and a removed one says so', () => {
    render(
      <SentFiles
        files={[
          { file_id: 'f1', name: 'Supply contract.pdf', kind: 'PDF', read: 'Read in full' },
          { file_id: null, name: 'Old prices.xlsx', kind: 'Excel', read: 'Removed, so it was not used' },
        ]}
      />,
    )
    expect(screen.getByText('Supply contract.pdf')).toBeTruthy()
    expect(screen.getByText('removed')).toBeTruthy()
  })

  it('f3: the kind and size read as the spec shows them', () => {
    expect(kindAndSize({ kind: 'PDF', pages: 42, size_bytes: 1 })).toBe('PDF · 42 pages')
    expect(kindAndSize({ kind: 'Excel', pages: null, size_bytes: 96 * 1024 })).toMatch(/^Excel · 96(\.0)? KB$/)
  })
})

describe('Files in a conversation on another AI model (C9, R2)', () => {
  const NOT_SENT = { file_id: 'f1', name: 'Supply contract.pdf', kind: 'PDF', read: 'Not sent: files are used with the AI on this computer only' }

  it('c9: the last answer offers to answer on this computer, and does it', async () => {
    const moveBack = vi.spyOn(api.conversations, 'moveBack').mockResolvedValue(true)
    const regenerate = vi.spyOn(api.conversations, 'regenerate').mockResolvedValue(undefined as never)
    render(<FilesRead files={[NOT_SENT]} conversationId="c1" isLast />)
    expect(screen.getByText('Supply contract.pdf: Not sent: files are used with the AI on this computer only.')).toBeTruthy()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Answer on this computer' }))
    })
    expect(moveBack).toHaveBeenCalledWith('c1')
    expect(regenerate).toHaveBeenCalledWith('c1', [], 'auto')
  })

  it('c9: nothing is offered under an older answer, nor when the file was used', () => {
    const { rerender } = render(<FilesRead files={[NOT_SENT]} conversationId="c1" isLast={false} />)
    expect(screen.queryByRole('button', { name: 'Answer on this computer' })).toBeNull()
    rerender(<FilesRead files={[{ ...NOT_SENT, read: 'Read in full' }]} conversationId="c1" isLast />)
    expect(screen.queryByRole('button', { name: 'Answer on this computer' })).toBeNull()
  })
})
