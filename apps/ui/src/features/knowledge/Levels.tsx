import { useEffect, useState } from 'react'
import { Check, ChevronDown, Info, Lock } from 'lucide-react'
import type { KnowledgeCollectionInfo, SecurityLevels } from '@aios/bridge-contract'
import type { KnowledgeDoc } from '@/lib/types'
import { cn } from '@/lib/cn'
import { pluralise } from '@/lib/format'
import { api } from '@/lib/api'
import { LEVELS, LEVEL_META, LevelChip, levelRank, type SecurityLevel } from '@/components/ui/chips'
import { ConfirmDialog, Dialog, Menu, MenuContent, MenuLabel, MenuTrigger, Popover, PopoverContent, PopoverTrigger } from '@/components/ui/overlays'
import { DropdownMenu as RMenu } from 'radix-ui'
import { Button, IconButton } from '@/components/ui/button'

/**
 * Security levels in My secure knowledge (Security levels spec v1.0, F1 to F5, F13). A level is
 * set on a collection and its documents carry it (D2); one document can be raised above it, never
 * set below it (R13). Raising takes effect at once; lowering asks first (D5, R12). What the person
 * sees here is checked again by the backend, which alone decides (B1).
 */

/** Until the backend answers whether documents may go to linked AI models (C19). */
const NOT_YET = 'AIOS is checking whether this can be chosen.'
const FALLBACK: SecurityLevels = {
  levels: LEVELS.map((level) => ({
    level,
    label: LEVEL_META[level].label,
    words: LEVEL_META[level].words,
    choosable: level !== 'restricted' && level !== 'general_release',
    why_not: level === 'restricted' || level === 'general_release' ? NOT_YET : null,
  })),
  lowest: null,
}

/** The five levels, which can be chosen and why not (asked once a screen). */
export function useSecurityLevels(): SecurityLevels {
  const [levels, setLevels] = useState<SecurityLevels>(FALLBACK)
  useEffect(() => {
    let live = true
    void api.knowledge.levels().then((out) => {
      if (live && out) setLevels(out)
    })
    return () => {
      live = false
    }
  }, [])
  return levels
}

/** Whether a level lets documents go to linked AI models. The organisation can shut that door:
 * the level can then not be chosen. The backend decides again for each question. */
export const levelLeaves = (levels: SecurityLevels, level: SecurityLevel): boolean =>
  (level === 'restricted' || level === 'general_release') && levels.levels.some((l) => l.level === level && l.choosable)

/** Whether parts of this document may go to a linked AI model, as far as the window knows. */
export const mayLeave = (levels: SecurityLevels, d: KnowledgeDoc): boolean => !!d.level && levelLeaves(levels, d.level) && !!d.private?.checked && d.private.stays.length === 0

/**
 * The level a collection shows (F1, F6): the one the backend gives it, which already holds the
 * organisation's lowest level (C17). Until the collections load, the level of a document that was
 * not raised (it has the collection's), else the lowest level of its documents, as a document is
 * never below its collection (R13); SECRET when it has none (B3).
 */
export function collectionLevelOf(info: KnowledgeCollectionInfo | undefined, docs: readonly { level?: SecurityLevel | null; own_level?: SecurityLevel | null }[]): SecurityLevel {
  if (info?.level) return info.level
  const followsIt = docs.find((d) => !d.own_level && d.level)?.level
  if (followsIt) return followsIt
  return docs.reduce<SecurityLevel | null>((low, d) => (d.level && (!low || levelRank(d.level) < levelRank(low)) ? d.level : low), null) ?? 'secret'
}

/** The fixed lines of section 04. */
export const LEVEL_LINES = {
  topSecretAuto: 'Auto never uses it. Choose its documents under Use my knowledge.',
  organisation: (lowest: SecurityLevel) => `Your organisation keeps documents at ${LEVEL_META[lowest].label} or above.`,
  stays: (level: SecurityLevel) => `This answer is ${LEVEL_META[level].label}, so it stays on this computer.`,
  autoAgain: 'Auto can use this collection again.',
}

/**
 * The line after a collection leaves TOP SECRET (F4, C1): Auto keeps the setting the person gave
 * it, so when that is on, say that Auto can use the collection again. Null otherwise, and on the
 * first load (no change).
 */
export function autoAgainLine(before: SecurityLevel | undefined, after: SecurityLevel, autoUse: boolean): string | null {
  return before === 'top_secret' && after !== 'top_secret' && autoUse ? LEVEL_LINES.autoAgain : null
}

interface Option {
  level: SecurityLevel
  choosable: boolean
  why: string | null
}

