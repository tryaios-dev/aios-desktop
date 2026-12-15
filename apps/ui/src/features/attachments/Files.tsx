import { useEffect, useState } from 'react'
import { BookmarkCheck, FileText, KeyRound, LibraryBig, MonitorSmartphone, Plus, X } from 'lucide-react'
import type { ChatFile } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { formatBytes, pluralise } from '@/lib/format'
import type { MessageFile } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/feedback'
import { Checkbox } from '@/components/ui/fields'
import { Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger, Popover, PopoverContent, PopoverTrigger } from '@/components/ui/overlays'
import { useKnowledgeUse } from '@/features/chat/knowledgeUse'
import { useChatFiles, useConversationFiles } from './store'

/**
 * Files in a conversation v1.0. The + button (F1), the chips above the message box (F3, F4, F10),
 * a drop or a paste (F2), the files on a sent question (F7) and the line under the answer that
 * says what was read (F8). The words on screen are the spec's own: Add files, From My secure
 * knowledge, Reading, Ready, Could not be read, Read in full, Also keep in My secure knowledge.
 */

const STATE: Record<ChatFile['status'], string> = { reading: 'Reading', ready: 'Ready', failed: 'Could not be read' }

/** "PDF · 42 pages", "Excel · 96 KB" (F3). */
export function kindAndSize(f: Pick<ChatFile, 'kind' | 'pages' | 'size_bytes'>): string {
  return `${f.kind} · ${f.pages ? pluralise(f.pages, 'page') : formatBytes(f.size_bytes)}`
}

/** The + button (F1): Add files, and From My secure knowledge. Off this computer no file or
 * document is used, and the menu says so (C15; on a linked model until decision D1 is approved). */
export function AddFilesButton({ conversationId, disabled, elsewhere, onMoveHere }: { conversationId: string; disabled?: boolean; /** Where the conversation runs, when not on this computer. */ elsewhere?: 'company' | 'resource' | null; onMoveHere?: () => void }) {
  // From My secure knowledge opens the document list once the menu has closed, and the focus is
  // not given back to the + button (found in testing: it closed the list as soon as it opened).
  const [library, setLibrary] = useState(false)
  return (
    <Menu>
      <MenuTrigger asChild disabled={disabled}>
        <button
          type="button"
          disabled={disabled}
          aria-label="Add files"
          className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-ink-soft transition-colors duration-(--duration-micro) hover:bg-ink-6 hover:text-ink disabled:cursor-not-allowed disabled:opacity-60 data-[state=open]:bg-ink-6 data-[state=open]:text-ink"
        >
          <Plus className="size-4" />
        </button>
      </MenuTrigger>
      <MenuContent
        align="start"
        side="top"
        className="w-72"
        onCloseAutoFocus={(e) => {
          if (!library) return
          e.preventDefault()
          setLibrary(false)
          useKnowledgeUse.getState().openPicker(conversationId)
        }}
      >
        {elsewhere ? (
          <>
            <MenuLabel>Files stay on this computer</MenuLabel>
            <p className="px-2 pb-2 text-xs leading-4.5 text-ink-soft">
              This conversation runs on {elsewhere === 'company' ? 'the company server' : 'a linked AI model'}. Files and documents are used only with the AI on this computer.
            </p>
            {onMoveHere && (
              <MenuItem icon={<FileText className="size-4" />} onSelect={onMoveHere}>
                Move back to this computer
              </MenuItem>
            )}
          </>
        ) : (
          <>
            <MenuItem icon={<FileText className="size-4" />} onSelect={() => void useChatFiles.getState().pick(conversationId)}>
              Add files
            </MenuItem>
            <MenuItem icon={<LibraryBig className="size-4" />} onSelect={() => setLibrary(true)}>
              From My secure knowledge
            </MenuItem>
          </>
        )}
      </MenuContent>
    </Menu>
  )
}

