import { useEffect, useState } from 'react'
import type { SearchModel } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { pluralise } from '@/lib/format'
import { Button } from '@/components/ui/button'
import { sizeWords } from './helpers'
import { whenShown } from '@/lib/visible'

/**
 * Meaning search (whole-library spec B5): a small model that finds passages that say the same
 * thing in other words or another language. Downloaded on request, like the speech model (R10);
 * without it, AIOS searches by keyword (C11).
 */
export function SearchModelLine() {
  const [model, setModel] = useState<SearchModel | null>(null)
  useEffect(() => {
    let live = true
    const look = () => void api.knowledge.searchModel().then((m) => live && setModel(m))
    look()
    const busy = model?.state === 'downloading' || (model?.state === 'installed' && (model.indexed ?? 0) < (model.passages ?? 0))
    const timer = busy ? window.setInterval(whenShown(look), 3_000) : undefined
    return () => {
      live = false
      if (timer) window.clearInterval(timer)
    }
  }, [model?.state, model?.indexed, model?.passages])
  if (!model) return null
  const indexed = model.indexed ?? 0
  const passages = model.passages ?? 0
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border border-line-soft bg-paper-raised px-4 py-2.5 text-sm leading-5" role="status">
      <span className="font-medium text-ink">Meaning search</span>
      {model.state === 'installed' ? (
        <span className="text-ink-soft tabular">
          On. {indexed >= passages ? `All ${pluralise(passages, 'passage')} indexed.` : `Indexing ${indexed} of ${pluralise(passages, 'passage')} while the computer is idle.`}
        </span>
      ) : model.state === 'downloading' ? (
        <span className="text-ink-soft tabular">
          Downloading {sizeWords(model.received_bytes)} of {sizeWords(model.total_bytes)}
        </span>
      ) : (
        <>
          <span className="flex-1 text-ink-soft">
            {model.state === 'failed' ? 'The download did not finish. ' : ''}Finds passages that say the same thing in other words or another language. Without it AIOS searches by keyword. {sizeWords(model.total_bytes)}, kept on this computer.
          </span>
          <Button size="sm" variant="secondary" onClick={async () => setModel(await api.knowledge.downloadSearchModel())}>
            {model.state === 'failed' ? 'Try again' : 'Download'}
          </Button>
        </>
      )}
    </div>
  )
}
