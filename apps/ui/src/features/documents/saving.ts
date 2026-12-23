import { create } from 'zustand'
import { errorCode, type DocumentFileType, type DocumentSaved, type SecurityLevel, type WrittenDocument } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { messageFor, refreshEvents } from '@/bridge/live'
import { useStore } from '@/lib/store'
import { pluralise } from '@/lib/format'
import type { Message } from '@/lib/types'
import { chartPictures } from '@/features/chat/Chart'
import { answerHtml, documentHtml } from './print'

/**
 * Save as (F1) and Save a copy (F8): the system's save window, then the file, written by the
 * backend where the person chose (B14). A Sensitive project asks first (C19), and so does material
 * at CONFIDENTIAL or above (Security levels F12). Nothing here is
 * AI: the file is built from what is on screen.
 */

export interface Question {
  project: string
  /** A Sensitive project (C19); otherwise the material's level asks (Security levels F12, B11). */
  sensitive: boolean
  level: SecurityLevel | null
  /** Save as for an answer (F1), Save a copy for a document (F8). */
  action: 'save_as' | 'copy'
  resolve: (yes: boolean) => void
}

/** The question before a copy leaves AIOS (C19, Security levels F12), shown by DocumentDialogs. */
export const useSaveQuestion = create<{ question: Question | null }>(() => ({ question: null }))

function askRestricted(project: string, sensitive: boolean, level: SecurityLevel | null, action: Question['action']): Promise<boolean> {
  useSaveQuestion.getState().question?.resolve(false)
  return new Promise((resolve) => useSaveQuestion.setState({ question: { project, sensitive, level, action, resolve } }))
}

export function answerRestricted(yes: boolean): void {
  const q = useSaveQuestion.getState().question
  useSaveQuestion.setState({ question: null })
  q?.resolve(yes)
}

const toast = (t: Parameters<ReturnType<typeof useStore.getState>['toast']>[0]) => useStore.getState().toast(t)

function projectName(conversationId: string): string {
  const s = useStore.getState()
  const conv = s.conversations.find((c) => c.id === conversationId)
  return s.projects.find((p) => p.id === conv?.project_id)?.name ?? 'This project'
}

const EXTENSION: Record<DocumentFileType, string> = { docx: 'docx', pdf: 'pdf', xlsx: 'xlsx', pptx: 'pptx' }

/** "Saved to Documents" (design 3, 11): the folder's own name, and what was left out. */
function saved(result: DocumentSaved): void {
  const left = result.left_out
  const notes = [
    left.pictures > 0 && `${pluralise(left.pictures, 'picture')} ${left.pictures === 1 ? 'was' : 'were'} left out of the file.`,
    left.tables_too_wide > 0 && `${pluralise(left.tables_too_wide, 'table')} too wide for the page ${left.tables_too_wide === 1 ? 'is' : 'are'} on a page of ${left.tables_too_wide === 1 ? 'its' : 'their'} own.`,
  ].filter(Boolean)
  toast({
    kind: 'success',
    title: `Saved to ${result.folder}`,
    description: ['This copy is now outside AIOS.', ...notes].join(' '),
    action: { label: 'Show in folder', onClick: () => void bridge().documents.showInFolder(result.path).catch(() => undefined) },
  })
  void refreshEvents().catch(() => undefined)
}

/** Design 30: the copy was not written; the document in AIOS is unchanged. */
function notSaved(err: unknown, fileName: string, again: () => void): void {
  const code = errorCode(err)
  const description =
    code === 'copy_not_written_in_use'
      ? `${fileName} is open in another program. Close it there, then save again. The document in AIOS is unchanged.`
      : code === 'copy_not_written_folder' || code === 'copy_not_written' || code === 'invalid_path'
        ? 'You cannot save to this folder. Choose another one. The document in AIOS is unchanged.'
        : code === 'no_table'
          ? 'This answer has no table to put in a workbook. Save it as Word or PDF instead.'
          : `${messageFor(err)} The document in AIOS is unchanged.`
  toast({ kind: 'deny', title: 'The copy was not saved', description, duration: 9000, action: { label: 'Save again', onClick: again } })
}

/** Save as under an answer (F1): no AI, nothing sent. */
export async function saveAnswer(message: Message, fileType: DocumentFileType): Promise<void> {
  let target
  try {
    target = await bridge().documents.answerSaveTarget(message.id)
  } catch (err) {
    toast({ kind: 'deny', title: 'The copy was not saved', description: messageFor(err) })
    return
  }
  let confirmed = false
  if (target.restricted || target.asks_first) {
    confirmed = await askRestricted(projectName(message.conversation_id), target.restricted, target.level ?? null, 'save_as')
    if (!confirmed) return
  }
  try {
    const result = await bridge().documents.saveAnswer(message.id, {
      file_type: fileType,
      confirmed,
      // The save window may be switched to PDF: the printed view goes along (B5).
      ...(target.file_types.includes('pdf') ? { html: answerHtml(target.file_name, message.content) } : {}),
      // A Word file shows the charts as they are drawn here (B13).
      ...(target.file_types.includes('docx') ? { chart_pictures: await chartPictures(message.content) } : {}),
    })
    if (result) saved(result)
  } catch (err) {
    notSaved(err, `${target.file_name}.${EXTENSION[fileType]}`, () => void saveAnswer(message, fileType))
  }
}

/** "For the board · 14 December 2026" (D9). */
export function titleLine(audience: string | null | undefined, when: string | null | undefined, language?: string | null): string | null {
  // English and Italian, as the file has it (office/words.py).
  const italian = !!language?.toLowerCase().startsWith('it')
  const date = when ? new Date(when).toLocaleDateString(italian ? 'it-IT' : 'en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : null
  const who = audience ? `${italian ? 'Per' : 'For'} ${audience.replace(/^(?:for|per)\s+/i, '')}` : null
  return [who, date].filter(Boolean).join(' · ') || null
}

/** Save a copy of a document (F8), the version shown. */
export async function saveCopy(doc: WrittenDocument, fileType?: DocumentFileType, version?: number): Promise<void> {
  const type = fileType ?? doc.file_type
  let target
  try {
    target = await bridge().documents.saveTarget(doc.id)
  } catch (err) {
    toast({ kind: 'deny', title: 'The copy was not saved', description: messageFor(err) })
    return
  }
  let confirmed = false
  if (target.restricted || target.asks_first) {
    confirmed = await askRestricted(projectName(doc.conversation_id), target.restricted, target.level ?? null, 'copy')
    if (!confirmed) return
  }
  try {
    let html: string | undefined
    let charts: Array<string | null> = []
    if (target.file_types.includes('pdf') || target.file_types.includes('docx')) {
      const content = await bridge().documents.content(doc.id, version)
      // The save window may be switched to PDF: the printed view goes along, made here (B5).
      if (target.file_types.includes('pdf')) html = documentHtml(content, titleLine(content.audience ?? doc.audience, content.created_at ?? doc.created_at, doc.language))
      // A Word file shows the charts as they are drawn here (B13).
      if (target.file_types.includes('docx')) charts = await chartPictures(content.sections.map((s) => s.text).join('\n\n'))
    }
    const result = await bridge().documents.saveCopy(doc.id, { file_type: type, confirmed, ...(version ? { version } : {}), ...(html ? { html } : {}), ...(charts.length ? { chart_pictures: charts } : {}) })
    if (result) saved(result)
  } catch (err) {
    notSaved(err, `${target.file_name}.${EXTENSION[type]}`, () => void saveCopy(doc, fileType, version))
  }
}
