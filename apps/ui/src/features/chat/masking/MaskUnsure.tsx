import { useState } from 'react'
import type { MaskPreview, MaskUnsure as Copy } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { Switch } from '@/components/ui/fields'

/** Characters of text the backend gives on each side of a copy (masker.AROUND): more is cut. */
const AROUND = 40

/**
 * In "Allow once": copies of a hidden name typed in lower case ("ask rossi", "pay the bill"). AIOS
 * cannot tell the name from the word, and most are the word, so each goes as written (C4). The
 * person sees it in its sentence and can hide that copy alone (B11).
 */
export function MaskUnsure({ conversationId, preview, onChanged }: { conversationId: string; preview: MaskPreview; /** Ask for the preview again. */ onChanged: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const copies = preview.unsure ?? []
  if (!copies.length) return null
  const hide = async (copy: Copy, on: boolean) => {
    setBusy(true)
    try {
      if (await api.masking.hideCopy(conversationId, copy.id, on)) await onChanged()
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="mb-3">
      <p className="text-sm font-medium text-ink">Written in lower case: a name or a word?</p>
      <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">Each goes as written. Hide the ones that mean the person.</p>
      <ul aria-label="Words that may be a name" className="mt-2 divide-y divide-line-soft rounded-lg border border-line bg-white">
        {copies.map((c, n) => (
          <li key={`${c.id}-${n}`} className="flex items-center gap-3 px-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="text-sm leading-5 break-words text-ink-soft">
                {c.before.length >= AROUND && '…'}
                {c.before}
                <mark className={c.key ? 'rounded-sm bg-green-wash px-0.5 font-medium text-green-dark' : 'rounded-sm bg-brass-soft px-0.5 font-medium text-ink'}>{c.value}</mark>
                {c.after}
                {c.after.length >= AROUND && '…'}
              </p>
              <p className="text-xs leading-4.5 text-ink-50">{c.key ? `Hidden as [${c.key}], like ${c.name}` : `${c.name} is hidden`}</p>
            </div>
            <label className="inline-flex shrink-0 items-center gap-1.5 text-xs leading-4.5 text-ink-soft">
              <Switch checked={!!c.key} disabled={busy} onCheckedChange={(on) => void hide(c, on)} aria-label={`Hide “${c.value}” in “…${c.before.slice(-20)}${c.value}${c.after.slice(0, 20)}…”`} />
              {c.key ? 'Hidden' : 'Sent as it is'}
            </label>
          </li>
        ))}
      </ul>
    </div>
  )
}
