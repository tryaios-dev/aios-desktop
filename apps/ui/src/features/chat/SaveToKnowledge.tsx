import { useEffect, useState } from 'react'
import { BookmarkCheck, BookmarkPlus, FileText, Globe, MonitorSmartphone } from 'lucide-react'
import type { SavedDraft, SavedSummary } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { messageFor } from '@/bridge/live'
import { formatDate, pluralise } from '@/lib/format'
import type { Conversation, Message } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Callout, Spinner } from '@/components/ui/feedback'
import { Checkbox, Field, Input } from '@/components/ui/fields'
import { Dialog, Tooltip } from '@/components/ui/overlays'
import { SavedResultDialog } from '@/features/knowledge/SavedResultDialog'
import { LevelChip, LEVEL_META } from '@/components/ui/chips'

/**
 * Save to my knowledge (My secure knowledge v1.1, sections 07 to 12). The window shows what would be
 * saved: the summary the AI on this computer wrote, the answers that can be kept in full and the
 * sources, each with a tick. Nothing is stored until Save (R14).
 */

const FIELDS: Array<{ key: keyof SavedSummary; label: string; hint: string }> = [
  { key: 'asked', label: 'Asked', hint: 'What you wanted to know or do' },
  { key: 'concluded', label: 'Concluded', hint: 'What the conversation found out' },
  { key: 'decided', label: 'Decided', hint: 'What you decided' },
  { key: 'still_open', label: 'Still open', hint: 'What is still open' },
]
const EMPTY: SavedSummary = { asked: '', concluded: '', decided: '', still_open: '' }

const textareaClass =
  'w-full resize-y rounded-md border border-line-control bg-white px-3 py-2 text-sm leading-5 text-ink placeholder:text-ink-50 transition-[border-color,box-shadow] duration-(--duration-micro) hover:border-line-strong focus:border-green focus:outline-none focus:ring-2 focus:ring-green/20'

/** The button in a conversation's title row (F13, F22). */
export function SaveConversationButton({ conversation, messages }: { conversation: Conversation; messages: Message[] }) {
  const [open, setOpen] = useState(false)
  const [show, setShow] = useState(false)
  const answered = messages.some((m) => m.role === 'assistant' && m.status === 'complete' && m.content.trim())
  if (!answered && !conversation.saved) return null
  const saved = conversation.saved
  // F22: saved and up to date opens the saved result; with newer messages it offers Update.
  const click = () => (saved && saved.newer === 0 ? setShow(true) : setOpen(true))
  const label = !saved ? 'Save to my knowledge' : saved.newer > 0 ? `Saved · ${pluralise(saved.newer, 'newer message')}` : `Saved to my knowledge · ${formatDate(saved.at)}`
  const tip = !saved
    ? 'Keep the result of this conversation in My secure knowledge, so AIOS can use it later.'
    : saved.newer > 0
      ? 'Messages came after the save. Open it to update the saved result.'
      : 'Open the saved result in My secure knowledge.'
  return (
    <>
      <Tooltip content={tip} side="bottom">
        <button
          type="button"
          onClick={click}
          className="inline-flex h-6 items-center gap-1 rounded-sm px-1.5 text-2xs text-ink-50 transition-colors duration-(--duration-micro) hover:bg-ink-6 hover:text-ink"
        >
          {saved ? <BookmarkCheck className="size-3.5 text-green" aria-hidden /> : <BookmarkPlus className="size-3.5" aria-hidden />}
          {label}
        </button>
      </Tooltip>
      <SaveDialog open={open} onOpenChange={setOpen} conversationId={conversation.id} />
      {saved && <SavedResultDialog docId={saved.doc_id} open={show} onOpenChange={setShow} onSaveAgain={() => setOpen(true)} />}
    </>
  )
}

