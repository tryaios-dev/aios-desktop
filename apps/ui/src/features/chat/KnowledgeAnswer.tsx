import { useEffect, useState } from 'react'
import { BookmarkCheck, FileText, LibraryBig, MonitorSmartphone, X } from 'lucide-react'
import type { KnowledgeCheck } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { pluralise } from '@/lib/format'
import { useStore } from '@/lib/store'
import type { Message, Source } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/overlays'
import { Markdown } from './Markdown'
import { LevelChip, type SecurityLevel } from '@/components/ui/chips'
import { LEVEL_LINES } from '@/features/knowledge/Levels'

/**
 * What an answer from My secure knowledge shows under it (whole-library spec v1.0): its sources,
 * each opening the passage it came from (F5); how much of the library was searched (F8); why
 * documents were not used (F6, F12, C5, R2); the files to choose from when a name fits two (F9);
 * and the check across many files, with its progress and a Stop button (F11).
 */

/** "Searched 412 of 430. 18 are still being read. 2 could not be read." */
export function coverageLine(k: NonNullable<Message['knowledge']>): string | null {
  if (k.kind === 'chosen' || k.total === undefined) return null
  const parts = [`Searched ${k.searched ?? 0} of ${pluralise(k.total, 'document')}.`]
  if (k.waiting) parts.push(`${k.waiting} ${k.waiting === 1 ? 'is' : 'are'} still being read.`)
  if (k.failed) parts.push(`${k.failed} could not be read.`)
  return parts.join(' ')
}

/** F13: how many documents that matched were not used, because they stay here. */
export function leftOutLine(n: number): string {
  return `${pluralise(n, 'document')} stayed on this computer and ${n === 1 ? 'was' : 'were'} not used.`
}

/** Documents offered under a normal answer: they seem to hold the answer, but were not used. */
export function suggestionsOf(k: NonNullable<Message['knowledge']>): { doc_id: string; name: string }[] {
  return k.kind === 'none' && !k.used ? (k.suggest ?? []) : []
}

/** The sources listed under an answer: none for a list of files (it names them itself), and none
 * when the answer says the documents do not hold it (found in QA: six unrelated sources). */
export function shownSources(k: NonNullable<Message['knowledge']>, sources: Source[]): Source[] {
  return k.kind === 'find' || k.not_found ? [] : sources
}

/** What was read for an answer that says the documents do not hold it, in place of its sources. */
export function notFoundLine(k: NonNullable<Message['knowledge']>, sources: Source[]): string | null {
  if (!k.not_found) return null
  const docs = new Set(sources.map((s) => s.doc_id)).size
  return `Not in your documents: AIOS read ${pluralise(sources.length, 'passage')} from ${pluralise(docs, 'document')}, and none of it answers this.`
}

/** While the answer is written: what was found, before the first word (F3, F4). */
export function KnowledgeProgress({ message }: { message: Message }) {
  const k = message.knowledge
  if (!k || !k.used) return null
  const sources = message.sources ?? []
  // Each step in words, the current one in full colour (F4): searching, reading, writing.
  const writing = message.content.length > 0
  const chosen = k.doc_ids?.length ?? 0
  const steps =
    k.kind === 'chosen'
      ? // Chosen files: nothing is searched, the chosen documents are read (found in testing:
        // "Searched 0 documents").
        [
          { label: `Reading ${pluralise(chosen, 'chosen document')}`, done: writing },
          { label: 'Writing', done: false, now: writing },
        ]
      : k.kind === 'find' || k.kind === 'summarise'
      ? [{ label: `Searched ${pluralise(k.searched ?? 0, 'document')}`, done: true }]
      : [
          { label: `Searched ${pluralise(k.searched ?? 0, 'document')}`, done: true },
          {
            // The summary of one document reads all of it, not chosen passages.
            label: k.summary_of || !sources.length ? 'Reading the whole document' : `Reading ${pluralise(sources.length, 'passage')}`,
            done: writing,
          },
          { label: 'Writing', done: false, now: writing },
        ]
  return (
    <div className="mb-2 max-w-[760px] text-xs leading-4.5 text-ink-soft" role="status">
      <span className="inline-flex flex-wrap items-center gap-1.5">
        <LibraryBig className="size-3.5 text-green" aria-hidden />
        {steps.map((step, i) => {
          const current = 'now' in step ? step.now : !step.done || i === steps.length - 1
          return (
            <span key={step.label} className={cn(current ? 'font-medium text-ink' : 'text-ink-50')}>
              {i > 0 && <span aria-hidden className="mr-1.5 text-ink-50">·</span>}
              {step.label}
            </span>
          )
        })}
      </span>
      {sources.length > 0 && <SourceList sources={sources} className="mt-1.5" />}
    </div>
  )
}

