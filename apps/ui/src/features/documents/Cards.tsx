import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { ArrowDown, ArrowUp, Check, ChevronDown, CircleCheck, CircleDashed, Cloud, Download, FileText, GripVertical, History, Info, LibraryBig, ListOrdered, Loader2, MonitorSmartphone, MoreHorizontal, PanelRightClose, PanelRightOpen, PenLine, Play, Plus, Search, ShieldCheck, Trash2, TriangleAlert } from 'lucide-react'
import type { DocumentChanged, DocumentEstimate, WrittenDocument } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { cn } from '@/lib/cn'
import { formatTime, pluralise } from '@/lib/format'
import { useStore } from '@/lib/store'
import { useExtras } from '@/lib/extras'
import { api } from '@/lib/api'
import { resourceForModel, type Conversation, type Message } from '@/lib/types'
import { modelLabelById } from '@/lib/words'
import { formatCost } from '@/data/resources'
import { Badge, LevelChip, ProviderBadge } from '@/components/ui/chips'
import { Button, IconButton } from '@/components/ui/button'
import { Callout, Progress } from '@/components/ui/feedback'
import { ConfirmDialog, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger, Popover, PopoverContent, PopoverTrigger } from '@/components/ui/overlays'
import { FileIcon } from './Menus'
import { saveCopy } from './saving'
import { FILE_WORDS, deleteDocument, planDocument, updatePlan, useBeingWritten, useDocuments, writeDocument, type DocumentNotice } from './store'

/* ------------------------------------------------------------------ words */

const RTL = /^(ur|ar|fa|he)/
const isRtl = (language: string | null | undefined) => !!language && RTL.test(language)
const part = (doc: Pick<WrittenDocument, 'kind'>) => (doc.kind === 'presentation' ? 'slide' : 'section')
const Part = (doc: Pick<WrittenDocument, 'kind'>) => (doc.kind === 'presentation' ? 'Slide' : 'Section')
const kindWords = (doc: Pick<WrittenDocument, 'kind' | 'file_type'>) => (doc.kind === 'presentation' ? 'Presentation' : FILE_WORDS[doc.file_type] ?? 'Word document')
const pagesAbout = (doc: WrittenDocument) => Math.max(1, doc.pages || Math.round(doc.sections * 0.8))

/** What a version changed, in a sentence (F11, design 13 and 14). */
export function changedWords(doc: Pick<WrittenDocument, 'kind'>, changed: DocumentChanged | null | undefined): string {
  if (!changed) return 'The first version, from the plan.'
  const one = changed.sections.length === 1 ? changed.sections[0] : null
  const name = one ? `${Part(doc)} ${one.number}, ${one.title},` : `${pluralise(changed.sections.length, part(doc))}`
  if (changed.op === 'all') return 'Written again in full.'
  if (changed.op === 'add') return `${name} added.`
  if (changed.op === 'remove') return `${name} taken out.`
  return `${name} written again.`
}

/** The model that wrote it, by the name the person knows it by ("Claude"). */
function useWriterName(doc: Pick<WrittenDocument, 'provider' | 'model_id'> | undefined): string | null {
  return useExtras((s) => {
    if (!doc || doc.provider !== 'resource') return null
    const r = resourceForModel(s.linkedResources, doc.model_id ?? null)
    return r?.name ?? 'The linked AI model'
  })
}

/** "Written from 2 library documents, read in full · 1 picture left out" (F13, design 8). */
function writtenFrom(doc: WrittenDocument, writer: string | null): string {
  const l = doc.left_out
  // A workbook lists its documents on its Sources sheet (design 17).
  if (doc.file_type === 'xlsx' && !writer && !doc.from_document && l.library_documents > 0)
    return ['Written from this conversation', `${pluralise(l.library_documents, 'library document')} in the sources`, l.pictures > 0 && `${pluralise(l.pictures, 'picture')} left out`].filter(Boolean).join(' · ')
  const from = [
    writer && `Written by ${writer}${l.details_hidden > 0 ? ` with ${pluralise(l.details_hidden, 'detail')} hidden` : ''}`,
    doc.from_document && `${writer ? 'from' : 'Written from'} the report and this conversation`,
    !writer && !doc.from_document && l.library_documents > 0 && `Written from ${pluralise(l.library_documents, 'library document')}${l.library_read_in_full ? ', read in full' : ''}`,
    !writer && !doc.from_document && l.library_documents === 0 && 'Written from this conversation',
    l.web_pages > 0 && `${pluralise(l.web_pages, 'web page')}`,
  ].filter(Boolean)
  const left = [
    l.pictures > 0 && `${pluralise(l.pictures, 'picture')} left out`,
    l.tables_too_wide > 0 && `${pluralise(l.tables_too_wide, 'wide table')} on ${l.tables_too_wide === 1 ? 'a page' : 'pages'} of ${l.tables_too_wide === 1 ? 'its' : 'their'} own`,
  ].filter(Boolean)
  return [...from, ...(left.length ? left : writer || doc.from_document ? ['nothing left out'] : [])].join(' · ')
}

/* ------------------------------------------------------------------ frame */

function CardFrame({ children, className, clip = true }: { children: React.ReactNode; className?: string; clip?: boolean }) {
  return <div className={cn('mt-1 w-full max-w-[600px] rounded-xl border border-line bg-white shadow-card', clip && 'overflow-hidden', className)}>{children}</div>
}