/** The button beside Copy under an answer: save that one answer with its question (F19). */
export function SaveAnswerButton({ message, compact }: { message: Message; compact?: boolean }) {
  const [open, setOpen] = useState(false)
  const [show, setShow] = useState(false)
  const saved = Boolean(message.saved_doc_id)
  // Once saved, the button reads Saved and opens the saved result (F13).
  const click = () => (saved ? setShow(true) : setOpen(true))
  const label = saved ? 'Saved' : 'Save to my knowledge'
  const icon = saved ? <BookmarkCheck className="size-3.5 text-green" /> : <BookmarkPlus className="size-3.5" />
  return (
    <>
      <Tooltip content={saved ? 'This answer is in My secure knowledge. Open the saved result.' : 'Keeps this answer in full, with its question and its sources.'}>
        {compact ? (
          <button type="button" aria-label={label} onClick={click} className="inline-flex size-7 items-center justify-center rounded-sm text-ink-50 transition-colors duration-(--duration-micro) hover:bg-ink-6 hover:text-ink">
            {icon}
          </button>
        ) : (
          <Button size="sm" variant="ghost" leading={icon} onClick={click}>
            {label}
          </Button>
        )}
      </Tooltip>
      <SaveDialog open={open} onOpenChange={setOpen} conversationId={message.conversation_id} messageId={message.id} />
      {message.saved_doc_id && <SavedResultDialog docId={message.saved_doc_id} open={show} onOpenChange={setShow} onSaveAgain={() => setOpen(true)} />}
    </>
  )
}

/** Why the summary is as it is (F14, C13, C15). */
function SummaryState({ draft, onRetry }: { draft: SavedDraft; onRetry: () => void }) {
  switch (draft.summary_state) {
    case 'no_result':
      return (
        <Callout tone="neutral" compact title="No clear result">
          This conversation did not reach a result, so AIOS wrote no summary. Write one yourself, or keep answers in full.
        </Callout>
      )
    case 'no_local_ai':
      return (
        <Callout tone="neutral" compact title="No AI on this computer">
          The summary is written only by an AI model on this computer, and none is installed. Write it yourself, or keep answers in full.
        </Callout>
      )
    case 'busy':
      return (
        <Callout tone="neutral" compact title="The AI is answering" action={<Button size="sm" variant="secondary" onClick={onRetry}>Try again</Button>}>
          The AI on this computer is writing an answer. The summary waits and starts by itself when it has finished. You can also write it yourself.
        </Callout>
      )
    case 'failed':
      return (
        <Callout tone="neutral" compact title="The summary could not be written" action={<Button size="sm" variant="secondary" onClick={onRetry}>Try again</Button>}>
          Write it yourself, or try again.
        </Callout>
      )
    case 'kept':
      return <p className="text-2xs leading-4 text-ink-50">The summary you saved before. No messages came after it.</p>
    default:
      return null
  }
}

