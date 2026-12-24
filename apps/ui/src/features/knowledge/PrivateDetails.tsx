import { useEffect, useState } from 'react'
import { LockKeyhole } from 'lucide-react'
import type { KnowledgeCollectionInfo, KnowledgeDetails, KnowledgeFind, KnowledgePrivate } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import type { KnowledgeDoc } from '@/lib/types'
import { pluralise } from '@/lib/format'
import { Button } from '@/components/ui/button'
import { Input, Switch } from '@/components/ui/fields'
import { ConfirmDialog, Dialog } from '@/components/ui/overlays'
import { countChips, kindOf } from '@/features/chat/masking/words'

/** The words fixed by the Document masking specs, on the switch and in the question. */
export const LINKED_WORDS = 'AIOS hides the private details it recognises. The rest of the text is sent.'

/** The switch beside "Used by Auto" (F1): linked AI models may use this collection, or not. */
export function LinkedSwitch({ info, onChange }: { info: KnowledgeCollectionInfo; onChange: (list: KnowledgeCollectionInfo[]) => void }) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const on = !!info.linked_use && !info.linked_locked
  const set = async (next: boolean) => {
    setBusy(true)
    try {
      const list = await api.knowledge.setLinkedUse(info.name, next)
      if (list) onChange(list)
      setAsking(false)
    } finally {
      setBusy(false)
    }
  }
  const staying = info.stay_here ?? 0
  const checking = info.checking ?? 0
  return (
    <>
      <label className="inline-flex items-center gap-1.5 text-xs leading-4.5 text-ink-soft" title={info.linked_locked ? undefined : LINKED_WORDS}>
        {/* Off never asks; on asks once, in plain words (F2). */}
        <Switch checked={on} disabled={info.linked_locked || busy} onCheckedChange={(next) => (next ? setAsking(true) : void set(false))} aria-label={`Linked AI models may use ${info.name}`} />
        {on ? 'Linked AI models may use it' : 'This computer only'}
      </label>
      {info.linked_locked && <span className="text-xs leading-4.5 text-ink-50">Your organisation keeps documents on this computer.</span>}
      {on && (checking > 0 || staying > 0) && (
        <span className="text-xs leading-4.5 tabular text-ink-50" role="status">
          {[checking > 0 ? `Checking ${pluralise(checking, 'document')} for private details` : null, staying > 0 ? `${staying} ${staying === 1 ? 'stays' : 'stay'} on this computer` : null].filter(Boolean).join(' · ')}
        </span>
      )}
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={`Let linked AI models use “${info.name}”?`}
        description={LINKED_WORDS}
        confirmLabel="Let them use it"
        cancelLabel="Keep on this computer"
        loading={busy}
        onConfirm={() => void set(true)}
      >
        <ul className="flex list-disc flex-col gap-1.5 pl-4 text-sm leading-5 text-ink-soft">
          <li>Names, bank accounts, passwords and similar details become placeholders. AIOS can miss one.</li>
          <li>Nothing is sent now. AIOS asks before each question, and Review shows the text.</li>
          <li>
            {checking > 0
              ? `AIOS checks ${pluralise(checking, 'document')} on this computer first. Any with a password, a key or health details stays here until you release it.`
              : staying > 0
                ? `${staying} of ${pluralise(info.documents, 'document')} ${staying === 1 ? 'stays' : 'stay'} on this computer: a password, a key or health details were found, or you keep ${staying === 1 ? 'it' : 'them'} here.`
                : 'A document with a password, a key or health details stays here until you release it.'}
          </li>
        </ul>
      </ConfirmDialog>
    </>
  )
}

/** Why it stays here, in one sentence (F6). */
export function staysLine(p: KnowledgePrivate): string | null {
  if (!p.stays.length) return null
  if (p.stays.includes('kept')) return 'You keep this document on this computer.'
  const found = [p.stays.includes('password') ? 'a password or key' : null, p.stays.includes('health') ? 'health details' : null].filter(Boolean).join(' and ')
  return `${found.charAt(0).toUpperCase()}${found.slice(1)} ${p.stays.length > 1 || p.stays[0] === 'health' ? 'were' : 'was'} found. Release this document to use it with a linked AI model.`
}

/**
 * Under a document of a collection linked AI models may use: its private details by kind (F3),
 * and, when it stays here, why, with the way to release it (F6, F7).
 */
