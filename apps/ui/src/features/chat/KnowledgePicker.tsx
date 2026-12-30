import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { LibraryBig, MonitorSmartphone, Search, X } from 'lucide-react'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { useStore } from '@/lib/store'
import { LevelChip, LEVEL_META } from '@/components/ui/chips'
import { pluralise } from '@/lib/format'
import type { KnowledgeCollectionInfo } from '@aios/bridge-contract'
import type { KnowledgeDoc } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/fields'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/overlays'
import { DocIcon } from '@/features/search/DocIcon'
import { collectionLevelOf, mayLeave, useSecurityLevels } from '@/features/knowledge/Levels'
import { useChosenDocuments, useKnowledgeMode, useKnowledgeUse, type KnowledgeMode } from './knowledgeUse'

const MODES: { value: KnowledgeMode; label: string; line: string }[] = [
  { value: 'auto', label: 'Auto', line: 'AIOS finds the documents in your whole library when a question needs them.' },
  { value: 'chosen', label: 'Chosen files', line: 'Only the documents you choose below are used.' },
  { value: 'off', label: 'Off', line: 'No documents are used.' },
]

/** Use my knowledge: Auto, Chosen files or Off (whole-library spec F1). Auto is the default. */
function ModeSwitch({ conversationId }: { conversationId: string }) {
  const mode = useKnowledgeMode(conversationId)
  const line = MODES.find((m) => m.value === mode)?.line
  return (
    <div className="mt-2">
      <div role="radiogroup" aria-label="Use my knowledge" className="inline-flex rounded-md border border-line-control bg-white p-0.5">
        {MODES.map((m) => (
          <button
            key={m.value}
            type="button"
            role="radio"
            aria-checked={mode === m.value}
            onClick={() => useKnowledgeUse.getState().setMode(conversationId, m.value)}
            className={cn(
              'h-6.5 rounded-sm px-2.5 text-xs font-medium transition-colors duration-(--duration-micro)',
              mode === m.value ? 'bg-green text-white' : 'text-ink-soft hover:bg-ink-6 hover:text-ink',
            )}
          >
            {m.label}
          </button>
        ))}
      </div>
      <p className="mt-1.5 text-xs leading-4.5 text-ink-50">{line}</p>
    </div>
  )
}

const quietLink = 'rounded-xs font-medium text-green underline-offset-4 hover:underline'

/**
 * "Use my knowledge": a quiet button in the message box that opens the list of documents ready to use.
 * Choosing documents sends nothing and changes nothing in the message; it marks what the questions in this conversation are asked with.
 */
