import * as React from 'react'
import { Building2, Cloud, Globe, Lock, MonitorSmartphone } from 'lucide-react'
import { useExtras } from '@/lib/extras'
import { cn } from '@/lib/cn'
import { isChatResource, resourceForModel, resourceModels, type Classification, type ProviderType } from '@/lib/types'

/* ---------------- Badge ---------------- */

export type BadgeTone = 'neutral' | 'green' | 'brass' | 'deny' | 'slate' | 'ink'

const tones: Record<BadgeTone, string> = {
  neutral: 'bg-paper-deep text-ink-soft border-transparent',
  green: 'bg-green-tint text-green-dark border-transparent',
  brass: 'bg-brass-tint text-brass-text border-transparent',
  deny: 'bg-deny-tint text-deny border-transparent',
  slate: 'bg-slate-tint text-slate border-transparent',
  ink: 'bg-ink text-paper border-transparent',
}

export function Badge({ tone = 'neutral', className, children, mono, icon }: { tone?: BadgeTone; className?: string; children: React.ReactNode; mono?: boolean; icon?: React.ReactNode }) {
  return (
    <span className={cn('inline-flex h-5 items-center gap-1 rounded-sm border px-1.5 text-2xs font-medium leading-none whitespace-nowrap', mono && 'font-mono tracking-wide', tones[tone], className)}>
      {icon && <span className="[&>svg]:size-3">{icon}</span>}
      {children}
    </span>
  )
}

/* ---------------- Sensitivity chip ---------------- */

/** One note for every label (docs/GLOSSARY.md, "Sensitivity note"). */
const SENSITIVITY_NOTE = 'In this version this is a label. All projects stay on this computer.'

/**
 * A project's class as it reads on screen. The stored value `restricted` reads Sensitive (Security
 * levels D7, B17): RESTRICTED then means one thing in AIOS, the level of My secure knowledge.
 */
export const CLASS_META: Record<Classification, { label: string; short: string; icon: React.ComponentType<{ className?: string }>; summary: string; detail: string }> = {
  restricted: {
    label: 'Sensitive',
    short: 'Sensitive',
    icon: Lock,
    summary: 'For your eyes only. The default.',
    detail: SENSITIVITY_NOTE,
  },
  internal: {
    label: 'Internal',
    short: 'Internal',
    icon: Building2,
    summary: 'Fine to share inside your organisation.',
    detail: SENSITIVITY_NOTE,
  },
  public: {
    label: 'Public',
    short: 'Public',
    icon: Globe,
    summary: 'Nothing sensitive.',
    detail: SENSITIVITY_NOTE,
  },
}

export function ClassChip({ value, size = 'sm', className, labelled = true }: { value: Classification; size?: 'xs' | 'sm' | 'md'; className?: string; labelled?: boolean }) {
  const meta = CLASS_META[value]
  const Icon = meta.icon
  const toneClass =
    value === 'restricted'
      ? 'bg-green text-white border-green'
      : value === 'internal'
        ? 'bg-brass-soft text-brass-text border-brass/50'
        : 'bg-slate-soft text-slate border-slate/35'
  const sizeClass = size === 'xs' ? 'h-4.5 px-1 text-2xs gap-0.5 [&>svg]:size-2.5' : size === 'sm' ? 'h-5 px-1.5 text-2xs gap-1 [&>svg]:size-3' : 'h-6 px-2 text-xs gap-1.5 [&>svg]:size-3.5'
  return (
    <span className={cn('inline-flex shrink-0 items-center rounded-sm border font-medium leading-none tracking-[0.01em] whitespace-nowrap', toneClass, sizeClass, className)} title={`${meta.label}: ${meta.summary}`}>
      <Icon aria-hidden />
      {labelled ? meta.label : <span className="sr-only">{meta.label}</span>}
    </span>
  )
}

/* ---------------- Security level (My secure knowledge) ---------------- */

export type SecurityLevel = 'top_secret' | 'secret' | 'confidential' | 'restricted' | 'general_release'

/** Strictest first, as the picker lists them (Security levels F1). */
export const LEVELS: SecurityLevel[] = ['top_secret', 'secret', 'confidential', 'restricted', 'general_release']

/**
 * The five levels and the words on screen (Security levels section 04). The marks follow the
 * colours of section 02: green for what stays, brass for what leaves with care, slate for what is
 * open; TOP SECRET is dark. The levels are the person's or the organisation's own marking (R16).
 */
