import { ArrowLeft, Check, CheckCheck, ChevronDown, Eye, Info, Lock, TextSelect } from 'lucide-react'
import type { MaskDetail, MaskPreview } from '@aios/bridge-contract'
import { cn } from '@/lib/cn'
import { Button } from '@/components/ui/button'
import { Dialog, Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger } from '@/components/ui/overlays'
import { MaskText, PartLabel } from './MaskText'
import { kindOf } from './words'

/** What the person picks for one detail. */
export type MaskPick = 'hidden' | 'once' | 'always'

/** The person's pick for a detail as it stands now. */
export function pickOf(detail: MaskDetail): MaskPick {
  if (detail.action !== 'sent') return 'hidden'
  return detail.always_send ? 'always' : 'once'
}

/**
 * Review: the exact text the cloud model will receive, and every detail found with its real
 * value (shown only here, on this computer) and the person's three choices. Any other text can
 * be selected and hidden too. Nothing extra is needed for a normal send.
 */
export function MaskReview({
  open,
  preview,
  target,
  model,
  move,
  busy,
  onPick,
  onHide,
  onBack,
  onStay,
  onAllow,
  allowLabel = 'Allow once',
}: {
  open: boolean
  preview: MaskPreview
  /** "Claude" */
  target: string
  /** "Claude Sonnet 5.5" */
  model: string
  /** Moving a whole conversation: its messages one after another. */
  move?: boolean
  busy?: boolean
  onPick: (detail: MaskDetail, pick: MaskPick) => void
  onHide: (text: string, always: boolean) => void
  onBack: () => void
  onStay: () => void
  onAllow: () => void
  allowLabel?: string
}) {
  const sent = preview.sent
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) onBack()
      }}
      width="lg"
      eyebrow="This will leave your computer"
      title="Check what will be sent"
      description={move ? `To ${model}: the whole conversation so far, one message after another.` : `To ${model}, with the earlier messages of this conversation.`}
      footer={
        <>
          <Button variant="ghost" className="mr-auto" leading={<ArrowLeft className="size-3.5" />} onClick={onBack}>
            Back
          </Button>
          <Button variant="ghost" onClick={onStay}>
            Stay on this computer
          </Button>
          <Button variant="primary" onClick={onAllow} loading={busy}>
            {allowLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <section>
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-sm font-medium text-ink">What {target} will receive</h3>
            <span className="inline-flex items-center gap-1 text-xs leading-4.5 text-ink-50">
              <TextSelect className="size-3.5 shrink-0" strokeWidth={2} aria-hidden />
              Select any text to hide it too
            </span>
          </div>
          <div className="mt-1.5 flex flex-col gap-2">
            {preview.messages.map((m, i) => (
              <div key={i}>
                {move && <div className="label-mono mb-1">{m.role === 'user' ? 'You' : 'Answer'}</div>}
                <MaskText segments={m.segments} onHide={onHide} />
              </div>
            ))}
            {preview.parts?.map((p) => (
              <div key={p.label}>
                <PartLabel part={p} />
                <MaskText segments={p.segments} onHide={onHide} />
              </div>
            ))}
          </div>
        </section>

        {preview.details.length > 0 && (
          <section>
            <div className="flex items-baseline justify-between gap-3">
              <h3 className="text-sm font-medium text-ink">Details found</h3>
              <span className="font-mono text-2xs tabular text-ink-50">
                {preview.hidden} hidden{sent > 0 ? ` · ${sent} sent as ${sent === 1 ? 'it is' : 'they are'}` : ''}
              </span>
            </div>
            <ul className="mt-1.5 divide-y divide-line-soft rounded-lg border border-line bg-white">
              {preview.details.map((d) => (
                <DetailRow key={`${d.category}:${d.value}`} detail={d} target={target} move={move} onPick={(p) => onPick(d, p)} />
              ))}
            </ul>
          </section>
        )}

        <p className="flex items-start gap-2 text-xs leading-4.5 text-ink-50">
          <Info className="mt-px size-3.5 shrink-0" strokeWidth={2} aria-hidden />
          <span>AIOS hides the private details it recognises. It can miss one, so read the text above before you send.</span>
        </p>
      </div>
    </Dialog>
  )
}