function LevelList({ options, current, onPick, sameAs, inMenu }: { options: Option[]; current: SecurityLevel | null; onPick: (level: SecurityLevel | null) => void; /** A document's first choice: back to its collection's level. */ sameAs?: SecurityLevel; /** Items of a menu; otherwise buttons in a window. */ inMenu?: boolean }) {
  const Row = inMenu ? MenuRow : ButtonRow
  return (
    <div className="flex flex-col gap-0.5" role="group" aria-label="Security level">
      {sameAs && (
        <Row selected={current === null} onPick={() => onPick(null)} disabled={false}>
          <span className="text-sm font-medium text-ink">Same as the collection</span>
          <LevelChip level={sameAs} size="xs" />
        </Row>
      )}
      {options.map((o) => (
        <Row key={o.level} selected={current === o.level} disabled={!o.choosable} onPick={() => onPick(o.level)}>
          <LevelChip level={o.level} />
          <span className="min-w-0 flex-1">
            <span className={cn('block text-sm leading-5', o.choosable ? 'text-ink' : 'text-ink-50')}>{LEVEL_META[o.level].words}</span>
            {o.why && (
              <span className="mt-0.5 flex items-center gap-1 text-xs leading-4.5 text-ink-50">
                <Lock className="size-3 shrink-0" aria-hidden />
                {o.why}
              </span>
            )}
          </span>
        </Row>
      ))}
    </div>
  )
}

interface RowProps {
  selected: boolean
  disabled: boolean
  onPick: () => void
  children: React.ReactNode
}

const ROW = 'flex w-full select-none items-start gap-2.5 rounded-sm px-2 py-1.5 text-left outline-none'
const Tick = ({ on }: { on: boolean }) => <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center text-green">{on && <Check className="size-3.5" aria-label="Chosen" />}</span>

function MenuRow({ selected, disabled, onPick, children }: RowProps) {
  return (
    <RMenu.CheckboxItem checked={selected} disabled={disabled} onSelect={onPick} className={cn(ROW, 'cursor-pointer data-[highlighted]:bg-paper-deep data-[disabled]:cursor-default')}>
      <Tick on={selected} />
      {children}
    </RMenu.CheckboxItem>
  )
}

function ButtonRow({ selected, disabled, onPick, children }: RowProps) {
  return (
    <button type="button" aria-pressed={selected} disabled={disabled} onClick={onPick} className={cn(ROW, 'hover:bg-paper-deep focus-visible:ring-2 focus-visible:ring-green/40 disabled:cursor-default disabled:hover:bg-transparent')}>
      <Tick on={selected} />
      {children}
    </button>
  )
}

export const optionsFor = (levels: SecurityLevels, floor?: SecurityLevel): Option[] =>
  levels.levels.map((l) => {
    const below = floor !== undefined && levelRank(l.level) < levelRank(floor)
    return {
      level: l.level,
      choosable: l.choosable && !below,
      why: below ? 'Never below its collection. To lower documents, lower the collection.' : (l.why_not ?? null),
    }
  })