export function KnowledgeButton({ conversationId, disabled, onCompanyServer }: { conversationId: string; disabled?: boolean; /** Documents are used only in conversations that run on this computer. */ onCompanyServer?: boolean }) {
  const { ready, chosen, total } = useChosenDocuments(conversationId)
  const mode = useKnowledgeMode(conversationId)
  const [openHere, setOpen] = useState(false)
  // Opened from the + button's From My secure knowledge (Files in a conversation F11) too.
  const fromPlus = useKnowledgeUse((s) => s.picker === conversationId)
  const open = openHere || fromPlus
  const close = () => {
    setOpen(false)
    if (fromPlus) useKnowledgeUse.getState().openPicker(null)
  }
  const [query, setQuery] = useState('')
  const count = onCompanyServer || mode !== 'chosen' ? 0 : chosen.length
  const modeLabel = mode === 'auto' ? 'Auto' : mode === 'off' ? 'Off' : null

  const q = query.trim().toLowerCase()
  const groups = useMemo(() => {
    const shown = q ? ready.filter((d) => d.name.toLowerCase().includes(q) || d.collection.toLowerCase().includes(q)) : ready
    const byFolder = new Map<string, KnowledgeDoc[]>()
    for (const d of shown) byFolder.set(d.collection, [...(byFolder.get(d.collection) ?? []), d])
    return [...byFolder.entries()]
  }, [ready, q])
  // Security levels F6: each collection shows the level the backend gives it, read when the list
  // opens (a guess from its documents only until then; R13).
  const [infos, setInfos] = useState<Record<string, KnowledgeCollectionInfo>>({})
  useEffect(() => {
    if (!open) return
    let live = true
    void api.knowledge.collections().then((list) => {
      if (live) setInfos(Object.fromEntries(list.map((c) => [c.name, c])))
    })
    return () => {
      live = false
    }
  }, [open])
  const folderLevel = (folder: string, docs: KnowledgeDoc[]) => collectionLevelOf(infos[folder], docs)

  const notReady = total - ready.length
  // On a linked AI model, the documents that may not leave say so (Document masking F8).
  const onLinked = useStore((s) => s.conversations.find((c) => c.id === conversationId)?.current_provider === 'resource')
  const levels = useSecurityLevels()
  const toggle = (id: string) => useKnowledgeUse.getState().toggle(conversationId, id)
  const openLibrary = (
    <Link to="/knowledge" className={quietLink} onClick={close}>
      Open My secure knowledge
    </Link>
  )

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) {
          setQuery('')
          if (fromPlus) useKnowledgeUse.getState().openPicker(null)
        }
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={count ? `Use my knowledge. ${pluralise(count, 'document')} chosen.` : `Use my knowledge${modeLabel && !onCompanyServer ? `: ${modeLabel}` : ''}`}
          className={cn(
            'inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors duration-(--duration-micro) hover:bg-ink-6 hover:text-ink disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:bg-transparent data-[state=open]:bg-ink-6 data-[state=open]:text-ink',
            count ? 'text-green-dark' : 'text-ink-soft',
          )}
        >
          <LibraryBig className="size-3.5 shrink-0" />
          <span className="sr-only @[560px]:not-sr-only">Use my knowledge</span>
          {!onCompanyServer && modeLabel && <span className={cn('text-2xs font-semibold leading-none', mode === 'auto' ? 'text-green-dark' : 'text-ink-50')}>{modeLabel}</span>}
          {count > 0 && <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-green px-1 text-2xs font-semibold leading-none text-white tabular">{count}</span>}
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" align="start" className="w-[min(24rem,calc(100vw-2rem))] p-0">
        <div className="px-3.5 pt-3 pb-3">
          <div className="text-sm font-semibold leading-5 text-ink">Use my knowledge</div>
          {onCompanyServer ? (
            <p className="mt-1 text-sm leading-5 text-ink-soft">This conversation runs on the company server. Documents from My secure knowledge are used only in conversations on this computer.</p>
          ) : total === 0 ? (
            <>
              <p className="mt-1 text-sm leading-5 text-ink-soft">You have not added any documents yet. Add them in My secure knowledge and they are listed here.</p>
              <Button size="sm" asChild className="mt-3">
                <Link to="/knowledge" onClick={close}>
                  Open My secure knowledge
                </Link>
              </Button>
            </>
          ) : ready.length === 0 ? (
            <>
              <p className="mt-1 text-sm leading-5 text-ink-soft">None of your documents is ready to use yet. They are listed here once AIOS has read them.</p>
              <Button size="sm" asChild className="mt-3">
                <Link to="/knowledge" onClick={close}>
                  Open My secure knowledge
                </Link>
              </Button>
            </>
          ) : (
            <p className="mt-0.5 text-xs leading-4.5 text-ink-50">Choose the documents the AI should use in this conversation. {onLinked ? 'AIOS asks before any part of them is sent.' : 'They stay on this computer.'}</p>
          )}
          {!onCompanyServer && total > 0 && <ModeSwitch conversationId={conversationId} />}
        </div>

        {!onCompanyServer && ready.length > 0 && (
          <>
            <div className="relative px-3.5 pb-2">
              <Search className="pointer-events-none absolute left-6 top-2 size-3.5 text-ink-50" strokeWidth={1.75} aria-hidden />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Find a document"
                aria-label="Find a document"
                autoComplete="off"
                spellCheck={false}
                className="h-7.5 w-full rounded-md border border-line-control bg-white pl-8 pr-2.5 text-sm text-ink transition-[border-color,box-shadow] duration-(--duration-micro) placeholder:text-ink-50 hover:border-line-strong focus:border-green focus:outline-none focus:ring-2 focus:ring-green/20"
              />
            </div>

            <div className="max-h-64 overflow-y-auto border-t border-line-soft px-1.5 py-1.5" role="group" aria-label="Documents ready to use">
              {groups.length === 0 ? (
                <p className="px-2 py-3 text-sm leading-5 text-ink-soft">No document or folder has that name.</p>
              ) : (
                groups.map(([folder, docs]) => (
                  <div key={folder} role="group" aria-label={folder}>
                    <div className="flex items-center gap-2 px-2 pb-1 pt-2">
                      <span className="label-mono min-w-0 truncate">{folder}</span>
                      <LevelChip level={folderLevel(folder, docs)} size="xs" />
                    </div>
                    {docs.map((d) => {
                      const picked = chosen.some((c) => c.id === d.id)
                      return (
                        <label key={d.id} className={cn('flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 transition-colors duration-(--duration-micro) hover:bg-paper-deep', picked && 'bg-green-wash hover:bg-green-soft')}>
                          <Checkbox checked={picked} onCheckedChange={() => toggle(d.id)} />
                          <DocIcon kind={d.kind} className="size-4 shrink-0 text-ink-50" />
                          <span className="min-w-0 flex-1">
                            <span className="flex min-w-0 items-center gap-1.5">
                              <span className="min-w-0 truncate text-sm leading-5 text-ink">{d.name}</span>
                              {d.own_level && d.level && d.level !== folderLevel(folder, docs) && <LevelChip level={d.level} size="xs" />}
                            </span>
                            <span className="block truncate text-xs leading-4.5 text-ink-50 tabular">{[d.kind, d.pages ? pluralise(d.pages, 'page') : null, onLinked && !mayLeave(levels, d) ? 'This computer only' : null].filter(Boolean).join(' · ')}</span>
                          </span>
                        </label>
                      )
                    })}
                  </div>
                ))
              )}
            </div>

            {notReady > 0 && (
              <p className="border-t border-line-soft px-3.5 py-2 text-xs leading-4.5 text-ink-50">
                {notReady === 1 ? '1 more document is not ready to use.' : `${notReady} more documents are not ready to use.`} {openLibrary}
              </p>
            )}

            <div className="flex min-h-10 items-center justify-between gap-3 border-t border-line-soft bg-paper-raised px-3.5 py-1.5">
              <span className="text-xs leading-4.5 text-ink-soft tabular" aria-live="polite">
                {chosen.length ? `${pluralise(chosen.length, 'document')} chosen` : 'None chosen'}
              </span>
              <span className="flex items-center gap-1">
                {chosen.length > 0 && (
                  <Button size="sm" variant="ghost" onClick={() => useKnowledgeUse.getState().setChosen(conversationId, [])}>
                    Clear
                  </Button>
                )}
                <Button size="sm" onClick={close}>
                  Done
                </Button>
              </span>
            </div>
          </>
        )}
      </PopoverContent>
    </Popover>
  )
}

