import { useRef, useState } from 'react'
import { ListPlus, Lock, ShieldPlus } from 'lucide-react'
import type { MaskPart, MaskSegment } from '@aios/bridge-contract'
import { cn } from '@/lib/cn'
import { Button } from '@/components/ui/button'

/** A placeholder as the model receives it: green, with a lock. */
export function Placeholder({ text }: { text: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-sm border border-green/25 bg-green-wash px-1 align-baseline font-mono text-xs leading-5 text-green-dark">
      <Lock className="size-3 shrink-0" strokeWidth={2} aria-hidden />
      {text}
    </span>
  )
}

/** Over a part of a document: the label the model gets, and the real name, which it never gets. */
export function PartLabel({ part }: { part: MaskPart }) {
  return (
    <div className="mb-1 flex items-baseline gap-2">
      <span className="label-mono shrink-0">{part.label}</span>
      {part.name && <span className="min-w-0 truncate text-xs leading-4.5 text-ink-50">{part.name}. The name is not sent.</span>}
    </div>
  )
}

/**
 * A message as the cloud model will receive it (or received it): hidden details are green
 * placeholders, details the person chose to send are amber. With ``onHide``, any text can be
 * selected and hidden ("Hide this"), or added to the person's own list ("Always hide it").
 */
export function MaskText({ segments, onHide, className }: { segments: MaskSegment[]; onHide?: (text: string, always: boolean) => void; className?: string }) {
  const box = useRef<HTMLDivElement>(null)
  const [picked, setPicked] = useState<{ text: string; left: number; top: number } | null>(null)

  const pick = () => {
    if (!onHide) return
    const selection = window.getSelection()
    const text = selection?.toString().replace(/\s+/g, ' ').trim() ?? ''
    if (!selection || !text || text.length > 200 || selection.rangeCount === 0 || !box.current?.contains(selection.anchorNode)) {
      setPicked(null)
      return
    }
    const rect = selection.getRangeAt(0).getBoundingClientRect()
    const outer = box.current.getBoundingClientRect()
    setPicked({ text, left: rect.left - outer.left, top: rect.top - outer.top })
  }

  const hide = (always: boolean) => {
    if (!picked || !onHide) return
    onHide(picked.text, always)
    setPicked(null)
    window.getSelection()?.removeAllRanges()
  }

  return (
    <div ref={box} onMouseUp={pick} onKeyUp={pick} className={cn('relative rounded-lg border border-line bg-paper px-3.5 py-3 text-md leading-7 text-ink whitespace-pre-wrap break-words', className)}>
      {segments.map((s, i) =>
        s.action === 'hidden' ? (
          <Placeholder key={i} text={s.text} />
        ) : s.action === 'sent' ? (
          <span key={i} className="rounded-sm bg-brass-soft px-0.5 text-ink underline decoration-brass/70 decoration-2 underline-offset-4">
            {s.text}
          </span>
        ) : (
          <span key={i}>{s.text}</span>
        ),
      )}
      {picked && (
        <span
          className="absolute z-10 inline-flex -translate-y-full items-center gap-0.5 whitespace-nowrap rounded-md border border-line bg-white p-0.5 shadow-pop"
          style={{ left: Math.max(0, picked.left), top: picked.top - 6 }}
          onMouseUp={(e) => e.stopPropagation()}
        >
          <Button variant="ghost" size="sm" leading={<ShieldPlus className="size-3.5" />} onClick={() => hide(false)}>
            Hide this
          </Button>
          <Button variant="ghost" size="sm" leading={<ListPlus className="size-3.5" />} onClick={() => hide(true)}>
            Always hide it
          </Button>
        </span>
      )}
    </div>
  )
}