/** What lowering asks (F3, C9): what the new level allows, and for how many documents. */
function LowerDialog({ open, onOpenChange, to, documents, where, onConfirm }: { open: boolean; onOpenChange: (open: boolean) => void; to: SecurityLevel | null; documents: number; where: string; onConfirm: () => void }) {
  const level = to ?? 'secret'
  const leaves = level === 'restricted' || level === 'general_release'
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Lower ${where} to ${LEVEL_META[level].label}?`}
      description={`${LEVEL_META[level].label}: ${LEVEL_META[level].words} This applies to ${pluralise(documents, 'document')}. Answers and saved results made earlier keep their level.${leaves ? ' A Sensitive project still sends nothing from these documents.' : ''}`}
      confirmLabel="Lower the level"
      onConfirm={onConfirm}
    >
      {leaves && (
        <ul className="flex list-disc flex-col gap-1.5 pl-4 text-sm leading-5 text-ink-soft">
          <li>AIOS hides the private details it recognises. The rest of the text is sent. AIOS can miss one.</li>
          {level === 'general_release' && <li>Names of people, companies and places are sent as they are written.</li>}
          <li>Nothing is sent now. AIOS asks before each question, and Review shows the text.</li>
          <li>AIOS checks the documents on this computer first. Any with a password, a key or health details stays here until you release it.</li>
        </ul>
      )}
    </ConfirmDialog>
  )
}

/** Documents with an own level that can matter: GENERAL RELEASE, the lowest, never restricts. */
const withOwn = (docs: readonly KnowledgeDoc[]) => docs.filter((d) => d.own_level && levelRank(d.own_level) > 0)

/**
 * Asked when a collection with documents that have their own level changes. Each keeps it unless the
 * person removes it, one document at a time; there is no way to remove them all at once.
 */
function OwnLevelsDialog({ open, onOpenChange, name, to, docs, removed, onRemoved, confirmLabel, onConfirm }: { open: boolean; onOpenChange: (open: boolean) => void; name: string; to: SecurityLevel; docs: KnowledgeDoc[]; removed: ReadonlySet<string>; onRemoved: (ids: Set<string>) => void; confirmLabel: string; onConfirm: () => void }) {
  const redundant = docs.filter((d) => levelRank(d.own_level) <= levelRank(to))
  const stricter = docs.filter((d) => levelRank(d.own_level) > levelRank(to))
  const toggle = (id: string) => {
    const next = new Set(removed)
    if (!next.delete(id)) next.add(id)
    onRemoved(next)
  }
  const list = (title: string, items: KnowledgeDoc[]) =>
    items.length > 0 && (
      <section className="mb-4">
        <h4 className="text-sm font-medium leading-5 text-ink">{title}</h4>
        <ul className="mt-1.5 divide-y divide-line-soft border-y border-line-soft">
          {items.map((d) => (
            <li key={d.id} className="flex items-center gap-2.5 py-1.5">
              <span className="min-w-0 flex-1 truncate text-sm leading-5 text-ink" title={d.name}>
                {d.name}
              </span>
              {removed.has(d.id) && <span className="text-xs leading-4.5 text-ink-soft">Will be removed</span>}
              <LevelChip level={d.own_level!} size="xs" className={cn(removed.has(d.id) && 'line-through opacity-60')} />
              <Button size="sm" variant="ghost" aria-label={`${removed.has(d.id) ? 'Keep' : 'Remove'} the own level of ${d.name}`} onClick={() => toggle(d.id)}>
                {removed.has(d.id) ? 'Keep' : 'Remove'}
              </Button>
            </li>
          ))}
        </ul>
      </section>
    )
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      width="md"
      title={`${pluralise(docs.length, 'document')} in ${name} ${docs.length === 1 ? 'has its' : 'have their'} own security level`}
      description="Own levels are kept unless you remove them here, one by one. A document without one follows its collection."
      confirmLabel={removed.size ? `Remove ${removed.size} and ${confirmLabel}` : `Keep all and ${confirmLabel}`}
      onConfirm={onConfirm}
      extra={removed.size > 0 && <Button variant="ghost" onClick={() => onRemoved(new Set())}>Keep all</Button>}
    >
      {list(`Redundant with ${LEVEL_META[to].label}, but counts again if the collection is lowered`, redundant)}
      {list(`More restrictive than ${LEVEL_META[to].label}`, stricter)}
    </ConfirmDialog>
  )
}

/** Beside a document whose own level its collection has reached: it does nothing now, and may later. */
export function RedundantLevel({ doc, collectionLevel }: { doc: KnowledgeDoc; collectionLevel: SecurityLevel }) {
  const [open, setOpen] = useState(false)
  const own = withOwn([doc])[0]?.own_level
  if (!own || levelRank(own) > levelRank(collectionLevel)) return null
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <IconButton label={`Own security level of ${doc.name}`} size="sm">
          <Info />
        </IconButton>
      </PopoverTrigger>
      <PopoverContent align="start">
        <p className="text-sm leading-5 text-ink-soft">
          This document has its own security level, {LEVEL_META[own].label}. It is redundant with the collection&apos;s level, {LEVEL_META[collectionLevel].label}, but will matter again if the collection is lowered. Keep or remove it?
        </p>
        <div className="mt-3 flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => void api.knowledge.setDocLevel(doc.id, null).then((done) => done && setOpen(false))}>
            Remove
          </Button>
          <Button size="sm" onClick={() => setOpen(false)}>
            Keep
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/**
 * The level of a collection, beside Used by Auto (F1). Raising is one click (F2); lowering opens
 * a window first (F3). Documents with their own level are shown first, and keep it. Levels below the organisation's lowest one show a lock and why (F13).
 */
export function CollectionLevel({ name, level, docs, documents, locked, onChanged }: { name: string; level: SecurityLevel; docs: readonly KnowledgeDoc[]; documents: number; /** Held above its own level by the organisation (C17). */ locked?: boolean; onChanged?: () => void }) {
  const levels = useSecurityLevels()
  const [asking, setAsking] = useState<{ to: SecurityLevel; step: 'own' | 'lower' } | null>(null)
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set())
  const own = withOwn(docs)
  const isLower = (to: SecurityLevel) => levelRank(to) < levelRank(level)
  const change = async (to: SecurityLevel, remove: string[]) => {
    setAsking(null)
    const done = remove.length ? api.knowledge.setCollectionLevel(name, to, true, remove) : isLower(to) ? api.knowledge.setCollectionLevel(name, to, true) : api.knowledge.setCollectionLevel(name, to)
    if (await done) onChanged?.()
  }
  const pick = (to: SecurityLevel | null) => {
    if (!to || to === level) return
    setRemoved(new Set())
    if (own.length) setAsking({ to, step: 'own' })
    else if (isLower(to)) setAsking({ to, step: 'lower' })
    else void change(to, [])
  }
  // A document that keeps an own level as strict as today's is not lowered.
  const unchanged = own.filter((d) => !removed.has(d.id) && levelRank(d.own_level) >= levelRank(level)).length
  return (
    <>
      <Menu>
        <MenuTrigger asChild>
          <button type="button" className="inline-flex items-center gap-1.5 rounded-sm text-xs leading-4.5 text-ink-soft outline-none focus-visible:ring-2 focus-visible:ring-green/40" aria-label={`Security level of ${name}: ${LEVEL_META[level].label}`}>
            <span className="sr-only @md:not-sr-only">Security level</span>
            <LevelChip level={level} locked={locked} />
            <ChevronDown className="size-3 text-ink-50" aria-hidden />
          </button>
        </MenuTrigger>
        <MenuContent align="start" className="w-[26rem] max-w-[calc(100vw-2rem)]">
          <MenuLabel>Security level</MenuLabel>
          <LevelList inMenu options={optionsFor(levels)} current={level} onPick={pick} />
          <p className="px-2 pb-1.5 pt-2 text-xs leading-4.5 text-ink-50">
            Raising takes effect at once. Lowering asks first.
            {levels.lowest ? ` ${LEVEL_LINES.organisation(levels.lowest)}` : ''}
          </p>
        </MenuContent>
      </Menu>
      {asking && (
        <OwnLevelsDialog
          open={asking.step === 'own'}
          onOpenChange={(o) => !o && setAsking(null)}
          name={name}
          to={asking.to}
          docs={own}
          removed={removed}
          onRemoved={setRemoved}
          confirmLabel={isLower(asking.to) ? 'continue' : 'raise the collection'}
          onConfirm={() => (isLower(asking.to) ? setAsking({ to: asking.to, step: 'lower' }) : void change(asking.to, [...removed]))}
        />
      )}
      <LowerDialog open={asking?.step === 'lower'} onOpenChange={(o) => !o && setAsking(null)} to={asking?.to ?? null} documents={documents - unchanged} where={name} onConfirm={() => asking && void change(asking.to, [...removed])} />
    </>
  )
}

/**
 * One document raised above its collection (F5): chosen from its row. Its level then shows beside
 * its name. Same as the collection puts it back, after asking (a lowering, R12).
 */
export function DocLevelDialog({ open, onOpenChange, docId, name, collectionLevel, own }: { open: boolean; onOpenChange: (open: boolean) => void; docId: string; name: string; collectionLevel: SecurityLevel; own: SecurityLevel | null }) {
  const levels = useSecurityLevels()
  const current = own
  const [lowering, setLowering] = useState<{ to: SecurityLevel | null } | null>(null)
  const effective = current && levelRank(current) > levelRank(collectionLevel) ? current : collectionLevel
  const pick = async (to: SecurityLevel | null) => {
    const after = to ?? collectionLevel
    if (to === current) return
    if (levelRank(after) < levelRank(effective)) {
      setLowering({ to })
      return
    }
    if (await api.knowledge.setDocLevel(docId, to)) onOpenChange(false)
  }
  const lower = async () => {
    const to = lowering?.to ?? null
    setLowering(null)
    if (await api.knowledge.setDocLevel(docId, to, true)) onOpenChange(false)
  }
  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange} title="Security level" description={`${name}. A document can be raised above its collection, never set below it.`} footer={<Button variant="ghost" onClick={() => onOpenChange(false)}>Close</Button>}>
        <LevelList options={optionsFor(levels, collectionLevel)} current={current} sameAs={collectionLevel} onPick={(to) => void pick(to)} />
        <p className="mt-3 text-xs leading-4.5 text-ink-50">Raising takes effect at once. Lowering asks first.</p>
      </Dialog>
      <LowerDialog open={lowering !== null} onOpenChange={(o) => !o && setLowering(null)} to={lowering?.to ?? collectionLevel} documents={1} where={name} onConfirm={() => void lower()} />
    </>
  )
}
