import { Lock } from 'lucide-react'
import type { MaskRecord } from '@aios/bridge-contract'
import { formatTime } from '@/lib/format'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/overlays'
import { MaskText, PartLabel, Placeholder } from './MaskText'
import { details } from './words'

function sentOn(iso: string): string {
  const at = new Date(iso)
  const today = new Date()
  const yesterday = new Date(today)
  yesterday.setDate(today.getDate() - 1)
  const same = (a: Date, b: Date) => a.toDateString() === b.toDateString()
  const day = same(at, today) ? 'today' : same(at, yesterday) ? 'yesterday' : `on ${at.toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}`
  return `${day} at ${formatTime(iso)}`
}

/**
 * The record of one send ("What Claude received"): the text with its placeholders, and what each
 * placeholder stood for. The list is kept only on this computer, encrypted; Activity has counts only.
 */
export function MaskRecordDialog({ open, onOpenChange, record, target }: { open: boolean; onOpenChange: (open: boolean) => void; record: MaskRecord | null; /** "Claude" */ target: string }) {
  return (
    <Dialog
      open={open && !!record}
      onOpenChange={onOpenChange}
      width="lg"
      title={`What ${target} received`}
      description={record ? `Sent ${sentOn(record.sent_at)}. ${details(record.hidden)} ${record.hidden === 1 ? 'was' : 'were'} hidden before it left this computer.` : undefined}
      footer={
        <Button variant="secondary" onClick={() => onOpenChange(false)}>
          Close
        </Button>
      }
    >
      {record && (
        <div className="flex flex-col gap-4">
          <section>
            <h3 className="text-sm font-medium text-ink">The message as {target} received it</h3>
            <MaskText segments={record.text} className="mt-1.5" />
          </section>
          {!!record.parts?.length && (
            <section className="flex flex-col gap-2">
              <h3 className="text-sm font-medium text-ink">Parts of documents that went with it</h3>
              {record.parts.map((p) => (
                <div key={p.label}>
                  <PartLabel part={p} />
                  <MaskText segments={p.segments} />
                </div>
              ))}
            </section>
          )}
          {record.placeholders.length > 0 && (
            <section>
              <h3 className="text-sm font-medium text-ink">What each placeholder stands for</h3>
              <ul className="mt-1.5 divide-y divide-line-soft rounded-lg border border-line bg-white">
                {record.placeholders.map((p) => (
                  <li key={p.key} className="flex items-center justify-between gap-4 px-3.5 py-2">
                    <span>
                      <Placeholder text={`[${p.key}]`} />
                    </span>
                    <span className="truncate text-sm text-ink">{p.value}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <p className="flex items-start gap-2 text-xs leading-4.5 text-ink-50">
            <Lock className="mt-px size-3.5 shrink-0" strokeWidth={2} aria-hidden />
            <span>This list is kept only on this computer, encrypted. It is never sent and never written to Activity.</span>
          </p>
        </div>
      )}
    </Dialog>
  )
}