export function SaveDialog({ open, onOpenChange, conversationId, messageId }: { open: boolean; onOpenChange: (open: boolean) => void; conversationId: string; messageId?: string }) {
  const [draft, setDraft] = useState<SavedDraft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [summary, setSummary] = useState<SavedSummary>(EMPTY)
  const [keep, setKeep] = useState<Set<string>>(new Set())
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!open) return
    let live = true
    setDraft(null)
    setError(null)
    api.knowledge
      .savedDraft(conversationId, messageId)
      .then((d) => {
        if (!live) return
        setDraft(d)
        setTitle(d.title)
        setSummary(d.summary ?? EMPTY)
        setKeep(new Set(d.answers.filter((a) => a.kept).map((a) => a.message_id)))
        setTicked(new Set(d.sources.filter((s) => s.ticked !== false).map((s) => s.key)))
      })
      .catch((err: unknown) => {
        if (live) setError(messageFor(err))
      })
    return () => {
      live = false
    }
  }, [open, conversationId, messageId, attempt])

  // C15: while the local AI is answering, the summary waits and is asked again by itself.
  useEffect(() => {
    if (!open || draft?.summary_state !== 'busy') return
    const t = setTimeout(() => setAttempt((n) => n + 1), 4000)
    return () => clearTimeout(t)
  }, [open, draft?.summary_state])

  const isAnswer = draft?.kind === 'answer'
  const written = draft?.summary ?? null
  const edited = !written || FIELDS.some(({ key }) => summary[key].trim() !== written[key].trim())
  const hasSummary = !isAnswer && FIELDS.some(({ key }) => summary[key].trim())
  const canSave = Boolean(draft) && title.trim().length > 0 && (hasSummary || keep.size > 0) && !saving
  const update = Boolean(draft?.saved)

  const toggle = (set: Set<string>, key: string, on: boolean) => {
    const next = new Set(set)
    if (on) next.add(key)
    else next.delete(key)
    return next
  }

  const submit = async () => {
    if (!draft || !canSave) return
    setSaving(true)
    const out = await api.knowledge.save({
      conversation_id: conversationId,
      message_id: messageId ?? null,
      title: title.trim().slice(0, 200),
      summary: isAnswer || !hasSummary ? null : summary,
      summary_edited: !isAnswer && hasSummary && edited,
      // AIOS wrote it (edits are counted apart); the earlier save's author stays with it; else the person wrote it.
      summary_by: isAnswer || !hasSummary ? null : draft.summary_state === 'written' ? 'aios' : draft.summary_state === 'kept' ? null : 'person',
      keep: [...keep],
      sources: [...ticked],
    })
    setSaving(false)
    if (out) onOpenChange(false)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="lg"
      eyebrow="My secure knowledge"
      title={update ? 'Update the saved result' : messageId ? 'Save this answer to my knowledge' : 'Save this conversation to my knowledge'}
      description={
        update && draft?.saved
          ? `Saved ${formatDate(draft.saved.at)}${draft.saved.newer > 0 ? `. ${pluralise(draft.saved.newer, 'message')} came after it.` : '.'} Update replaces what was saved.`
          : 'Check what AIOS keeps. Nothing is saved until you press Save.'
      }
      footer={
        <div className="flex w-full items-center gap-2">
          <span className="mr-auto inline-flex items-center gap-1.5 text-2xs text-ink-50">
            <MonitorSmartphone className="size-3.5 text-green" aria-hidden />
            Written on this computer. Nothing was sent.
          </span>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" onClick={() => void submit()} disabled={!canSave} loading={saving}>
            {update ? 'Update' : 'Save'}
          </Button>
        </div>
      }
    >
      {error ? (
        <Callout tone="deny" compact title="The save window could not open" action={<Button size="sm" variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Try again</Button>}>
          {error}
        </Callout>
      ) : !draft ? (
        <div className="flex items-center gap-2.5 py-8 text-sm text-ink-soft" role="status">
          <Spinner label="Writing the summary" />
          {messageId ? 'Getting the answer ready…' : 'The AI on this computer is writing the summary. Long conversations take a moment.'}
        </div>
      ) : (
        <div className="flex max-h-[62vh] flex-col gap-4 overflow-y-auto pr-1">
          <Field label="Title" htmlFor="saved-title">
            <Input id="saved-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </Field>

          {draft.level && (
            // Security levels C13, F11: the level the saved result gets, said before it is saved.
            <p className="flex flex-wrap items-center gap-1.5 text-xs leading-4.5 text-ink-soft">
              <span>Saved as</span>
              <LevelChip level={draft.level} size="xs" />
              <span className="text-ink-50">{LEVEL_META[draft.level].words} It keeps the highest level of what it came from.</span>
            </p>
          )}

          {!isAnswer && (
            <section className="flex flex-col gap-2" aria-label="Summary">
              <div className="flex items-baseline justify-between gap-2">
                <span className="label-mono">Summary</span>
                {draft.summary_state === 'written' && <span className="text-2xs text-ink-50">{edited ? 'Written by AIOS, changed by you' : 'Written by AIOS on this computer. Check it before you save.'}</span>}
              </div>
              <SummaryState draft={draft} onRetry={() => setAttempt((n) => n + 1)} />
              {draft.flagged.length > 0 && (
                <Callout tone="caution" compact title="Check these">
                  They are not in the conversation: {draft.flagged.join(', ')}. Change or remove them if they are wrong.
                </Callout>
              )}
              {FIELDS.map(({ key, label, hint }) => (
                <Field key={key} label={label} htmlFor={`saved-${key}`}>
                  <textarea id={`saved-${key}`} rows={key === 'concluded' ? 3 : 2} maxLength={4000} className={textareaClass} placeholder={hint} value={summary[key]} onChange={(e) => setSummary({ ...summary, [key]: e.target.value })} />
                </Field>
              ))}
            </section>
          )}

          {draft.answers.length > 0 && (
            <section className="flex flex-col gap-1.5" aria-label="Answers">
              <span className="label-mono">{isAnswer ? 'The answer' : 'Keep answers in full'}</span>
              {!isAnswer && <p className="text-2xs leading-4 text-ink-50">A ticked answer is saved word for word, with its question.</p>}
              <ul className="flex flex-col gap-1">
                {draft.answers.map((a) => (
                  <li key={a.message_id} className="flex items-start gap-2 rounded-md border border-line-soft px-2.5 py-2">
                    <Checkbox id={`keep-${a.message_id}`} className="mt-0.5" checked={keep.has(a.message_id)} onCheckedChange={(v) => setKeep(toggle(keep, a.message_id, v === true))} />
                    <label htmlFor={`keep-${a.message_id}`} className="min-w-0 flex-1 cursor-pointer">
                      <span className="block truncate text-sm font-medium text-ink">{a.question || 'Answer'}</span>
                      <span className="line-clamp-2 text-xs leading-4 text-ink-soft">{a.answer}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="flex flex-col gap-1.5" aria-label="Sources">
            <span className="label-mono">Sources</span>
            {draft.sources.length === 0 ? (
              <p className="text-2xs leading-4 text-ink-50">{isAnswer ? 'This answer used no documents or web pages.' : 'The answers used no documents or web pages.'}</p>
            ) : (
              <>
                <p className="text-2xs leading-4 text-ink-50">Documents are linked, not copied. Web pages are kept as a link only: to keep a page itself, save it from the browser and add it to My secure knowledge.</p>
                <ul className="flex flex-col gap-1">
                  {draft.sources.map((s) => (
                    <li key={s.key} className="flex items-start gap-2 px-0.5 py-1">
                      <Checkbox id={`src-${s.key}`} className="mt-0.5" checked={ticked.has(s.key)} onCheckedChange={(v) => setTicked(toggle(ticked, s.key, v === true))} />
                      <label htmlFor={`src-${s.key}`} className="flex min-w-0 flex-1 cursor-pointer items-start gap-1.5">
                        {s.kind === 'web' ? <Globe className="mt-0.5 size-3.5 shrink-0 text-ink-50" aria-hidden /> : <FileText className="mt-0.5 size-3.5 shrink-0 text-ink-50" aria-hidden />}
                        <span className="min-w-0">
                          <span className="block truncate text-sm text-ink">{s.name}</span>
                          <span className="block truncate text-2xs text-ink-50">
                            {s.kind === 'web'
                              ? [s.url, s.date ? formatDate(s.date) : null, s.words ? `searched “${s.words}”` : null, 'Link only'].filter(Boolean).join(' · ')
                              : [(s.places ?? []).map((p) => (p === 'overview' ? "the document's summary" : p)).join(', ') || 'My secure knowledge', s.passages ? pluralise(s.passages, 'passage') : null].filter(Boolean).join(' · ')}
                          </span>
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        </div>
      )}
    </Dialog>
  )
}