export function PrivateLine({ doc }: { doc: KnowledgeDoc }) {
  const [open, setOpen] = useState(false)
  const p = doc.private
  if (!p || doc.status !== 'ready') return null
  if (!p.checked) return <p className="text-xs leading-4.5 text-ink-50">Being checked for private details. Until then it stays on this computer.</p>
  const why = staysLine(p)
  const chips = countChips(p.counts)
  return (
    <div className="flex flex-col gap-1 text-xs leading-4.5 text-ink-soft">
      {why && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="inline-flex h-5 items-center gap-1 rounded-sm border border-brass/40 bg-brass-soft px-1.5 text-2xs font-medium leading-none text-brass-text">
            <LockKeyhole className="size-3" strokeWidth={2} aria-hidden />
            Stays on this computer
          </span>
          <span className="min-w-0">{why}</span>
          <Button size="sm" onClick={() => void api.knowledge.setLinkedDocument(doc.id, p.stays.includes('kept') ? { kept: false } : { released: true })}>
            {p.stays.includes('kept') ? 'Stop keeping it here' : 'Release this document'}
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-2">
        <span>
          Private details: {chips.length ? `${chips.join(', ')}.` : 'none found.'}
        </span>
        <button type="button" onClick={() => setOpen(true)} className="rounded-xs font-medium text-green-dark underline-offset-4 hover:underline" aria-label={`Private details in ${doc.name}`}>
          {chips.length ? 'Show them' : 'Hide something'}
        </button>
      </div>
      <PrivateDetailsDialog doc={doc} open={open} onOpenChange={setOpen} />
    </div>
  )
}

/** Every private detail in its sentence. The person can hide what AIOS missed, or unhide a wrong
 * find; the correction stays with the document (F4, F5). */
export function PrivateDetailsDialog({ doc, open, onOpenChange }: { doc: KnowledgeDoc; open: boolean; onOpenChange: (open: boolean) => void }) {
  const [details, setDetails] = useState<KnowledgeDetails | null>(null)
  const [missed, setMissed] = useState('')
  useEffect(() => {
    if (!open) return
    let live = true
    void api.knowledge.privateDetails(doc.id).then((d) => {
      if (live) setDetails(d)
    })
    return () => {
      live = false
    }
  }, [open, doc.id])
  const correct = async (value: string, hidden: boolean | null): Promise<boolean> => {
    const next = await api.knowledge.correctDetail(doc.id, value, hidden)
    if (next) setDetails(next)
    return !!next
  }
  const finds = details?.finds ?? []
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="lg"
      title="Private details"
      description={`${doc.name}. AIOS hides these before any part goes to a linked AI model. Shown only on this computer.`}
      footer={
        <Button variant="secondary" onClick={() => onOpenChange(false)}>
          Done
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            const value = missed.trim()
            if (value) void correct(value, true).then((ok) => ok && setMissed(''))
          }}
        >
          <Input value={missed} onChange={(e) => setMissed(e.target.value)} aria-label="Words AIOS missed, as they are written in the document" placeholder="Hide something AIOS missed" autoComplete="off" spellCheck={false} />
          <Button type="submit" disabled={!missed.trim()}>
            Hide it
          </Button>
        </form>
        {details && finds.length === 0 && <p className="text-sm leading-5 text-ink-soft">AIOS found no private details in this document. It can miss one.</p>}
        {finds.length > 0 && (
          <ul className="divide-y divide-line-soft rounded-lg border border-line bg-white">
            {finds.map((f) => (
              <FindRow key={`${f.kind}:${f.value}`} find={f} onChange={(hidden) => void correct(f.value, hidden)} />
            ))}
          </ul>
        )}
        {details && details.total > finds.length && (
          <p className="text-xs leading-4.5 tabular text-ink-50">
            The first {finds.length} of {details.total} are listed. All of them are hidden.
          </p>
        )}
      </div>
    </Dialog>
  )
}

function FindRow({ find, onChange }: { find: KnowledgeFind; onChange: (hidden: boolean | null) => void }) {
  const kind = kindOf(find.kind)
  const Icon = kind.icon
  return (
    <li className="flex items-center gap-3 px-3.5 py-2.5">
      <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-paper-deep text-ink-soft">
        <Icon className="size-3.5" strokeWidth={2} aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm leading-5 break-words text-ink-soft">
          {find.before}
          <mark className={find.hidden ? 'rounded-sm bg-green-wash px-0.5 font-medium text-green-dark' : 'rounded-sm bg-brass-soft px-0.5 font-medium text-ink'}>{find.value}</mark>
          {find.after}
        </p>
        <p className="text-xs leading-4.5 tabular text-ink-50">{[find.by === 'person' ? 'Hidden by you' : kind.label, find.place, find.times > 1 ? `${find.times} times` : null].filter(Boolean).join(' · ')}</p>
      </div>
      {find.locked ? (
        <span className="shrink-0 text-xs font-medium leading-4.5 text-ink-soft">Always hidden</span>
      ) : (
        <label className="inline-flex shrink-0 items-center gap-1.5 text-xs leading-4.5 text-ink-soft">
          {/* A word the person hid is let go (null); a find of AIOS is switched off and on. */}
          <Switch checked={find.hidden} onCheckedChange={(on) => onChange(find.by === 'person' ? null : on ? null : false)} aria-label={`Hide ${find.value}`} />
          {find.hidden ? 'Hidden' : 'Sent as it is'}
        </label>
      )}
    </li>
  )
}
