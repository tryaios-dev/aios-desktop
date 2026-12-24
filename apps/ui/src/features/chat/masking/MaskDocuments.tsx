import { useState } from 'react'
import { Link } from 'react-router'
import { FileText, LockKeyhole } from 'lucide-react'
import type { MaskBlocked, MaskPreview } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { answerAllowOnce } from '@/lib/allowOnce'
import { Button } from '@/components/ui/button'
import { details } from './words'

/** One sentence: which gate keeps the document on this computer (Document masking specs F14). */
const WHY: Record<MaskBlocked['reason'], string> = {
  locked: 'Your organisation keeps documents on this computer.',
  restricted: 'This project is Restricted: nothing from documents or files is sent.',
  collection_off: 'Its collection is set to This computer only.',
  password: 'A password or key was found in it.',
  health: 'Health details were found in it.',
  kept: 'You keep this document on this computer.',
  unchecked: 'AIOS has not finished checking it for private details. Try again in a moment.',
  removed: 'It is no longer in My secure knowledge.',
}

/**
 * In "Allow once": the documents parts of which would go, each by name with the details hidden in
 * it (F9), and the documents the person chose that stay here, each with the reason and a way
 * forward (F14, C8).
 */
export function MaskDocuments({ preview, onReleased }: { preview: MaskPreview; /** Show the question again, with the document in it. */ onReleased: () => Promise<void> }) {
  const [busy, setBusy] = useState<string | null>(null)
  const documents = preview.documents ?? []
  const blocked = preview.blocked ?? []
  if (!documents.length && !blocked.length) return null
  const release = async (id: string) => {
    setBusy(id)
    try {
      if (await api.knowledge.setLinkedDocument(id, { released: true })) await onReleased()
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="mb-3 flex flex-col gap-3">
      {documents.length > 0 && (
        <div>
          <ul aria-label="Documents that would be sent in part" className="divide-y divide-line-soft rounded-lg border border-line bg-white">
            {documents.map((d) => (
              <li key={d.doc_id} className="flex items-center gap-2.5 px-3 py-2">
                <FileText className="size-4 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
                <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink" title={d.name}>
                  {d.name}
                </span>
                <span className="shrink-0 text-xs leading-4.5 tabular text-ink-soft">{details(d.hidden)} hidden</span>
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-xs leading-4.5 text-ink-soft">AIOS hides the private details it recognises. The rest of the text is sent. Review shows it.</p>
        </div>
      )}
      {blocked.length > 0 && (
        <ul aria-label="Documents that stay on this computer" className="divide-y divide-line-soft rounded-lg border border-line bg-paper-raised">
          {blocked.map((d) => (
            <li key={d.doc_id} className="flex items-start gap-2.5 px-3 py-2">
              <LockKeyhole className="mt-0.5 size-4 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-ink" title={d.name}>
                  {d.name}
                </div>
                <div className="text-xs leading-4.5 text-ink-soft">Stays on this computer. {WHY[d.reason]}</div>
              </div>
              {(d.reason === 'password' || d.reason === 'health') && (
                <Button size="sm" loading={busy === d.doc_id} onClick={() => void release(d.doc_id)}>
                  Release this document
                </Button>
              )}
              {d.reason === 'collection_off' && (
                <Button size="sm" variant="ghost" asChild>
                  <Link to="/knowledge" onClick={() => answerAllowOnce(false)}>
                    My secure knowledge
                  </Link>
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {blocked.length > 0 && <p className="-mt-1.5 text-xs leading-4.5 text-ink-soft">Allow once sends your question without {blocked.length === 1 ? 'it' : 'them'}.</p>}
    </div>
  )
}
