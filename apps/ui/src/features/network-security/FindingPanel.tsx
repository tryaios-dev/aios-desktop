import type { ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { Lock, RefreshCw, Sparkles, X } from 'lucide-react'
import { api } from '@/lib/api'
import { formatDateTime, formatTime, relativeTime } from '@/lib/format'
import { useNetwork, type Explanation, type Recheck } from '@/lib/networkSecurity'
import { useStore } from '@/lib/store'
import type { NetworkFinding } from '@/lib/types'
import { modelLabelById } from '@/lib/words'
import { ArtTile } from '@/components/ui/art'
import { Button, IconButton } from '@/components/ui/button'
import { ProviderBadge } from '@/components/ui/chips'
import { Callout } from '@/components/ui/feedback'
import { KeyValue } from '@/components/ui/layout'
import { Sheet } from '@/components/ui/overlays'
import { Steps } from '@/features/skills/shared'
import { FindingLabelBadge } from './FindingsList'
import type { PanelFact, PanelSubject } from './subject'
import { PORT_MEANS, SUBJECT_ART, YOU_DO_THESE } from './words'

/**
 * One finding, opened from the right like an entry in Activity. In this order: what was seen, when,
 * why it matters, how sure the check is, and what to do. Then, when asked, an explanation from the AI
 * model on this computer, and "Check again".
 *
 * The same panel opens for a line of "What AIOS saw" that led to no finding: the facts, and nothing to do.
 * Nothing here changes the computer. There is no Fix, Block or Turn off: the person does every step.
 * The parent keeps `subject` set while the sheet closes, so the panel never empties mid-slide.
 */
export function FindingPanel({ subject, open, onOpenChange, on }: { subject: PanelSubject | null; open: boolean; onOpenChange: (open: boolean) => void; /** The skill is switched on. */ on: boolean }) {
  const opened = subject?.kind === 'finding' ? subject.finding : null
  // The finding as the last check left it. When a check no longer sees it, the panel keeps what it opened with.
  const live = useNetwork((s) => (opened ? s.findings.find((f) => f.id === opened.id) : undefined))
  const recheck = useNetwork((s) => (opened ? s.rechecks[opened.id] : undefined))
  const explanation = useNetwork((s) => (opened ? s.explanations[opened.id] : undefined))
  const checking = useNetwork((s) => !!s.check)
  const checkingThis = useNetwork((s) => !!opened && s.check?.finding_id === opened.id)

  if (!subject) return null

  if (subject.kind === 'row') {
    return (
      <Sheet open={open} onOpenChange={onOpenChange} width="w-[480px]" bare title={subject.title} description="What the last check read">
        <PanelHeader art={subject.art} title={subject.title} onClose={() => onOpenChange(false)} />
        <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
          <Part title="What was seen" first>
            <Facts facts={subject.facts} />
          </Part>
          {subject.last_seen && (
            <Part title="When">
              <When firstSeen={subject.first_seen ?? null} lastSeen={subject.last_seen} />
            </Part>
          )}
          <p className="mt-6 text-sm leading-5 text-ink-soft">The last check read this and did not flag it. That is not a verdict on it: this skill is not antivirus.</p>
        </div>
      </Sheet>
    )
  }

  const finding = live ?? subject.finding
  const gone = !live

  return (
    <Sheet open={open} onOpenChange={onOpenChange} width="w-[480px]" bare title={finding.sentence} description="A finding from Network security">
      <PanelHeader art={SUBJECT_ART[finding.subject]} title={finding.sentence} above={<FindingLabelBadge label={finding.label} />} onClose={() => onOpenChange(false)} />

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        {gone && recheck?.status === 'gone' && (
          <Callout tone="neutral" compact title={`No longer seen in the check at ${formatTime(recheck.at)}.`} className="mb-5">
            This is what the check before read. It is not kept once you close this panel.
          </Callout>
        )}
        {gone && recheck?.status !== 'gone' && (
          <Callout tone="neutral" compact title="No longer seen in the last check." className="mb-5">
            This is what an earlier check read. It is not kept once you close this panel.
          </Callout>
        )}

        <Part title="What was seen" first>
          <Facts facts={finding.facts} />
        </Part>

        <Part title="When">
          <When firstSeen={finding.first_seen} lastSeen={finding.last_seen} />
        </Part>

        <Part title="Why it matters">
          <p className="text-sm leading-5 text-ink">{finding.why}</p>
        </Part>

        <Part title="How sure">
          <p className="text-sm leading-5 text-ink">
            <span className="font-medium">Certain:</span> {finding.certain}
          </p>
          <p className="mt-1 text-sm leading-5 text-ink">
            <span className="font-medium">Not verified:</span> {finding.not_verified}
          </p>
        </Part>

        <Part title="What to do">
          <Steps items={finding.steps} />
          <p className="mt-3.5 text-sm leading-5 text-ink-soft">{YOU_DO_THESE}</p>
        </Part>

        {!gone && <Explain finding={finding} explanation={explanation} />}
      </div>

      {/* The result line keeps its place above the button, so the footer is the same height in every state. */}
      <div className="border-t border-line-soft px-6 py-4">
        <p className="text-sm leading-5 text-ink-soft" aria-live="polite">
          {recheckWords(recheck, checkingThis, on, gone)}
        </p>
        <div className="mt-2.5">
          {gone ? (
            <Button size="sm" onClick={() => onOpenChange(false)}>
              Close
            </Button>
          ) : (
            <Button size="sm" leading={<RefreshCw className="size-3.5" />} loading={checkingThis} disabled={!on || (checking && !checkingThis)} onClick={() => api.networkSecurity.checkAgain(finding.id)}>
              {checkingThis ? 'Checking…' : 'Check again'}
            </Button>
          )}
        </div>
      </div>
    </Sheet>
  )
}

function recheckWords(recheck: Recheck | undefined, checkingThis: boolean, on: boolean, gone: boolean): string {
  if (checkingThis) return 'Reading this computer again.'
  if (gone) return recheck?.status === 'gone' ? `No longer seen in the check at ${formatTime(recheck.at)}.` : 'No longer seen in the last check.'
  if (!on) return 'Network security is off, so it cannot check again.'
  if (recheck?.status === 'still') return `Still seen in the check at ${formatTime(recheck.at)}.`
  if (recheck?.status === 'failed') return 'That check did not finish. Nothing on this computer was changed.'
  return 'Done a step? Check again to see whether this is still seen.'
}

/* ---------------- Explanation ---------------- */

/**
 * "Explain it plainly". Only the AI model on this computer explains, and only when asked. The words
 * stay in this panel with the finding: it is not a conversation, and there is nothing here to move,
 * share or send. Without an AI model the facts and the steps above are still complete.
 */
function Explain({ finding, explanation }: { finding: NetworkFinding; explanation: Explanation | undefined }) {
  const writingElsewhere = useNetwork((s) => Object.entries(s.explanations).some(([id, e]) => id !== finding.id && e.status === 'writing'))
  const navigate = useNavigate()
  const installed = useStore((s) => s.installedModels)
  const defaultModelId = useStore((s) => s.settings.default_model_id)
  // One answer at a time on this computer: a chat answer or another explanation.
  const busy = useStore((s) => !!s.generation) || writingElsewhere
  const hasModel = installed.length > 0

  if (explanation) {
    const writing = explanation.status === 'writing'
    return (
      <Part title="Explained plainly">
        <div className="rounded-lg border border-line bg-paper-raised px-4 py-3.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-xs leading-4.5 text-ink-50">From the AI on this computer</span>
            <ProviderBadge provider="local" model={modelLabelById(explanation.model_id ?? defaultModelId, installed)} />
          </div>
          {explanation.text ? (
            <p className={writing ? 'caret mt-2.5 text-sm leading-[1.6] text-ink' : 'mt-2.5 text-sm leading-[1.6] text-ink'}>{explanation.text}</p>
          ) : (
            <p className="mt-2.5 text-sm leading-[1.6] text-ink-50">Working on an explanation</p>
          )}
          <span className="sr-only" role="status">
            {writing ? 'Writing the explanation' : 'Explanation ready'}
          </span>
          <p className="mt-3 flex items-center gap-1.5 border-t border-line-soft pt-2.5 text-xs leading-4.5 text-ink-50">
            <Lock className="size-3 shrink-0" aria-hidden />
            Stays on this computer
          </p>
        </div>
        <p className="mt-2 text-xs leading-4.5 text-ink-50">This is not a conversation. The explanation is kept with the finding and deleted with it.</p>
      </Part>
    )
  }

  if (!hasModel) {
    return (
      <Callout
        tone="neutral"
        compact
        className="mt-6"
        action={
          <Button size="sm" variant="ghost" className="-ml-2.5" onClick={() => navigate('/models')}>
            See AI models
          </Button>
        }
      >
        Install an AI model to get an explanation. The facts and the steps above do not need one.
      </Callout>
    )
  }

  return (
    <div className="mt-6 flex flex-wrap items-center gap-x-3 gap-y-2">
      <Button leading={<Sparkles className="size-3.5" />} disabled={busy} onClick={() => api.networkSecurity.explain(finding.id)}>
        Explain it plainly
      </Button>
      <p className="min-w-0 flex-1 text-xs leading-4.5 text-ink-50" aria-live="polite">
        {busy ? 'Your AI is busy with another answer. Try again when it has finished.' : `The AI on this computer explains, with ${modelLabelById(defaultModelId, installed)}. Nothing is sent anywhere.`}
      </p>
    </div>
  )
}

/* ---------------- Pieces ---------------- */

function PanelHeader({ art, title, above, onClose }: { art: string; title: string; above?: ReactNode; onClose: () => void }) {
  return (
    <div className="flex items-start gap-4 border-b border-line-soft px-6 pt-5 pb-5">
      <ArtTile src={art} size="lg" />
      <div className="min-w-0 flex-1">
        {above && <div className="mb-1.5">{above}</div>}
        <h2 className="text-lg font-semibold leading-6 text-ink">{title}</h2>
      </div>
      <IconButton label="Close" size="sm" className="-mt-1 -mr-1.5" onClick={onClose}>
        <X />
      </IconButton>
    </div>
  )
}

function Part({ title, first, children }: { title: string; first?: boolean; children: ReactNode }) {
  return (
    <section className={first ? undefined : 'mt-6'}>
      <h3 className="label-mono mb-2">{title}</h3>
      {children}
    </section>
  )
}

function Facts({ facts }: { facts: PanelFact[] }) {
  // "Port" is explained in one plain line wherever a port is among the facts.
  const namesPort = facts.some((f) => /\bports?\b/i.test(f.k) || (typeof f.v === 'string' && /\bport\b/i.test(f.v)))
  return (
    <>
      <KeyValue className="border-y border-line-soft" rows={facts.map((f) => ({ k: f.k, v: f.mono ? <span className="break-all font-mono text-xs tracking-[0.02em]">{f.v}</span> : f.v }))} />
      {namesPort && <p className="mt-2 text-xs leading-4.5 text-ink-50">{PORT_MEANS}</p>}
    </>
  )
}

function When({ firstSeen, lastSeen }: { firstSeen: string | null; lastSeen: string }) {
  // "yesterday" or "2 hours ago" beside the date while it is within the week. After that `relativeTime` gives the date again, which adds nothing.
  const at = (iso: string) => {
    const relative = relativeTime(iso)
    return (
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span>{formatDateTime(iso)}</span>
        {/ago$|^yesterday$|^just now$/.test(relative) && <span className="text-xs text-ink-50">{relative}</span>}
      </span>
    )
  }
  return (
    <KeyValue
      className="border-y border-line-soft"
      rows={[
        { k: 'First seen', v: firstSeen ? at(firstSeen) : '14 days ago or more' },
        { k: 'Last seen', v: at(lastSeen) },
      ]}
    />
  )
}