export const LEVEL_META: Record<SecurityLevel, { label: string; words: string; tone: string }> = {
  top_secret: { label: 'TOP SECRET', words: 'Only the AI on this computer, and only when you choose the document.', tone: 'bg-ink text-paper border-ink' },
  secret: { label: 'SECRET', words: 'Only the AI on this computer.', tone: 'bg-green text-white border-green' },
  confidential: { label: 'CONFIDENTIAL', words: 'Also your organisation\u2019s own AI server.', tone: 'bg-green-tint text-green-dark border-green/35' },
  restricted: { label: 'RESTRICTED', words: 'Also linked AI models, with private details hidden.', tone: 'bg-brass-soft text-brass-text border-brass/50' },
  general_release: { label: 'GENERAL RELEASE', words: 'Also linked AI models, with names sent as written.', tone: 'bg-slate-soft text-slate border-slate/35' },
}

/** The rank of a level: higher is stricter. A level the window does not know counts as SECRET (C20). */
export function levelRank(level: string | null | undefined): number {
  const i = LEVELS.indexOf((level ?? 'secret') as SecurityLevel)
  return LEVELS.length - 1 - (i < 0 ? 1 : i)
}

/** How a stored level reads on screen. A level the window does not know reads SECRET (C20). */
export function levelLabel(level: unknown): string {
  return typeof level === 'string' && level in LEVEL_META ? LEVEL_META[level as SecurityLevel].label : LEVEL_META.secret.label
}

/** The mark of a level (Security levels B16): a short monospace chip in the level's colour. */
export function LevelChip({ level, size = 'sm', className, locked }: { level: SecurityLevel; size?: 'xs' | 'sm'; className?: string; /** Held there by the organisation (F13). */ locked?: boolean }) {
  const meta = LEVEL_META[level] ?? LEVEL_META.secret
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center gap-1 rounded-sm border font-mono font-medium leading-none tracking-[0.06em] whitespace-nowrap',
        size === 'xs' ? 'h-4.5 px-1 text-[0.625rem]' : 'h-5 px-1.5 text-2xs',
        meta.tone,
        className,
      )}
      title={`${meta.label}: ${meta.words}`}
    >
      {locked && <Lock className="size-2.5" aria-label="Set by your organisation" />}
      {meta.label}
    </span>
  )
}

/* ---------------- Where it runs ---------------- */

export function ProviderBadge({ provider, model, size = 'sm', className, muted }: { provider: ProviderType; model?: string; size?: 'sm' | 'md'; className?: string; muted?: boolean }) {
  const isLocal = provider === 'local'
  const isResource = provider === 'resource'
  const linked = useExtras((s) => resourceForModel(s.linkedResources, model) ?? s.linkedResources.find(isChatResource))
  const label = isLocal ? 'This computer' : isResource ? (linked?.name ?? 'Linked AI model') : 'Company server'
  // A linked cloud model is named as the person picked it ("Claude Sonnet 5.5"), not by its id.
  const shown = isResource && linked && model ? (resourceModels(linked).find((m) => m.id === model)?.name ?? model) : model
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-sm border font-medium leading-none whitespace-nowrap',
        size === 'sm' ? 'h-5 px-1.5 text-2xs' : 'h-6 px-2 text-xs',
        isLocal ? 'border-green/25 bg-green-wash text-green-dark' : 'border-ink/20 bg-paper-deep text-ink',
        muted && 'opacity-80',
        className,
      )}
      title={isLocal ? 'Where it ran: this computer' : isResource ? 'Where it ran: a cloud AI model you linked' : 'Where it ran: the company server'}
    >
      {isLocal ? <MonitorSmartphone className="size-3" aria-hidden /> : isResource ? <Cloud className="size-3" aria-hidden /> : <Building2 className="size-3" aria-hidden />}
      <span>{label}</span>
      {shown && (
        <>
          <span className="opacity-40">·</span>
          <span className="font-normal">{shown}</span>
        </>
      )}
    </span>
  )
}

/* ---------------- Status dot ---------------- */

export type DotTone = 'green' | 'brass' | 'deny' | 'neutral' | 'ink'

export function StatusDot({ tone, pulse, className, label }: { tone: DotTone; pulse?: boolean; className?: string; label?: string }) {
  const color = { green: 'bg-green', brass: 'bg-brass', deny: 'bg-deny', neutral: 'bg-ink-30', ink: 'bg-ink' }[tone]
  return (
    <span className={cn('relative inline-flex size-2 shrink-0', className)} aria-label={label} role={label ? 'img' : undefined}>
      {pulse && <span className={cn('absolute inline-flex size-full animate-ping rounded-full opacity-60', color)} />}
      <span className={cn('relative inline-flex size-2 rounded-full', color)} />
    </span>
  )
}