/** "12 Nov 2025" from an ISO date. */
function day(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`)
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

function SourceChip({ source, onRemove }: { source: Source; onRemove?: () => void }) {
  const body = source.text.split('\n').slice(1).join('\n').trim() || source.text
  // A saved conversation or answer names itself, with the day it was saved (v1.1 F21, R16).
  const saved = source.kind === 'Saved result'
  const Icon = saved ? BookmarkCheck : FileText
  const where = saved ? (source.date ? day(source.date) : source.place) : source.place
  return (
    <li className="inline-flex h-6 max-w-full items-center rounded-sm border border-line-soft bg-paper-raised text-2xs leading-none text-ink-soft">
      <Popover>
        <PopoverTrigger asChild>
          <button type="button" className="inline-flex h-full min-w-0 items-center gap-1 px-1.5 hover:text-ink" aria-label={`Source ${source.n}: ${saved ? 'saved result ' : ''}${source.name}, ${where}. Open the passage`}>
            <span className="font-mono font-semibold text-green-dark tabular">{source.n}</span>
            <Icon className={cn('size-3 shrink-0', saved ? 'text-green' : 'text-ink-50')} strokeWidth={1.75} aria-hidden />
            {saved && <span className="shrink-0 text-ink-50">Saved result ·</span>}
            <span className="max-w-56 truncate leading-4">{source.name}</span>
            <span className="shrink-0 text-ink-50">· {where}</span>
            {/* Security levels C6: each source shows its own level; the answer takes the highest. */}
            {source.level && <LevelChip level={source.level as SecurityLevel} size="xs" className="ml-0.5" />}
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="max-h-80 w-[min(480px,calc(100vw-2rem))] overflow-y-auto">
          <div className="label-mono mb-1">
            [{source.n}] {saved ? 'Saved result · ' : ''}
            {source.name} · {source.place}
            {source.date ? ` · ${day(source.date)} (${saved ? 'saved' : (source.date_kind ?? 'date')})` : ''}
          </div>
          {saved && <p className="mb-1 text-2xs text-ink-50">Saved from an earlier conversation into your knowledge. Not a document you added.</p>}
          <p className="whitespace-pre-wrap text-sm leading-5 text-ink">{body}</p>
        </PopoverContent>
      </Popover>
      {onRemove && (
        <button type="button" onClick={onRemove} aria-label={`Ask again without ${source.name}`} className="inline-flex size-5 shrink-0 items-center justify-center rounded-xs text-ink-50 hover:bg-ink-6 hover:text-ink">
          <X className="size-3" strokeWidth={2} aria-hidden />
        </button>
      )}
    </li>
  )
}

function SourceList({ sources, onRemove, className }: { sources: Source[]; onRemove?: (s: Source) => void; className?: string }) {
  return (
    <ul className={cn('flex flex-wrap items-center gap-1.5', className)} aria-label="Sources">
      {sources.map((s) => (
        <SourceChip key={`${s.n}-${s.doc_id}`} source={s} onRemove={onRemove ? () => onRemove(s) : undefined} />
      ))}
    </ul>
  )
}

/** The question this answer was written for. */
function questionOf(message: Message): string | null {
  const list = useStore.getState().messages.filter((m) => m.conversation_id === message.conversation_id)
  const at = list.findIndex((m) => m.id === message.id)
  for (let i = at - 1; i >= 0; i--) if (list[i].role === 'user') return list[i].content
  return null
}

/** The check across many files: progress while it runs, a Stop button, then one list (F11). */
function CheckPanel({ conversationId, check: first }: { conversationId: string; check: KnowledgeCheck }) {
  const [check, setCheck] = useState(first)
  useEffect(() => {
    if (check.status !== 'running') return
    const timer = window.setInterval(async () => {
      const all = await api.checks.list(conversationId)
      const now = all.find((c) => c.id === check.id)
      if (now) setCheck(now)
    }, 2_000)
    return () => window.clearInterval(timer)
  }, [conversationId, check.id, check.status])
  const running = check.status === 'running'
  return (
    <div className="mt-2 max-w-[760px] rounded-lg border border-line-soft bg-paper-raised px-3 py-2.5" role="status">
      <div className="flex items-center gap-2 text-sm">
        <span className="flex-1 text-ink">
          {running
            ? `Checking every matching file: ${check.done} of ${check.total}${check.paused ? '. Paused while an answer is written' : ''}`
            : check.status === 'stopped'
              ? `Stopped after ${check.done} of ${pluralise(check.total, 'file')}. What it found is kept.`
              : `Checked ${pluralise(check.total, 'file')}.`}
        </span>
        {running && (
          <Button
            size="sm"
            variant="ghost"
            onClick={async () => {
              const stopped = await api.checks.stop(conversationId, check.id)
              if (stopped) setCheck(stopped)
            }}
          >
            Stop
          </Button>
        )}
      </div>
      {running && (
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-6" aria-hidden>
          <div className="h-full bg-green transition-[width]" style={{ width: `${check.total ? Math.round((100 * check.done) / check.total) : 0}%` }} />
        </div>
      )}
      {check.findings.length > 0 && <Markdown content={check.result} className="mt-2 text-sm" />}
    </div>
  )
}

/** Under a finished answer from My secure knowledge. */
export function KnowledgeFooter({ message, isLast, generating, onAskAgainWith }: { message: Message; isLast: boolean; generating: boolean; /** Ask the last question again with these documents only (F6). */ onAskAgainWith: (docIds: string[]) => void }) {
  const k = message.knowledge
  const [check, setCheck] = useState<KnowledgeCheck | null>(null)
  useEffect(() => {
    if (!k?.offer_check) return
    let live = true
    void api.checks.list(message.conversation_id).then((all) => {
      const mine = all.filter((c) => c.message_id === message.id).at(-1)
      if (live && mine) setCheck(mine)
    })
    return () => {
      live = false
    }
  }, [k?.offer_check, message.conversation_id, message.id])
  if (!k) return null
  const sources = message.sources ?? []
  const coverage = coverageLine(k)
  const remaining = (s: Source) => [...new Set(sources.filter((x) => x.doc_id !== s.doc_id).map((x) => x.doc_id))]
  const canRemove = isLast && !generating && k.kind === 'answer' && new Set(sources.map((s) => s.doc_id)).size > 1

  return (
    <div className="mt-2 flex max-w-[760px] flex-col gap-1.5">
      {(k.used || !!k.from_answers) && k.level && (
        // Security levels F9: the answer's level, the highest of its sources (R9, R10).
        <div className="flex items-center gap-1.5 text-2xs leading-4 text-ink-50">
          <span>Security level</span>
          <LevelChip level={k.level} size="xs" />
        </div>
      )}
      {shownSources(k, sources).length > 0 && <SourceList sources={sources} onRemove={canRemove ? (s) => onAskAgainWith(remaining(s)) : undefined} />}
      {notFoundLine(k, sources) && <p className="text-xs leading-4.5 text-ink-soft">{notFoundLine(k, sources)}</p>}

      {k.reason === 'nothing_found' && <p className="text-xs leading-4.5 text-ink-soft">Not from your documents: nothing in My secure knowledge matched this question.</p>}

      {isLast && !generating && suggestionsOf(k).length > 0 && (
        // Normal chat, but documents seem to hold the answer (found in QA): asked again from them
        // only when the person says so (B8).
        <div className="flex flex-wrap items-center gap-1.5 text-xs leading-4.5 text-ink-soft">
          <span>This may be in your documents:</span>
          {suggestionsOf(k).map((s) => (
            <Button key={s.doc_id} size="sm" variant="secondary" leading={<FileText className="size-3.5" />} onClick={() => onAskAgainWith([s.doc_id])}>
              Answer from {s.name}
            </Button>
          ))}
        </div>
      )}
      {k.local_only && (
        <div className="flex flex-wrap items-center gap-2 text-xs leading-4.5 text-ink-soft">
          <span>{k.left_out ? `${leftOutLine(k.left_out)} Nothing from them was sent.` : 'Your documents stayed on this computer, so none were sent.'}</span>
          <Button size="sm" variant="ghost" leading={<MonitorSmartphone className="size-3.5" />} onClick={() => void api.conversations.moveBack(message.conversation_id)}>
            Move to this computer
          </Button>
        </div>
      )}

      {k.choices && k.choices.length > 1 && (
        <ChoiceButtons message={message} ids={k.choices} labels={k.choice_labels ?? []} />
      )}

      {k.unsupported && k.unsupported.length > 0 && (
        <p className="text-xs leading-4.5 text-brass-text">
          Check {k.unsupported.length === 1 ? 'this' : 'these'}: {k.unsupported.join(', ')}. AIOS could not find {k.unsupported.length === 1 ? 'it' : 'them'} in the sources.
        </p>
      )}

      {k.figures && k.figures.length > 0 && (
        // Figures across files, side by side with file and date (C7): listed by AIOS, never added up.
        <div className="overflow-x-auto rounded-lg border border-line-soft">
          <table className="w-full text-left text-xs leading-4.5">
            <thead className="bg-paper-raised text-ink-50">
              <tr>
                <th className="px-2.5 py-1.5 font-medium">Source</th>
                <th className="px-2.5 py-1.5 font-medium">Date</th>
                <th className="px-2.5 py-1.5 font-medium">What it says</th>
              </tr>
            </thead>
            <tbody>
              {k.figures.map((f, i) => (
                <tr key={`${f.n}-${i}`} className="border-t border-line-soft text-ink">
                  <td className="px-2.5 py-1.5 align-top">
                    <span className="font-mono text-green-dark">{f.n}</span> {f.name} · {f.place}
                  </td>
                  <td className="whitespace-nowrap px-2.5 py-1.5 align-top tabular text-ink-soft">{f.date ? day(f.date) : ''}</td>
                  <td className="px-2.5 py-1.5 align-top">{f.line}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-line-soft px-2.5 py-1.5 text-2xs leading-4 text-ink-50">Figures are shown side by side, each with its file and date. AIOS does not add them up.</p>
        </div>
      )}

      {k.linked && !!k.left_out && <p className="text-xs leading-4.5 text-ink-soft">{leftOutLine(k.left_out)}</p>}

      {coverage && (k.used || k.reason) && <p className="text-2xs leading-4 text-ink-50 tabular">{coverage}</p>}

      {k.here && <p className="text-xs leading-4.5 text-ink-soft">Answered on this computer. Nothing was sent.</p>}

      {/* One another AI model wrote after such an answer read only what was allowed to go there. One
          a linked model wrote from documents came from parts that were allowed to leave (C17). One AIOS wrote
          about the library holds file names, which never leave (R6). */}
      {(k.used || (!!k.from_answers && message.provider === 'local')) && !k.linked && !k.here && <SendAlong message={message} added={!!k.added} />}

      {k.offer_check && !check && isLast && (
        <div className="flex flex-wrap items-center gap-2 text-xs leading-4.5 text-ink-soft">
          <span>This answer used the best passages. AIOS can check every matching file ({pluralise(k.offer_check.files, 'file')}) in the background.</span>
          <Button
            size="sm"
            variant="secondary"
            disabled={generating}
            onClick={async () => {
              const started = await api.checks.start(message.conversation_id, message.id)
              if (started) setCheck(started)
            }}
          >
            Check every matching file
          </Button>
        </div>
      )}
      {check && <CheckPanel conversationId={message.conversation_id} check={check} />}
    </div>
  )
}

/**
 * What an answer from documents shows once the conversation is on another model (Security levels
 * F10, R11). An answer with a level is offered only when the backend says its level allows that
 * model. Without that word it stays (fails closed), and so does an answer sent before one of its
 * sources was raised (R10, T8).
 */
export function sendAlongOf(k: NonNullable<Message['knowledge']>, added: boolean): { kind: 'stays'; line: string } | { kind: 'choice'; added: boolean } {
  if (k.level && k.may_add !== true) {
    // Its level alone would let it go: the project or the organisation keeps it here.
    const held = k.level === 'restricted' || k.level === 'general_release'
    return { kind: 'stays', line: held ? 'This answer stays on this computer: the project is Sensitive, or your organisation keeps documents here.' : LEVEL_LINES.stays(k.level) }
  }
  return { kind: 'choice', added }
}

/**
 * An answer written from documents stays on this computer when the conversation moves to another
 * AI model, unless the person adds it (whole-library spec R3). Shown only after such a move.
 */
function SendAlong({ message, added }: { message: Message; added: boolean }) {
  const provider = useStore((s) => s.conversations.find((c) => c.id === message.conversation_id)?.current_provider)
  if (!provider || provider === 'local' || !message.knowledge) return null
  const along = sendAlongOf(message.knowledge, added)
  if (along.kind === 'stays') return <p className="text-xs leading-4.5 text-ink-soft">{along.line}</p>
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs leading-4.5 text-ink-soft">
      <span>{added ? 'This answer is sent to the AI model this conversation now uses.' : message.knowledge.used ? 'This answer came from your documents, so it stays on this computer.' : 'This answer may repeat one that came from your documents, so it stays on this computer.'}</span>
      <Button size="sm" variant="ghost" onClick={() => void api.checks.addAnswer(message.conversation_id, message.id, !added)}>
        {added ? 'Keep it on this computer' : 'Send this answer too'}
      </Button>
    </div>
  )
}

/** Two files fit the name: one button each; the question is asked again with that file (F9). */
function ChoiceButtons({ message, ids, labels }: { message: Message; ids: string[]; labels: string[] }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {ids.map((id, i) => {
        const name = labels[i] ?? `File ${i + 1}`
        return (
          <Button
            key={id}
            size="sm"
            variant="secondary"
            onClick={() => {
              const question = questionOf(message)
              if (question) void api.conversations.send(message.conversation_id, question, [id], false, 'chosen')
            }}
          >
            {name}
          </Button>
        )
      })}
    </div>
  )
}
