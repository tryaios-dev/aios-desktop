import { useEffect } from 'react'
import { create } from 'zustand'
import { errorCode, type AddedChatFiles, type ChatFile, type RefusedFile } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { messageFor } from '@/bridge/live'
import { whenShown } from '@/lib/visible'

/**
 * Files in a conversation v1.0. The files of each conversation, as the backend has them (B10:
 * nothing is kept in the window alone), plus the files just refused, shown with their reason
 * until the person clears them (nothing of those is kept anywhere, T2).
 */
interface ChatFilesState {
  files: Record<string, ChatFile[]>
  refused: Record<string, RefusedFile[]>
  /** A problem talking to the backend, in a sentence (the add or the remove did not happen). */
  problem: Record<string, string | null>
  load: (conversationId: string) => Promise<void>
  pick: (conversationId: string) => Promise<void>
  add: (conversationId: string, files: readonly File[]) => Promise<void>
  remove: (conversationId: string, fileId: string) => Promise<void>
  keep: (conversationId: string, fileId: string) => Promise<void>
  clearRefused: (conversationId: string, name?: string) => void
}

export const useChatFiles = create<ChatFilesState>((set) => {
  const added = (conversationId: string, result: AddedChatFiles | null) => {
    if (!result) return
    set((s) => ({
      files: { ...s.files, [conversationId]: [...(s.files[conversationId] ?? []), ...result.files] },
      refused: { ...s.refused, [conversationId]: [...(s.refused[conversationId] ?? []), ...result.refused] },
      problem: { ...s.problem, [conversationId]: null },
    }))
  }
  const failed = (conversationId: string, err: unknown) =>
    set((s) => ({ problem: { ...s.problem, [conversationId]: messageFor(err) } }))
  return {
    files: {},
    refused: {},
    problem: {},
    // Found in testing: one failed look while a 45 MB file was being stored left "Something went
    // wrong" under the chips for good. A look that fails is tried again by the next one; it says
    // nothing, and a look that works clears an earlier problem.
    load: async (conversationId) => {
      try {
        const files = await api.attachments.list(conversationId)
        set((s) => ({ files: { ...s.files, [conversationId]: files }, problem: { ...s.problem, [conversationId]: null } }))
      } catch {
        // the chips keep what they showed; the next look tries again
      }
    },
    pick: async (conversationId) => {
      try {
        added(conversationId, await api.attachments.pick(conversationId))
      } catch (err) {
        failed(conversationId, err)
      }
    },
    add: async (conversationId, files) => {
      if (!files.length) return
      try {
        added(conversationId, await api.attachments.add(conversationId, files))
      } catch (err) {
        failed(conversationId, err)
      }
    },
    remove: async (conversationId, fileId) => {
      try {
        await api.attachments.remove(conversationId, fileId)
        set((s) => ({ files: { ...s.files, [conversationId]: (s.files[conversationId] ?? []).filter((f) => f.id !== fileId) } }))
      } catch (err) {
        failed(conversationId, err)
      }
    },
    keep: async (conversationId, fileId) => {
      try {
        const kept = await api.attachments.keep(conversationId, fileId)
        set((s) => ({ files: { ...s.files, [conversationId]: (s.files[conversationId] ?? []).map((f) => (f.id === fileId ? kept : f)) } }))
      } catch (err) {
        const moved = errorCode(err) === 'file_moved'
        set((s) => ({
          problem: {
            ...s.problem,
            [conversationId]: moved ? 'AIOS cannot find this file any more. Add it in My secure knowledge.' : messageFor(err),
          },
        }))
      }
    },
    clearRefused: (conversationId, name) =>
      set((s) => ({
        refused: { ...s.refused, [conversationId]: name ? (s.refused[conversationId] ?? []).filter((r) => r.name !== name) : [] },
      })),
  }
})

const EMPTY: ChatFile[] = []

/** The files of a conversation, loaded when it opens and followed while any is still Reading (B6). */
export function useConversationFiles(conversationId: string): ChatFile[] {
  const files = useChatFiles((s) => s.files[conversationId] ?? EMPTY)
  const reading = files.some((f) => f.status === 'reading')
  useEffect(() => {
    void useChatFiles.getState().load(conversationId)
  }, [conversationId])
  useEffect(() => {
    if (!reading) return
    const timer = window.setInterval(whenShown(() => void useChatFiles.getState().load(conversationId)), 1000)
    return () => window.clearInterval(timer)
  }, [conversationId, reading])
  return files
}
