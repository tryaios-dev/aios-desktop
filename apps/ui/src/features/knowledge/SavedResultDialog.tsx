import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { FileText, Globe, MessageSquareText, Pencil } from 'lucide-react'
import type { SavedResult, SavedSummary } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { formatDate, pluralise } from '@/lib/format'
import { Button } from '@/components/ui/button'
import { Callout, Spinner } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/fields'
import { Dialog } from '@/components/ui/overlays'

const FIELDS: Array<{ key: keyof SavedSummary; label: string }> = [
  { key: 'asked', label: 'Asked' },
  { key: 'concluded', label: 'Concluded' },
  { key: 'decided', label: 'Decided' },
  { key: 'still_open', label: 'Still open' },
]
const EMPTY: SavedSummary = { asked: '', concluded: '', decided: '', still_open: '' }

const textareaClass =
  'w-full resize-y rounded-md border border-line-control bg-white px-3 py-2 text-sm leading-5 text-ink placeholder:text-ink-50 transition-[border-color,box-shadow] duration-(--duration-micro) hover:border-line-strong focus:border-green focus:outline-none focus:ring-2 focus:ring-green/20'

/** Who wrote the summary, in words (R16). */
function byline(r: SavedResult): string {
  if (r.summary_by === 'aios') return r.edited ? 'Summary written by AIOS on this computer, changed by you' : 'Summary written by AIOS on this computer'
  if (r.summary_by === 'person') return 'Summary written by you'
  return r.kind === 'answer' ? 'An answer kept in full' : 'No summary'
}

/**
 * A saved result in the library (v1.1 B14, F24): where it came from, the summary (editable), the
 * answers kept in full and its sources. The link back goes when the conversation is deleted (C18);
 * a document removed later shows as removed (C16).
 */