function DetailRow({ detail, target, move, onPick }: { detail: MaskDetail; target: string; move?: boolean; onPick: (pick: MaskPick) => void }) {
  const kind = kindOf(detail.category)
  const Icon = kind.icon
  const pick = pickOf(detail)
  const line =
    pick === 'hidden' ? (
      <>
        {kind.label} · sent as <span className="font-mono text-ink-soft">[{detail.key}]</span>
      </>
    ) : pick === 'once' ? (
      'Sent as it is, this time only'
    ) : (
      'Sent as it is in this conversation'
    )
  return (
    <li className="relative flex items-center gap-3 px-3.5 py-2.5">
      <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-paper-deep text-ink-soft">
        <Icon className="size-3.5" strokeWidth={2} aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium text-ink">{detail.value}</div>
        <div className="text-xs leading-4.5 text-ink-50">{line}</div>
      </div>
      {detail.locked ? (
        <span className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-sm border border-line bg-paper-deep px-2 text-xs font-medium text-ink-soft">
          <Lock className="size-3" strokeWidth={2} aria-hidden />
          Always hidden
        </span>
      ) : (
        <Menu>
          <MenuTrigger asChild>
            <button
              type="button"
              aria-label={`What happens to ${detail.value}`}
              className={cn(
                'inline-flex h-7 shrink-0 items-center gap-1.5 rounded-sm border px-2 text-xs font-medium',
                pick === 'hidden' ? 'border-green/25 bg-green-wash text-green-dark' : 'border-brass/40 bg-brass-soft text-brass-text',
              )}
            >
              {pick === 'hidden' ? <Lock className="size-3" strokeWidth={2} aria-hidden /> : <Eye className="size-3" strokeWidth={2} aria-hidden />}
              {pick === 'hidden' ? 'Hidden' : pick === 'once' ? 'Sent this time' : 'Always sent'}
              <ChevronDown className="size-3" strokeWidth={2} aria-hidden />
            </button>
          </MenuTrigger>
          <MenuContent align="end" className="w-80">
            <MenuLabel>{detail.value}</MenuLabel>
            <Choice icon={<Lock />} title="Keep hidden" chosen={pick === 'hidden'} onSelect={() => onPick('hidden')}>
              {target} gets {detail.key ? `[${detail.key}]` : 'a placeholder'}. AIOS puts the {kind.one} back in the answer.
            </Choice>
            {!move && (
              <Choice icon={<Eye />} title="Send this time" chosen={pick === 'once'} onSelect={() => onPick('once')}>
                AIOS asks again the next time this {kind.one} appears.
              </Choice>
            )}
            <Choice icon={<CheckCheck />} title="Always send in this conversation" chosen={pick === 'always'} onSelect={() => onPick('always')}>
              AIOS stops asking about this {kind.one} here.
            </Choice>
          </MenuContent>
        </Menu>
      )}
    </li>
  )
}

function Choice({ icon, title, chosen, onSelect, children }: { icon: React.ReactNode; title: string; chosen: boolean; onSelect: () => void; children: React.ReactNode }) {
  return (
    <MenuItem className="items-start [&>span:first-child]:mt-0.5" icon={icon} onSelect={onSelect}>
      <span className="flex items-start gap-2">
        <span className="flex min-w-0 flex-1 flex-col">
          <span>{title}</span>
          <span className="text-xs leading-4.5 text-ink-50">{children}</span>
        </span>
        {chosen && <Check className="mt-0.5 size-3.5 shrink-0 text-green" strokeWidth={2.25} aria-hidden />}
      </span>
    </MenuItem>
  )
}