function FileChip({ conversationId, file }: { conversationId: string; file: ChatFile }) {
  const [keeping, setKeeping] = useState(false)
  const state = STATE[file.status]
  return (
    <li className="flex max-w-full flex-col gap-0.5">
      <span
        className={cn(
          'inline-flex h-7 max-w-full items-center gap-1.5 rounded-md border bg-paper-raised pl-2 pr-1 text-xs leading-none',
          file.status === 'failed' ? 'border-brass/50' : 'border-line-soft',
        )}
        aria-label={`${file.name}, ${kindAndSize(file)}, ${state}`}
      >
        <FileText className="size-3.5 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
        <Popover>
          <PopoverTrigger asChild>
            <button type="button" className="max-w-56 cursor-pointer truncate font-medium text-ink hover:underline" title={file.name}>
              {file.name}
            </button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-80">
            <div className="text-sm font-semibold leading-5 text-ink">{file.name}</div>
            <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">
              {kindAndSize(file)} · {state}. Read on this computer; only its text is kept, with this conversation.
            </p>
            {file.problem && <p className="mt-2 text-xs leading-4.5 text-ink">{file.problem}</p>}
            {file.status === 'ready' && (
              <label className="mt-3 flex items-start gap-2 text-sm leading-5 text-ink">
                <Checkbox
                  className="mt-0.5"
                  checked={file.kept}
                  disabled={file.kept || keeping}
                  onCheckedChange={async (v) => {
                    if (v !== true) return
                    setKeeping(true)
                    await useChatFiles.getState().keep(conversationId, file.id)
                    setKeeping(false)
                  }}
                />
                <span>
                  Also keep in My secure knowledge
                  <span className="block text-xs leading-4.5 text-ink-soft">{file.kept ? 'It is in the library too, in Added one by one.' : 'Without it the file is in this conversation only.'}</span>
                </span>
              </label>
            )}
          </PopoverContent>
        </Popover>
        <span className="shrink-0 text-ink-50 tabular">{kindAndSize(file)}</span>
        {file.status === 'reading' ? (
          <span className="inline-flex shrink-0 items-center gap-1 text-ink-soft">
            <Spinner className="size-3" label={`Reading ${file.name}`} />
            Reading
          </span>
        ) : (
          <span className={cn('shrink-0 font-medium', file.status === 'ready' ? 'text-green-dark' : 'text-brass-dark')}>{state}</span>
        )}
        {file.kept && <BookmarkCheck className="size-3.5 shrink-0 text-green" aria-label="Also in My secure knowledge" />}
        {file.has_secret && <KeyRound className="size-3.5 shrink-0 text-brass-dark" aria-label="Holds a password or key" />}
        <button
          type="button"
          onClick={() => void useChatFiles.getState().remove(conversationId, file.id)}
          aria-label={`Remove ${file.name}`}
          className="inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-sm text-ink-50 hover:bg-ink-6 hover:text-ink"
        >
          <X className="size-3.5" />
        </button>
      </span>
      {file.status === 'failed' && file.problem && <span className="pl-1 text-2xs leading-4 text-ink-soft">{file.problem}</span>}
      {file.has_secret && <span className="pl-1 text-2xs leading-4 text-ink-soft">It holds a password or key. It is never sent to another AI model.</span>}
    </li>
  )
}

/** The chips above the message box (F3): each file of the conversation, and the files just
 * refused with their reason (nothing of those is kept). */
export function FileChips({ conversationId }: { conversationId: string }) {
  const files = useConversationFiles(conversationId)
  const refused = useChatFiles((s) => s.refused[conversationId])
  const problem = useChatFiles((s) => s.problem[conversationId])
  if (!files.length && !refused?.length && !problem) return null
  return (
    <div className="flex flex-col gap-1 px-3 pt-2.5">
      <ul className="flex flex-wrap items-start gap-1.5" aria-label="Files in this conversation">
        {files.map((f) => (
          <FileChip key={f.id} conversationId={conversationId} file={f} />
        ))}
        {(refused ?? []).map((r) => (
          <li key={r.name} className="flex max-w-full flex-col gap-0.5">
            <span className="inline-flex h-7 max-w-full items-center gap-1.5 rounded-md border border-brass/50 bg-paper-raised pl-2 pr-1 text-xs leading-none" aria-label={`${r.name}, could not be read`}>
              <FileText className="size-3.5 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
              <span className="max-w-56 truncate font-medium text-ink" title={r.name}>
                {r.name}
              </span>
              <span className="shrink-0 font-medium text-brass-dark">Could not be read</span>
              <button
                type="button"
                onClick={() => useChatFiles.getState().clearRefused(conversationId, r.name)}
                aria-label={`Clear ${r.name}`}
                className="inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-sm text-ink-50 hover:bg-ink-6 hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            </span>
            <span className="pl-1 text-2xs leading-4 text-ink-soft">{r.reason}</span>
          </li>
        ))}
      </ul>
      {problem && <p className="text-2xs leading-4 text-brass-dark">{problem}</p>}
    </div>
  )
}