export function KindTile({ type, small }: { type: WrittenDocument['file_type'] | 'presentation'; small?: boolean }) {
  return (
    <span className={cn('flex shrink-0 items-center justify-center rounded-lg border border-green/20 bg-green-wash text-green', small ? 'size-9' : 'size-10')}>
      <FileIcon type={type} className={small ? 'size-4' : 'size-5'} />
    </span>
  )
}

/** Right to left for the document's own words (design 32); the card's own words stay as they are. */
const RTL_CLASS = 'doc-rtl'
const rtlDir = (rtl: boolean) => (rtl ? 'rtl' : undefined)

function Head({ label, doc, title, meta }: { label: string; doc: WrittenDocument; title: React.ReactNode; meta?: React.ReactNode }) {
  const type = doc.kind === 'presentation' ? 'presentation' : doc.file_type
  const rtl = isRtl(doc.language)
  return (
    <div className="flex items-start gap-3 px-4 pb-3 pt-3.5">
      <KindTile type={type} small />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="label-mono">{label}</span>
          <Badge tone="neutral" icon={<FileIcon type={type} />}>
            {kindWords(doc)}
          </Badge>
        </div>
        {typeof title === 'string' ? (
          <div dir={rtlDir(rtl)} className={cn('mt-1 text-md font-semibold leading-6 text-ink', rtl && RTL_CLASS)}>
            {title}
          </div>
        ) : (
          title
        )}
        {meta && <div className="text-xs leading-4.5 text-ink-50">{meta}</div>}
      </div>
    </div>
  )
}

const FOOT_NOTE = 'ms-auto text-xs leading-4.5 text-ink-50'

/* ------------------------------------------------------------------ the plan (F4) */

export function PlanCard({ doc, message }: { doc: WrittenDocument; message?: Message }) {
  const editing = useDocuments((s) => !!s.editing[doc.id])
  if (editing) return <PlanEditor doc={doc} />
  return <PlanView doc={doc} message={message} />
}

