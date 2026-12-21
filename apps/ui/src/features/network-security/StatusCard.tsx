import { Loader2 } from 'lucide-react'
import { ART } from '@/assets/icons'
import { cn } from '@/lib/cn'
import type { CheckRun } from '@/lib/networkSecurity'
import type { NetworkFinding, NetworkSnapshot } from '@/lib/types'
import { ArtTile } from '@/components/ui/art'
import { StatusDot } from '@/components/ui/chips'
import { DrawnTick, ProgressBar } from '@/components/app/InstallProgress'
import { Fact } from '@/features/activity/ActivitySummary'
import { CHECK_PARTS, COULD_NOT_CHECK, KEPT_SHORT, findingsHeadline, lastCheckWords } from './words'

/**
 * The top of Network security. One card that answers, before any reading: is it on, when did it
 * last check, and what did that check come to. Built like the "Your activity record" card, without a
 * chart: version 1 compares with the last check only, so there is no history to draw.
 */
export function StatusCard({ on, snapshot, findings, check, deleted, className }: { on: boolean; snapshot: NetworkSnapshot | null; findings: NetworkFinding[]; check: CheckRun | null; deleted: boolean; className?: string }) {
  const first = !!check?.first
  const headline = first ? 'Checking this computer' : snapshot ? findingsHeadline(findings, snapshot.programs_unread) : deleted ? 'No findings kept' : 'Not checked yet'
  const when = check ? (first ? 'First check under way' : 'Checking now') : snapshot ? lastCheckWords(snapshot) : deleted ? 'Not checked since the findings were deleted' : 'Not checked yet'
  const listeningOnNetwork = snapshot ? snapshot.listening.filter((p) => p.scope === 'network').length : 0

  return (
    <section aria-labelledby="network-status" className={cn('@container overflow-hidden rounded-xl border border-line bg-white shadow-card', className)}>
      <div className="flex min-w-0 items-start gap-4 p-5 @3xl:p-6">
        <ArtTile src={ART.network} size="xl" dimmed={!on} />
        <div className="min-w-0 flex-1">
          <div className="label-mono">{first ? 'First check' : 'Last check'}</div>
          <h2 id="network-status" className="mt-1 text-2xl font-semibold leading-8 tracking-[-0.01em] tabular text-ink">
            {headline}
          </h2>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm leading-5 text-ink-soft" aria-live="polite">
            {on ? (
              <span className="inline-flex items-center gap-2 font-medium text-ink">
                <StatusDot tone="green" pulse={!!check} />
                On
              </span>
            ) : (
              <span className="inline-flex items-center gap-2 font-medium text-ink-soft">
                <StatusDot tone="neutral" />
                Off
              </span>
            )}
            <span aria-hidden className="h-3 w-px bg-line" />
            <span className="tabular">{when}</span>
            <span aria-hidden className="h-3 w-px bg-line" />
            <span>{on ? 'Checks again at intervals while AIOS is open' : 'Nothing is being checked'}</span>
          </p>
        </div>
      </div>

      {first && check ? (
        <FirstCheck done={check.done} />
      ) : (
        snapshot && (
          <dl className="grid grid-cols-1 border-t border-line-soft bg-paper-raised @xl:grid-cols-3">
            <Fact label="Connected programs">{snapshot.connected.length || (snapshot.programs_unread ? COULD_NOT_CHECK : 'None')}</Fact>
            <Fact label="Listening on the network" className="@xl:border-l">
              {listeningOnNetwork || (snapshot.programs_unread ? COULD_NOT_CHECK : 'None')}
            </Fact>
            <Fact label="Could not check" className="@xl:border-l">
              {snapshot.unchecked.length || 'None'}
            </Fact>
          </dl>
        )
      )}
      <p className="border-t border-line-soft bg-paper-raised px-5 py-2.5 text-xs leading-4.5 text-ink-50 @3xl:px-6">{KEPT_SHORT}</p>
    </section>
  )
}

/** The first check, with nothing older to show: the four things it reads, ticked as each is read. */
function FirstCheck({ done }: { done: number }) {
  const total = CHECK_PARTS.length
  return (
    <div className="border-t border-line-soft bg-paper-raised px-5 py-4 @3xl:px-6">
      <ProgressBar size="sm" value={(done / total) * 100} active label="First check" valueText={`${done} of ${total} read`} />
      <ol className="mt-3.5 grid gap-x-8 gap-y-2.5 @xl:grid-cols-2">
        {CHECK_PARTS.map((part, i) => {
          const state = i < done ? 'read' : i === done ? 'reading' : 'waiting'
          return (
            <li key={part.id} className="flex items-center gap-2.5 text-sm leading-5">
              {state === 'read' ? (
                <span aria-hidden className="flex size-5 shrink-0 items-center justify-center rounded-full bg-green text-white">
                  <DrawnTick className="size-3" />
                </span>
              ) : state === 'reading' ? (
                <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                  <Loader2 className="size-4 animate-spin text-green" />
                </span>
              ) : (
                <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                  <span className="size-3.5 rounded-full border border-line-strong" />
                </span>
              )}
              <span className={cn('min-w-0 flex-1', state === 'waiting' ? 'text-ink-50' : 'text-ink', state === 'reading' && 'font-medium')}>{part.label}</span>
              <span className="shrink-0 text-xs leading-4.5 text-ink-50">{state === 'read' ? 'Read' : state === 'reading' ? 'Reading' : 'Waiting'}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