/** Files dropped anywhere on the conversation (F2). Returns whether files are being dragged over
 * it, for the hint. The File objects go to the preload, which works out each path (B3). */
export function useFileDrop(conversationId: string, enabled: boolean): boolean {
  const [over, setOver] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let depth = 0
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files')
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth += 1
      setOver(true)
    }
    const overIt = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault()
    }
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return
      depth = Math.max(0, depth - 1)
      if (!depth) setOver(false)
    }
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth = 0
      setOver(false)
      void useChatFiles.getState().add(conversationId, Array.from(e.dataTransfer?.files ?? []))
    }
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragover', overIt)
    window.addEventListener('dragleave', leave)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragover', overIt)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('drop', drop)
    }
  }, [conversationId, enabled])
  return over
}

/** A pasted file (F2): the same list a drop gives. True when the paste held files. */
export function pasteFiles(conversationId: string, data: DataTransfer | null): boolean {
  const files = Array.from(data?.files ?? [])
  if (!files.length) return false
  void useChatFiles.getState().add(conversationId, files)
  return true
}

/** The files a sent question was asked with (F7). A file removed since says so (C19). */
export function SentFiles({ files }: { files: MessageFile[] }) {
  if (!files.length) return null
  return (
    <ul className="flex max-w-[min(78%,640px)] flex-wrap items-center justify-end gap-1.5" aria-label="Files this was asked with">
      <li className="text-2xs leading-4 text-ink-50" aria-hidden>
        Asked with:
      </li>
      {files.map((f, i) => (
        <li key={`${f.name}-${i}`} className="inline-flex h-5 max-w-full items-center gap-1 rounded-sm border border-line-soft bg-paper-raised px-1.5 text-2xs leading-none text-ink-soft" title={f.name}>
          <FileText className="size-3 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
          <span className={cn('max-w-60 truncate leading-4', !f.file_id && 'line-through')}>{f.name}</span>
          {!f.file_id && <span className="text-ink-50">removed</span>}
        </li>
      ))}
    </ul>
  )
}

/** "Supply contract.pdf: pages 7, 8 and 12 of 42 read." One line for each file (F8, R10). */
export function readLine(f: MessageFile): string {
  if (f.read === 'Read in full') return `${f.name}: Read in full.`
  if (/^(pages?|A summary from pages?) /.test(f.read)) return `${f.name}: ${f.read} read.`
  return `${f.name}: ${f.read}.`
}

/** C9: on another model nothing of a file is sent; the last answer offers to answer on this
 * computer instead: the conversation comes back here and the question is asked again. */
export const NOT_SENT = 'Not sent:'

export function FilesRead({ files, conversationId, isLast }: { files: MessageFile[]; conversationId?: string; isLast?: boolean }) {
  const [moving, setMoving] = useState(false)
  if (!files.length) return null
  const notSent = files.some((f) => f.read.startsWith(NOT_SENT))
  return (
    <div className="mt-2 flex max-w-[760px] flex-col gap-1">
      <ul className="flex flex-col gap-0.5" aria-label="What the answer was given from each file">
        {files.map((f, i) => (
          <li key={`${f.name}-${i}`} className="text-xs leading-4.5 text-ink-soft">
            {readLine(f)}
          </li>
        ))}
      </ul>
      {notSent && isLast && conversationId && (
        <div>
          <Button
            size="sm"
            variant="ghost"
            loading={moving}
            leading={<MonitorSmartphone className="size-3.5" />}
            onClick={async () => {
              setMoving(true)
              if (await api.conversations.moveBack(conversationId)) await api.conversations.regenerate(conversationId, [], 'auto')
              setMoving(false)
            }}
          >
            Answer on this computer
          </Button>
        </div>
      )}
    </div>
  )
}