export function SavedResultDialog({ docId, open, onOpenChange, onSaveAgain }: { docId: string; open: boolean; onOpenChange: (open: boolean) => void; /** F23: open the save window with this save, to Update it. */ onSaveAgain?: () => void }) {
  const navigate = useNavigate()
  const [result, setResult] = useState<SavedResult | null | undefined>(undefined)
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState('')
  const [summary, setSummary] = useState<SavedSummary>(EMPTY)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    let live = true
    setResult(undefined)
    setEditing(false)
    void api.knowledge.saved(docId).then((r) => {
      if (!live) return
      setResult(r)
      if (r) {
        setTitle(r.title)
        setSummary(r.summary ?? EMPTY)
      }
    })
    return () => {
      live = false
    }
  }, [open, docId])

  const save = async () => {
    if (!result) return
    setBusy(true)
    const out = await api.knowledge.editSaved(result.doc_id, { title: title.trim() || result.title, ...(result.kind === 'conversation' ? { summary } : {}) })
    setBusy(false)
    if (out) {
      setResult(out)
      setEditing(false)
    }
  }

  const goBack = () => {
    if (!result?.conversation_id || !result.project_id) return
    onOpenChange(false)
    navigate(`/projects/${result.project_id}/c/${result.conversation_id}${result.message_id ? `?m=${result.message_id}` : ''}`)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="lg"
      eyebrow="Saved result"
      title={result?.title ?? 'Saved result'}
      description={
        result
          ? [result.kind === 'answer' ? 'An answer' : 'A conversation', `saved ${formatDate(result.updated_at)}`, result.project_name || null].filter(Boolean).join(' · ')
          : undefined
      }
      footer={
        editing ? (
          <>
            <Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} disabled={!title.trim()} onClick={() => void save()}>Save changes</Button>
          </>
        ) : (
          <>
            {result && !result.conversation_deleted && (
              <Button variant="ghost" leading={<MessageSquareText className="size-3.5" />} onClick={goBack}>
                {result.kind === 'answer' ? 'Open the answer' : 'Open the conversation'}
              </Button>
            )}
            {result && onSaveAgain && !result.conversation_deleted && (
              <Button
                variant="ghost"
                onClick={() => {
                  onOpenChange(false)
                  onSaveAgain()
                }}
              >
                Save again
              </Button>
            )}
            {result && (
              <Button variant="secondary" leading={<Pencil className="size-3.5" />} onClick={() => setEditing(true)}>
                Edit
              </Button>
            )}
            <Button variant="primary" onClick={() => onOpenChange(false)}>Done</Button>
          </>
        )
      }
    >
      {result === undefined ? (
        <div className="flex items-center gap-2.5 py-6 text-sm text-ink-soft" role="status">
          <Spinner /> Opening the saved result…
        </div>
      ) : result === null ? (
        <Callout tone="neutral" compact>This saved result is no longer in My secure knowledge.</Callout>
      ) : (
        <div className="flex max-h-[62vh] flex-col gap-4 overflow-y-auto pr-1">
          {result.conversation_deleted && (
            <Callout tone="neutral" compact>
              The conversation “{result.conversation_title}” was deleted. The saved result stays.
            </Callout>
          )}
          {editing && (
            <Field label="Title" htmlFor="saved-edit-title">
              <Input id="saved-edit-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
            </Field>
          )}

          {result.kind === 'conversation' && (
            <section className="flex flex-col gap-2" aria-label="Summary">
              <div className="flex items-baseline justify-between gap-2">
                <span className="label-mono">Summary</span>
                <span className="text-2xs text-ink-50">
                  {byline(result)} · covers {pluralise(result.covers, 'message')}
                </span>
              </div>
              {editing ? (
                FIELDS.map(({ key, label }) => (
                  <Field key={key} label={label} htmlFor={`saved-edit-${key}`}>
                    <textarea id={`saved-edit-${key}`} rows={key === 'concluded' ? 3 : 2} maxLength={4000} className={textareaClass} value={summary[key]} onChange={(e) => setSummary({ ...summary, [key]: e.target.value })} />
                  </Field>
                ))
              ) : result.summary ? (
                <dl className="flex flex-col gap-2">
                  {FIELDS.filter(({ key }) => result.summary?.[key]).map(({ key, label }) => (
                    <div key={key}>
                      <dt className="text-xs font-medium text-ink-50">{label}</dt>
                      <dd className="whitespace-pre-wrap text-sm leading-5 text-ink">{result.summary?.[key]}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-sm text-ink-50">No summary was saved. Edit to write one.</p>
              )}
            </section>
          )}

          {result.answers.length > 0 && (
            <section className="flex flex-col gap-2" aria-label="Answers kept in full">
              <span className="label-mono">{result.kind === 'answer' ? 'The answer' : `Kept in full · ${result.answers.length}`}</span>
              {result.answers.map((a) => (
                <div key={a.message_id} className="rounded-md border border-line-soft px-3 py-2">
                  <p className="text-sm font-medium text-ink">{a.question || 'Answer'}</p>
                  <p className="mt-1 whitespace-pre-wrap text-sm leading-5 text-ink-soft">{a.answer}</p>
                </div>
              ))}
            </section>
          )}

          <section className="flex flex-col gap-1.5" aria-label="Sources">
            <span className="label-mono">Sources</span>
            {result.sources.length === 0 ? (
              <p className="text-2xs text-ink-50">This saved result has no sources.</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {result.sources.some((s) => s.kind === 'web') && (
                  <li className="text-2xs leading-4 text-ink-50">Web pages are kept as a link only. To keep a page itself, save it from the browser and add it to My secure knowledge.</li>
                )}
                {result.sources.map((s) => (
                  <li key={s.key} className="flex items-start gap-1.5 text-sm">
                    {s.kind === 'web' ? <Globe className="mt-0.5 size-3.5 shrink-0 text-ink-50" aria-hidden /> : <FileText className="mt-0.5 size-3.5 shrink-0 text-ink-50" aria-hidden />}
                    <span className="min-w-0">
                      <span className={s.removed ? 'text-ink-50 line-through' : 'text-ink'}>{s.name}</span>
                      <span className="block truncate text-2xs text-ink-50">
                        {s.removed
                          ? 'Removed from your knowledge'
                          : s.kind === 'web'
                            ? [s.url, s.date ? formatDate(s.date) : null, 'Link only'].filter(Boolean).join(' · ')
                            : (s.places ?? []).map((p) => (p === 'overview' ? "the document's summary" : p)).join(', ') || (s.passages ? pluralise(s.passages, 'passage') : '')}
                      </span>
                      {s.newer_version && !s.removed && <span className="block text-2xs text-brass-text">A newer version is in your knowledge: {s.newer_version}</span>}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </Dialog>
  )
}