function PlanView({ doc, message }: { doc: WrittenDocument; message?: Message }) {
  const setEditing = useDocuments((s) => s.setEditing)
  const busy = useDocuments((s) => !!s.running[doc.conversation_id])
  const writer = useWriterName(doc)
  const slides = doc.kind === 'presentation'
  const rtl = isRtl(doc.language)
  const names = useMemo(() => [...new Set([...(doc.plan_library_names ?? []), ...(message?.sources ?? []).map((s) => s.name)].map((n) => n.replace(/\.[a-z0-9]+$/i, '')))], [doc.plan_library_names, message?.sources])
  const library = doc.plan_library_documents ?? doc.left_out.library_documents
  const meta = slides
    ? `${pluralise(doc.plan.length, 'slide')} · 16:9 · with speaker notes`
    : [pluralise(doc.plan.length, 'section'), `about ${pluralise(Math.max(1, Math.round(doc.plan.length * 0.8)), 'page')}`, doc.audience && `for ${doc.audience.replace(/^for\s+/i, '')}`].filter(Boolean).join(' · ')
  // R4: on a linked model, the plan's own figure before anything is written.
  const [estimate, setEstimate] = useState<DocumentEstimate | null>(null)
  const allowedHigh = useDocuments((s) => s.allowed[doc.id]?.costHigh ?? null)
  useEffect(() => {
    if (doc.provider !== 'resource') return
    let live = true
    bridge()
      .documents.estimate(doc.conversation_id, doc.kind, doc.plan.length)
      .then((e) => live && setEstimate(e))
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [doc.provider, doc.conversation_id, doc.kind, doc.plan.length])

  return (
    <CardFrame>
      <Head label="Plan" doc={doc} title={doc.title} meta={meta} />
      <ol dir={rtlDir(rtl)} className={cn('border-t border-line-soft px-4 py-1.5', rtl && RTL_CLASS)}>
        {doc.plan.map((item, i) => (
          <li key={i} className="flex gap-2.5 py-1.5">
            <span className="w-5 shrink-0 pt-px font-mono text-xs leading-5 text-ink-50 tabular">{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium leading-5 text-ink">{item.title}</span>
              {item.note && <span className="block text-xs leading-4.5 text-ink-50">{item.note}</span>}
            </span>
          </li>
        ))}
      </ol>
      {doc.from_document ? (
        <div className="flex items-start gap-2 border-t border-line-soft bg-paper-raised px-4 py-2.5 text-xs leading-4.5 text-ink-soft">
          <FileText className="mt-0.5 size-3.5 shrink-0 text-green" aria-hidden />
          <span>
            Written from the report <span className="font-medium text-ink">{doc.from_document.title}</span>, version {doc.from_document.version}, and this conversation.
          </span>
        </div>
      ) : (
        library > 0 && (
          <div className="flex items-start gap-2 border-t border-line-soft bg-paper-raised px-4 py-2.5 text-xs leading-4.5 text-ink-soft">
            <LibraryBig className="mt-0.5 size-3.5 shrink-0 text-green" aria-hidden />
            <span>
              Written from this conversation and {pluralise(library, 'document')} in My secure knowledge
              {names.length > 0 && (
                <>
                  :{' '}
                  {names.map((n, i) => (
                    <span key={n}>
                      {i > 0 && (i === names.length - 1 ? ' and ' : ', ')}
                      <span className="font-medium text-ink">{n}</span>
                    </span>
                  ))}
                </>
              )}
              . Read on this computer.
            </span>
          </div>
        )
      )}
      {writer && ((doc.plan_details_hidden ?? 0) > 0 || estimate?.cost != null) && (
        <div className="space-y-1.5 border-t border-line-soft px-4 py-2.5">
          {(doc.plan_details_hidden ?? 0) > 0 && (
            <div className="flex items-center gap-2 text-xs leading-4.5 text-ink-soft">
              <ShieldCheck className="size-3.5 shrink-0 text-green" aria-hidden />
              <span>
                Written by {writer} with {pluralise(doc.plan_details_hidden ?? 0, 'detail')} hidden. They are back in place here, on this computer.
              </span>
            </div>
          )}
          {estimate?.cost != null && (
            <div className="flex items-center gap-2 text-xs leading-4.5 text-ink-soft">
              <Cloud className="size-3.5 shrink-0 text-ink-50" aria-hidden />
              <span>
                Estimated cost of the {slides ? 'presentation' : 'document'}: <span className="font-mono font-medium text-ink tabular">{formatCost(estimate.cost)}</span>
                {allowedHigh !== null && estimate.cost <= allowedHigh ? ', within the range you allowed. A longer plan that costs more asks again.' : '. Write asks you first.'}
              </span>
            </div>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 border-t border-line-soft px-4 py-3">
        <Button variant="primary" size="sm" leading={<PenLine className="size-3.5" />} disabled={busy} onClick={() => void writeDocument(doc.id)}>
          Write
        </Button>
        <Button variant="secondary" size="sm" leading={<ListOrdered className="size-3.5" />} disabled={busy} onClick={() => setEditing(doc.id, true)}>
          Change the plan
        </Button>
        <span className={FOOT_NOTE}>{rtl ? 'The plan is in the language of the request.' : slides ? 'Each slide gets a title, up to 6 short points and notes.' : 'Nothing is written until you press Write.'}</span>
      </div>
    </CardFrame>
  )
}

interface Row {
  key: string
  title: string
  note: string
  original: string | null
}

const FOCUS = 'focus:border-green focus:outline-none focus:ring-3 focus:ring-green/12'

const MAX = { document: 20, presentation: 20 } as const

function PlanEditor({ doc }: { doc: WrittenDocument }) {
  const setEditing = useDocuments((s) => s.setEditing)
  const [title, setTitle] = useState(doc.title)
  const [rows, setRows] = useState<Row[]>(() => doc.plan.map((p, i) => ({ key: `p${i}`, title: p.title, note: p.note, original: p.title })))
  const [dragging, setDragging] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const slides = doc.kind === 'presentation'
  const max = MAX[doc.kind]
  const word = slides ? 'slide' : 'section'
  const rtl = isRtl(doc.language)
  const move = (from: number, to: number) =>
    setRows((now) => {
      if (to < 0 || to >= now.length) return now
      const next = [...now]
      const [row] = next.splice(from, 1)
      next.splice(to, 0, row)
      return next
    })
  const valid = !!title.trim() && rows.length > 0 && rows.every((r) => r.title.trim())
  const write = async () => {
    if (!valid) return
    setSaving(true)
    const ok = await updatePlan(doc.id, { title: title.trim(), items: rows.map((r) => ({ title: r.title.trim().slice(0, 100), note: r.note.trim().slice(0, 200) })) })
    setSaving(false)
    if (!ok) return
    setEditing(doc.id, false)
    void writeDocument(doc.id)
  }

  return (
    <CardFrame>
      <Head
        label="Changing the plan"
        doc={doc}
        title={
          <input
            value={title}
            maxLength={120}
            aria-label="Title"
            dir={rtlDir(rtl)}
            onChange={(e) => setTitle(e.target.value)}
            className={cn('mt-1.5 h-9 w-full rounded-md border border-line-control bg-white px-3 text-md font-semibold text-ink', FOCUS, rtl && RTL_CLASS)}
          />
        }
      />
      <ol className="border-t border-line-soft">
        {rows.map((row, i) => {
          const name = row.title.trim() || `${word} ${i + 1}`
          return (
            <li
              key={row.key}
              className={cn('flex items-start gap-2 border-b border-line-soft px-3 py-2 last:border-b-0', dragging === i && 'bg-paper-raised')}
              onDragOver={(e) => {
                if (dragging === null) return
                e.preventDefault()
                if (dragging !== i) {
                  move(dragging, i)
                  setDragging(i)
                }
              }}
            >
              <span draggable onDragStart={() => setDragging(i)} onDragEnd={() => setDragging(null)} className="flex h-8 w-5 shrink-0 cursor-grab items-center justify-center text-ink-30" aria-hidden>
                <GripVertical className="size-4" />
              </span>
              <span className="w-5 shrink-0 pt-1.5 font-mono text-xs leading-5 text-ink-50 tabular">{i + 1}</span>
              <span dir={rtlDir(rtl)} className={cn('min-w-0 flex-1', rtl && RTL_CLASS)}>
                <span className="flex items-center gap-2">
                  <input
                    value={row.title}
                    maxLength={100}
                    aria-label={`Name of ${word} ${i + 1}`}
                    onChange={(e) => setRows((now) => now.map((r, j) => (j === i ? { ...r, title: e.target.value } : r)))}
                    className={cn('h-8 w-full min-w-0 rounded-md border border-line-control bg-white px-2.5 text-sm font-medium text-ink', FOCUS)}
                  />
                  {row.original === null ? <Badge tone="green">Added</Badge> : row.title.trim() !== row.original && <Badge tone="green">Renamed</Badge>}
                </span>
                <input
                  value={row.note}
                  maxLength={200}
                  placeholder={`What this ${word} covers`}
                  aria-label={`What ${word} ${i + 1} covers`}
                  onChange={(e) => setRows((now) => now.map((r, j) => (j === i ? { ...r, note: e.target.value } : r)))}
                  className="mt-1 h-7 w-full rounded-md border border-transparent bg-transparent px-2.5 text-xs text-ink-50 hover:border-line focus:border-green focus:bg-white focus:text-ink-soft focus:outline-none"
                />
              </span>
              <span className="flex shrink-0 items-center pt-0.5">
                <IconButton label={`Move ${name} up`} size="sm" disabled={i === 0} onClick={() => move(i, i - 1)}>
                  <ArrowUp />
                </IconButton>
                <IconButton label={`Move ${name} down`} size="sm" disabled={i === rows.length - 1} onClick={() => move(i, i + 1)}>
                  <ArrowDown />
                </IconButton>
                <IconButton label={`Remove ${name}`} size="sm" disabled={rows.length === 1} onClick={() => setRows((now) => now.filter((_, j) => j !== i))}>
                  <Trash2 />
                </IconButton>
              </span>
            </li>
          )
        })}
      </ol>
      <div className="flex items-center gap-2 border-t border-line-soft px-3 py-2">
        <Button variant="ghost" size="sm" leading={<Plus className="size-3.5" />} disabled={rows.length >= max} onClick={() => setRows((now) => [...now, { key: `n${Date.now()}`, title: '', note: '', original: null }])}>
          Add a {word}
        </Button>
        <span className={FOOT_NOTE}>
          Up to {max} {word}s. Write uses the plan as it is now.
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line-soft bg-paper-raised px-4 py-3">
        <Button variant="primary" size="sm" leading={<PenLine className="size-3.5" />} loading={saving} disabled={!valid} onClick={() => void write()}>
          Write
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setEditing(doc.id, false)}>
          Cancel
        </Button>
        <span className={FOOT_NOTE}>{slides ? 'The file type stays PowerPoint. A document needs a plan of its own.' : `The file type stays ${doc.file_type === 'xlsx' ? 'Excel' : doc.file_type === 'pdf' ? 'PDF' : 'Word'}. Slides need a plan of their own.`}</span>
      </div>
    </CardFrame>
  )
}

/* ------------------------------------------------------------------ writing (F5) and changing (F10) */

export function ProgressCard({ doc, changing }: { doc: WrittenDocument; changing?: boolean }) {
  const progress = useDocuments((s) => s.progress[doc.id])
  const open = useDocuments((s) => s.open)
  const writer = useWriterName(doc)
  // Only a conversation with two documents needs telling which one changes (design 12, 31).
  const severalDocuments = useDocuments((s) => (s.byConversation[doc.conversation_id]?.length ?? 0) > 1)
  // What is being changed comes from the backend while it is written; the version's own record is
  // kept only when it is finished.
  const change = changing ? (progress?.changing ?? null) : null
  const changingNumbers = change?.sections.map((s) => s.number) ?? []
  const added = change?.op === 'add' ? (change.sections[0] ?? null) : null
  const total = Math.max(doc.sections, doc.plan.length, 1) + (added ? 1 : 0)
  const now = changing ? (progress?.section ?? changingNumbers[0] ?? null) : Math.min(doc.written + 1, total)
  const nowTitle = change?.sections.find((s) => s.number === now)?.title
  const waiting = progress?.phase === 'waiting'
  const rows = [...(doc.plan.length ? doc.plan : Array.from({ length: total - (added ? 1 : 0) }, (_, i) => ({ title: `${Part(doc)} ${i + 1}`, note: '' }))), ...(added ? [{ title: added.title, note: '' }] : [])].slice(0, total)
  const pct = changing ? 50 : (doc.written / total) * 100
  const others = total - Math.max(1, changingNumbers.length)
  const rtl = isRtl(doc.language)
  const status = waiting
    ? 'Waiting for the AI on this computer.'
    : changing
      ? added
        ? `Writing a new ${part(doc)}: ${added.title}.`
        : now
        ? `Writing ${part(doc)} ${now} again${doc.kind === 'presentation' && nowTitle ? `: ${nowTitle}` : ''}.`
        : 'Writing the change.'
      : `Writing ${part(doc)} ${now} of ${total}.`
  const note = waiting
    ? 'It is finishing another answer'
    : changing
      ? now && others > 0
        ? `The other ${others} stay word for word`
        : 'What is not changed stays word for word'
      : writer
        ? `Written by ${writer}`
        : `About a minute a ${part(doc)} on this computer`

  return (
    <CardFrame>
      <Head label={waiting ? 'Waiting' : changing ? 'Changing' : 'Writing'} doc={doc} title={doc.title} />
      <div className="border-t border-line-soft px-4 pb-3 pt-3" role="status">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-sm font-medium leading-5 text-ink">{status}</span>
          <span className="text-xs leading-4.5 text-ink-50">{note}</span>
        </div>
        <Progress value={pct} className="mt-2" label={status} />
      </div>
      <ol dir={rtlDir(rtl)} className={cn('border-t border-line-soft px-4 py-2', rtl && RTL_CLASS)}>
        {rows.map((item, i) => {
          const n = i + 1
          const active = !waiting && (n === now)
          const done = changing ? !changingNumbers.includes(n) || (now !== null && n < now) : n <= doc.written
          return (
            <li key={i} className="flex items-center gap-2.5 py-1">
              <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
                {active ? <Loader2 className="size-4 animate-spin text-green" /> : done ? <CircleCheck className="size-4 text-green" /> : <CircleDashed className="size-4 text-ink-30" />}
              </span>
              <span className="w-5 shrink-0 font-mono text-xs leading-5 text-ink-50 tabular">{n}</span>
              <span className={cn('min-w-0 flex-1 truncate text-sm leading-5', active ? 'font-medium text-ink' : done ? 'text-ink' : 'text-ink-50')}>{item.title}</span>
              {active ? (
                <span className="text-xs font-medium text-green-dark">Writing</span>
              ) : done ? (
                changing ? (
                  <span className="text-xs text-ink-50">Written</span>
                ) : (
                  <button type="button" className="text-xs font-medium text-green underline decoration-green/30 underline-offset-2 hover:decoration-green" onClick={() => open(doc.conversation_id, doc.id, null, n)}>
                    Read
                  </button>
                )
              ) : null}
            </li>
          )
        })}
      </ol>
      {changing && severalDocuments && (
        <div className="flex items-start gap-2 border-t border-line-soft bg-paper-raised px-4 py-2.5 text-xs leading-4.5 text-ink-soft">
          <Info className="mt-0.5 size-3.5 shrink-0 text-ink-50" aria-hidden />
          <span>Changing the newest document in this conversation. To change another one, name it, such as “shorten the risks in the supplier review”.</span>
        </div>
      )}
    </CardFrame>
  )
}

/* ------------------------------------------------------------------ the document (F6) */

interface VersionMenuProps {
  doc: WrittenDocument
  shown?: number | null
  onOpen: (version: number) => void
  /** Set when the More button opens the same list. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
}

export function VersionMenu({ doc, shown, onOpen, open, onOpenChange }: VersionMenuProps) {
  const [own, setOwn] = useState(false)
  const [del, setDel] = useState(false)
  const isOpen = open ?? own
  const setOpen = onOpenChange ?? setOwn
  const version = shown ?? doc.version
  const writing = useBeingWritten(doc)
  return (
    <>
      <Popover open={isOpen} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button type="button" className={cn('inline-flex h-5 shrink-0 items-center gap-1 rounded-sm px-1.5 text-2xs font-medium leading-none transition-colors duration-(--duration-micro)', isOpen ? 'bg-ink-12 text-ink' : 'bg-paper-deep text-ink-soft hover:bg-ink-12 hover:text-ink')}>
            Version {version}
            <ChevronDown className="size-3" aria-hidden />
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-[340px] p-1 text-left" aria-label="Versions">
          <div className="label-mono px-2 pb-1 pt-1.5">Versions</div>
          <ul>
            {[...doc.versions].reverse().map((v) => (
              <li key={v.number} aria-current={v.number === version || undefined} className={cn('flex items-start gap-2 rounded-sm px-2 py-1.5', v.number === version && 'bg-paper-deep')}>
                <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">{v.number === version && <Check className="size-3.5 text-green" aria-hidden />}</span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium leading-5 text-ink">
                    Version {v.number} <span className="font-normal text-ink-50">· {formatTime(v.created_at)}</span>
                  </span>
                  <span className="block text-xs leading-4.5 text-ink-50">{changedWords(doc, v.changed)}</span>
                </span>
                <span className="flex shrink-0 items-center gap-0.5">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setOpen(false)
                      onOpen(v.number)
                    }}
                  >
                    Open
                  </Button>
                  <IconButton label={`Save a copy of Version ${v.number}`} size="sm" disabled={writing} onClick={() => void saveCopy(doc, undefined, v.number)}>
                    <Download />
                  </IconButton>
                </span>
              </li>
            ))}
          </ul>
          <p className="px-2 pb-1 pt-1 text-2xs leading-4 text-ink-50">AIOS keeps the last 10 versions, encrypted on this computer.</p>
          <div className="my-1 h-px bg-line-soft" role="separator" />
          <button
            type="button"
            onClick={() => {
              setOpen(false)
              setDel(true)
            }}
            className="flex w-full items-center gap-2.5 rounded-sm px-2 py-1.5 text-left text-sm text-deny outline-none transition-colors duration-(--duration-micro) hover:bg-deny-soft focus-visible:bg-deny-soft"
          >
            <span className="flex size-4 items-center justify-center">
              <Trash2 className="size-3.5" aria-hidden />
            </span>
            Delete
          </button>
        </PopoverContent>
      </Popover>
      <DeleteDocumentDialog doc={doc} open={del} onOpenChange={setDel} />
    </>
  )
}

export function DeleteDocumentDialog({ doc, open, onOpenChange }: { doc: WrittenDocument; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [busy, setBusy] = useState(false)
  const versions = doc.versions.length
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Delete “${doc.title}”?`}
      description={`This removes the document and ${versions === 2 ? 'both of its versions' : versions === 1 ? 'its version' : `all ${versions} of its versions`} from this computer. It cannot be undone. Copies you saved elsewhere are not touched. Activity keeps a note that it was deleted, never what it said.`}
      confirmLabel="Delete document"
      confirmVariant="destructive"
      loading={busy}
      onConfirm={async () => {
        setBusy(true)
        await deleteDocument(doc.id)
        setBusy(false)
        onOpenChange(false)
      }}
    />
  )
}

export function DocumentCard({ doc, version }: { doc: WrittenDocument; version?: number | null }) {
  const view = useDocuments((s) => s.view)
  const open = useDocuments((s) => s.open)
  const close = useDocuments((s) => s.close)
  const busy = useDocuments((s) => !!s.running[doc.conversation_id] || !!s.planning[doc.conversation_id])
  const writer = useWriterName(doc)
  const [del, setDel] = useState(false)
  const [versions, setVersions] = useState(false)
  const toVersions = useRef(false)
  const limited = useDocuments((s) => {
    const n = s.notices[doc.conversation_id]
    return n?.kind === 'limit' && n.documentId === doc.id
  })
  const rtl = isRtl(doc.language)
  const type = doc.kind === 'presentation' ? 'presentation' : doc.file_type
  const shown = version ?? doc.version
  const showing = view?.documentId === doc.id
  const unfinished = doc.status === 'stopped' || doc.status === 'failed'
  const total = Math.max(doc.sections, doc.plan.length)
  const v = doc.versions.find((x) => x.number === shown)
  const l = doc.left_out
  const meta =
    doc.file_type === 'xlsx' && doc.workbook
      ? `Excel workbook · ${pluralise(doc.workbook.tables, 'table')}, ${pluralise(doc.workbook.rows, 'row')} · ${pluralise(doc.workbook.sheets, 'sheet')}`
      : unfinished
        ? `${kindWords(doc)} · ${doc.written} of ${pluralise(total, part(doc))} written`
        : doc.kind === 'presentation'
          ? `Presentation · ${pluralise(doc.sections, 'slide')} · 16:9 · speaker notes`
          : `${kindWords(doc)} · ${pluralise(doc.sections, 'section')} · about ${pluralise(pagesAbout(doc), 'page')}`
  const examples = l.figures_as_text_examples
  return (
    <CardFrame clip={false} className={cn(showing && 'ring-2 ring-green/40')}>
      <div className="flex items-start gap-3 px-4 pb-3 pt-3.5">
        <KindTile type={type} />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span dir={rtlDir(rtl)} title={doc.title} className={cn('min-w-0 truncate text-md font-semibold leading-6 text-ink', rtl && RTL_CLASS)}>
              {doc.title}
            </span>
            <VersionMenu doc={doc} shown={shown} onOpen={(n) => open(doc.conversation_id, doc.id, n)} open={versions} onOpenChange={setVersions} />
            {/* Security levels F11: the level of what it was written from, the highest one (R9). */}
            {doc.level && <LevelChip level={doc.level} size="xs" />}
            {unfinished && (
              <Badge tone="brass" icon={<CircleDashed />}>
                Not finished
              </Badge>
            )}
            {showing && (
              <Badge tone="green" icon={<PanelRightOpen />}>
                Open beside the conversation
              </Badge>
            )}
          </div>
          <div className="text-xs leading-4.5 text-ink-50">{meta}</div>
          {v?.changed && shown > 1 && (
            <CardLine icon={<PenLine />}>
              {changedWords(doc, v.changed)}
              {v.changed.op !== 'all' && ` The other ${doc.kind === 'presentation' ? 'slides' : 'sections'} are as they were.`}
            </CardLine>
          )}
          {l.figures_as_text > 0 && (
            <CardLine icon={<TriangleAlert />}>
              {l.figures_as_text > 3 || examples.length === 0
                ? `${pluralise(l.figures_as_text, 'figure')} kept as text, exactly as written`
                : `${pluralise(l.figures_as_text, 'figure')} kept as text, exactly as written: ${examples.slice(0, 3).join(examples.length === 2 ? ' and ' : ', ').replace(/, ([^,]*)$/, ' and $1')} can ${l.figures_as_text === 1 ? '' : 'each '}be read two ways`}
            </CardLine>
          )}
          {unfinished && !limited && doc.written < total ? (
            <CardLine icon={<Info />}>
              Stopped at {formatTime(doc.updated_at)}. Continue writes {doc.written + 1 === total ? `${part(doc)} ${total}` : `${part(doc)}s ${doc.written + 1} to ${total}`}.
            </CardLine>
          ) : (
            <CardLine icon={<Info />}>{writtenFrom(doc, writer)}</CardLine>
          )}
          {l.figures_not_found.length > 0 && (
            <CardLine icon={<Search />}>
              {pluralise(l.figures_not_found.length, 'figure')} {l.figures_not_found.length === 1 ? 'is' : 'are'} not in the material it was written from:{' '}
              {l.figures_not_found
                .slice(0, 3)
                .map((f) => `“${f.figure}” in ${f.section}`)
                .join(', ')}
            </CardLine>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 border-t border-line-soft px-4 py-2.5">
        {unfinished && (
          <Button variant="primary" size="sm" leading={<Play className="size-3.5" />} disabled={busy} onClick={() => void writeDocument(doc.id)}>
            Continue
          </Button>
        )}
        <Button
          variant={unfinished || showing ? 'secondary' : 'primary'}
          size="sm"
          leading={showing ? <PanelRightClose className="size-3.5" /> : <PanelRightOpen className="size-3.5" />}
          onClick={() => (showing ? close() : open(doc.conversation_id, doc.id, version ?? null))}
        >
          {showing ? 'Close' : 'Open'}
        </Button>
        <Button variant="secondary" size="sm" leading={<Download className="size-3.5" />} onClick={() => void saveCopy(doc, undefined, version ?? undefined)}>
          Save a copy
        </Button>
        <Menu>
          <MenuTrigger asChild>
            <IconButton label={`More for ${doc.title}`} size="sm" className="ms-auto">
              <MoreHorizontal />
            </IconButton>
          </MenuTrigger>
          {/* The versions open once this menu is gone: as it closes it moves the focus, which would close them again. */}
          <MenuContent
            align="end"
            className="w-[220px]"
            onCloseAutoFocus={(e) => {
              if (!toVersions.current) return
              toVersions.current = false
              e.preventDefault()
              setVersions(true)
            }}
          >
            <MenuItem icon={<History />} onSelect={() => (toVersions.current = true)}>
              Versions
            </MenuItem>
            <MenuSeparator />
            <MenuItem destructive icon={<Trash2 />} onSelect={() => setDel(true)}>
              Delete
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
      <DeleteDocumentDialog doc={doc} open={del} onOpenChange={setDel} />
    </CardFrame>
  )
}

function CardLine({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="mt-1 flex items-start gap-1.5 text-xs leading-4.5 text-ink-soft">
      <span className="mt-0.5 shrink-0 text-ink-50 [&>svg]:size-3.5" aria-hidden>
        {icon}
      </span>
      <span>{children}</span>
    </div>
  )
}

/** An earlier card once a newer version is below it (design 12, 13). */
export function FoldedCard({ doc, version }: { doc: WrittenDocument; version: number }) {
  const open = useDocuments((s) => s.open)
  const changing = useDocuments((s) => s.running[doc.conversation_id]?.documentId === doc.id)
  return (
    <div className="mt-1 flex w-full max-w-[600px] items-center gap-2.5 rounded-lg border border-line-soft bg-paper-raised px-3 py-2">
      <FileIcon type={doc.kind === 'presentation' ? 'presentation' : doc.file_type} className="size-4 shrink-0 text-ink-50" />
      <span className="min-w-0 truncate text-sm text-ink-soft">{doc.title}</span>
      <Badge tone="neutral">Version {version}</Badge>
      <span className="hidden min-w-0 truncate text-xs text-ink-50 sm:inline">{`Version ${changing && version === doc.version ? version + 1 : doc.version} is below.`}</span>
      <Button size="sm" variant="ghost" className="ms-auto" onClick={() => open(doc.conversation_id, doc.id, version)}>
        Open
      </Button>
    </div>
  )
}

/** Where a deleted document's card was (R13): one line, nothing of what it said. */
export function DeletedLine() {
  return (
    <div className="mt-1 flex w-full max-w-[600px] items-center gap-2.5 rounded-lg border border-dashed border-line px-3 py-2.5 text-sm text-ink-50">
      <Trash2 className="size-4 shrink-0" aria-hidden />
      Document deleted, with its versions. Copies you saved are not touched.
    </div>
  )
}

/** The card under an answer that holds a document, in whichever state it is (F4 to F11). */
export function DocumentMessage({ message, latest }: { message: Message; latest: boolean }) {
  const id = message.document_id ?? ''
  const doc = useDocuments((s) => s.docs[id])
  const running = useDocuments((s) => (id ? s.running[message.conversation_id] : null))
  const notice = useDocuments((s) => s.notices[message.conversation_id])
  const refresh = useDocuments((s) => s.refresh)
  useEffect(() => {
    if (id && !doc) void refresh(id)
  }, [id, doc, refresh])
  if (message.document_deleted) return <DeletedLine />
  if (!doc) return null
  const version = message.document_version ?? doc.version
  const changingThis = running?.documentId === doc.id && running.mode === 'change'
  if (doc.status === 'plan') return <PlanCard doc={doc} message={message} />
  if ((doc.status === 'writing' || (running?.documentId === doc.id && running.mode === 'write')) && latest) return <ProgressCard doc={doc} />
  if (!latest || changingThis) return <FoldedCard doc={doc} version={version} />
  const card = <DocumentCard doc={doc} version={version < doc.version ? version : null} />
  // C14: the limit was reached while this one was written; the callout comes above its card.
  if (notice?.kind === 'limit' && notice.documentId === doc.id)
    return (
      <>
        <NoticeCard notice={notice} />
        {card}
      </>
    )
  return card
}

/* ------------------------------------------------------------------ what happens before a card (C14, C15, B9) */

const HEADER = 'mb-1.5 flex min-h-5 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-50'

function AiosHeader({ at }: { at: string }) {
  return (
    <div className={HEADER}>
      <span className="inline-flex items-center gap-1.5">
        <ShieldCheck className="size-3.5 text-green" aria-hidden />
        <span className="font-medium text-green-dark">AIOS</span>
      </span>
      <span aria-hidden>·</span>
      <time dateTime={at} className="tabular">
        {formatTime(at)}
      </time>
    </div>
  )
}

/** The same line an answer has above it: where it runs, the model and the time. */
function AnswerHeader({ conversation, at }: { conversation: Conversation | undefined; at: string }) {
  const installed = useStore((s) => s.installedModels)
  if (!conversation) return null
  return (
    <div className={HEADER}>
      {conversation.current_provider === 'local' ? (
        <span className="inline-flex items-center gap-1.5">
          <MonitorSmartphone className="size-3.5 text-green" aria-hidden />
          <span className="font-medium text-green-dark">This computer</span>
          <span aria-hidden>·</span>
          <span>{modelLabelById(conversation.model_id, installed)}</span>
        </span>
      ) : (
        <ProviderBadge provider={conversation.current_provider} model={conversation.model_id ?? undefined} />
      )}
      <span aria-hidden>·</span>
      <time dateTime={at} className="tabular">
        {formatTime(at)}
      </time>
    </div>
  )
}

/** The plan being made, or Starting up (design 28), after the question. */
export function PlanningLine({ conversationId }: { conversationId: string }) {
  const planning = useDocuments((s) => s.planning[conversationId])
  const conv = useStore((s) => s.conversations.find((c) => c.id === conversationId))
  if (!planning) return null
  return (
    <div className="pt-2 pb-1">
      <AnswerHeader conversation={conv} at={planning.at} />
      <div role="status" className="flex h-6 max-w-[760px] items-center gap-2.5 text-sm">
        <span className="size-2 shrink-0 rounded-full bg-green motion-safe:animate-pulse" aria-hidden />
        <span className="shrink-0 text-ink-soft">{planning.phase === 'starting' ? 'Starting up' : 'Making the plan'}</span>
        <span className="hidden min-w-0 truncate text-ink-50 sm:inline">{planning.phase === 'starting' ? 'Getting the AI model ready. The plan comes when it is ready.' : `A plan of the ${planning.kind === 'presentation' ? 'slides' : 'sections'} comes first. Nothing is written until you press Write.`}</span>
      </div>
    </div>
  )
}

/** A change being written (design 12, 31), under the question. */
export function ChangingLine({ conversationId }: { conversationId: string }) {
  const running = useDocuments((s) => s.running[conversationId])
  const doc = useDocuments((s) => (running ? s.docs[running.documentId] : undefined))
  const conv = useStore((s) => s.conversations.find((c) => c.id === conversationId))
  if (!running || running.mode !== 'change' || !doc) return null
  return (
    <div className="pt-2 pb-1">
      <AnswerHeader conversation={conv} at={running.at} />
      <ProgressCard doc={doc} changing />
    </div>
  )
}

export function NoticeCard({ notice }: { notice: DocumentNotice }) {
  const clear = useDocuments((s) => s.clearNotice)
  const navigate = useNavigate()
  const conv = useStore((s) => s.conversations.find((c) => c.id === notice.conversationId))
  const installed = useStore((s) => s.installedModels)
  const localModel = installed.find((m) => m.id === conv?.model_id)?.name ?? installed[0]?.name ?? 'The AI model on this computer'
  const linkedName = useExtras((s) => resourceForModel(s.linkedResources, conv?.model_id ?? null)?.name ?? 'The linked AI model')
  const doc = useDocuments((s) => (notice.kind === 'limit' ? s.docs[notice.documentId] : undefined))
  const limit = useExtras((s) => resourceForModel(s.linkedResources, conv?.model_id ?? null)?.monthly_limit ?? null)

  if (notice.kind === 'local_only') {
    return (
      <div className="pt-2 pb-1">
        <AiosHeader at={notice.at} />
        <Callout
          tone="info"
          icon={<MonitorSmartphone className="text-green" />}
          title="Only the AI on this computer can write this"
          action={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                variant="primary"
                size="sm"
                leading={<MonitorSmartphone className="size-3.5" />}
                onClick={() => {
                  clear(notice.conversationId)
                  if (conv) void planDocument(conv, notice.question, { ...notice.input, local: true })
                }}
              >
                Write it on this computer
              </Button>
              <Button variant="ghost" size="sm" onClick={() => clear(notice.conversationId)}>
                Not now
              </Button>
            </div>
          }
        >
          It would be written from My secure knowledge, which is read on this computer only. Nothing has been sent to {linkedName}. {localModel} can write it here, at about a minute a section.
        </Callout>
      </div>
    )
  }
  if (notice.kind === 'plan_failed') {
    return (
      <div className="pt-2 pb-1">
        <AnswerHeader conversation={conv} at={notice.at} />
        <Callout
          compact
          tone="caution"
          title="The plan could not be made"
          action={
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                clear(notice.conversationId)
                // Answered with what the request had: Use my knowledge, the chosen documents, the files.
                const { knowledge_ids, knowledge_mode, attachment_ids } = notice.input
                void api.conversations.send(notice.conversationId, notice.question, knowledge_ids ?? [], false, knowledge_mode, attachment_ids ?? [])
              }}
            >
              Answer normally
            </Button>
          }
        >
          {conv?.current_provider === 'resource' ? linkedName : localModel} did not return a plan, twice. You can have a normal answer instead, and save it with Save as.
        </Callout>
      </div>
    )
  }
  const total = doc ? Math.max(doc.sections, doc.plan.length) : 0
  return (
    <Callout
      compact
      tone="caution"
      className="mb-3 max-w-[760px]"
      title={`${linkedName} has reached the ${limit !== null ? `${formatCost(limit)} ` : ''}monthly limit you set`}
      action={
        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="secondary" onClick={() => navigate('/resources')}>
            Change the limit
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              clear(notice.conversationId)
              void api.conversations.moveBack(notice.conversationId)
            }}
          >
            Move back to this computer
          </Button>
        </div>
      }
    >
      Writing stopped{doc ? ` after ${part(doc)} ${doc.written} of ${total}` : ''}. The finished {doc?.kind === 'presentation' ? 'slides' : 'sections'} are kept. Raise the limit on Add resources to my AI, then press Continue on the card, or move back to this computer.
    </Callout>
  )
}