/** The chosen documents, above the message box: "Using 2 documents", each one removable. */
export function KnowledgeChips({ conversationId }: { conversationId: string }) {
  const { chosen } = useChosenDocuments(conversationId)
  const mode = useKnowledgeMode(conversationId)
  const provider = useStore((s) => s.conversations.find((c) => c.id === conversationId)?.current_provider)
  const levels = useSecurityLevels()
  if (mode !== 'chosen' || chosen.length === 0) return null
  // Security levels F7: on another AI model, a document that may not go there says it stays here.
  // To a linked one its level and private details decide; to the company server none goes.
  const stays = (d: KnowledgeDoc) => !!provider && provider !== 'local' && !(provider === 'resource' && mayLeave(levels, d))
  return (
    <div className="flex animate-fade flex-wrap items-center gap-x-2 gap-y-1.5 border-b border-line-soft px-3 py-2">
      <span className="inline-flex items-center gap-1.5 pl-1 text-xs font-medium leading-4.5 text-ink-soft">
        <LibraryBig className="size-3.5 shrink-0 text-green" aria-hidden />
        Using {pluralise(chosen.length, 'document')}
      </span>
      <ul className="contents" aria-label="Documents this conversation is using">
        {chosen.map((d) => {
          return (
            <li key={d.id} className="inline-flex h-6 max-w-full items-center gap-1 rounded-sm border border-line bg-white pl-1.5 pr-0.5 text-xs leading-none text-ink">
              <DocIcon kind={d.kind} className="size-3 shrink-0 text-ink-50" />
              <span className="max-w-56 truncate leading-4.5" title={d.name}>
                {d.name}
              </span>
              {stays(d) && d.level && (
                <span className="inline-flex items-center gap-1 text-2xs text-ink-50" title={`${LEVEL_META[d.level].label}: stays on this computer`}>
                  <LevelChip level={d.level} size="xs" />
                  Stays on this computer
                </span>
              )}
              <button
                type="button"
                onClick={() => useKnowledgeUse.getState().toggle(conversationId, d.id)}
                aria-label={`Stop using ${d.name}`}
                className="inline-flex size-5 shrink-0 items-center justify-center rounded-xs text-ink-50 transition-colors duration-(--duration-micro) hover:bg-ink-6 hover:text-ink"
              >
                <X className="size-3" strokeWidth={2} aria-hidden />
              </button>
            </li>
          )
        })}
      </ul>
      {chosen.some(stays) && (
        <Button size="sm" variant="ghost" leading={<MonitorSmartphone className="size-3.5" />} onClick={() => void api.conversations.moveBack(conversationId)}>
          Answer on this computer
        </Button>
      )}
    </div>
  )
}
