import { ChevronRight } from 'lucide-react'
import { cn } from '@/lib/cn'
import type { FindingLabel, NetworkFinding } from '@/lib/types'
import { ArtTile } from '@/components/ui/art'
import { Badge } from '@/components/ui/chips'
import { LABEL, SUBJECT_ART } from './words'

/** New, Changed, Listening on network or Could not check. Always in words; the colour only backs them up. */
export function FindingLabelBadge({ label, className }: { label: FindingLabel; className?: string }) {
  const { text, tone } = LABEL[label]
  return (
    <Badge tone={tone} className={className}>
      {text}
    </Badge>
  )
}

/**
 * What the last check flagged, built like "Your AI can already": one line per finding with its
 * icon, the sentence, the first thing to do and a label. Pressing a line opens the finding.
 * There is no order of importance here: the skill gives no score and no severity.
 */
export function FindingsList({ findings, onOpen, className }: { findings: NetworkFinding[]; onOpen: (finding: NetworkFinding) => void; className?: string }) {
  return (
    <ul className={cn('@container overflow-hidden rounded-xl border border-line bg-white shadow-card', className)} aria-label="Findings from the last check">
      {findings.map((finding) => (
        <li key={finding.id} className="border-t border-line-soft first:border-t-0">
          <button
            type="button"
            onClick={() => onOpen(finding)}
            className="flex w-full items-center gap-3.5 px-5 py-3.5 text-left transition-colors duration-(--duration-micro) ease-(--ease-out) hover:bg-paper-raised"
          >
            <ArtTile src={SUBJECT_ART[finding.subject]} size="lg" />
            <span className="min-w-0 flex-1">
              {/* On a narrow window the label sits above the sentence, so the sentence keeps the full width. */}
              <FindingLabelBadge label={finding.label} className="mb-1 @2xl:hidden" />
              <span className="block text-base font-medium leading-[1.375rem] text-ink">{finding.sentence}</span>
              <span className="mt-0.5 block text-sm leading-5 text-ink-soft">{finding.first_step}</span>
            </span>
            <FindingLabelBadge label={finding.label} className="hidden shrink-0 @2xl:inline-flex" />
            <ChevronRight className="size-4 shrink-0 text-ink-50" aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  )
}
