import { Globe } from 'lucide-react'
import type { Message } from '@/lib/types'
import { resourceById } from '@/data/resources'

/** "gov.uk" from "https://www.gov.uk/bank-holidays". */
function site(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** The "Used the web" mark on an answer's line. */
export function UsedTheWeb() {
  return (
    <span className="inline-flex items-center gap-1 text-green-dark">
      <Globe className="size-3" aria-hidden />
      Used the web
    </span>
  )
}

/**
 * Under an answer that used the web (F7): the pages AIOS gave the AI, and the exact words that were
 * searched. A list, not numbers in the text: a small local model cannot be relied on to cite line
 * by line. The addresses are text, not links: AIOS opens no page from the results (R4).
 */
export function WebUsed({ web }: { web: NonNullable<Message['web']> }) {
  const name = resourceById(web.service)?.provider ?? web.service
  return (
    <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <section aria-label="Sources" className="rounded-lg border border-line-soft bg-paper px-3.5 py-2.5">
        <h4 className="label-mono">Sources · {web.sources.length}</h4>
        <p className="mt-0.5 text-2xs leading-4 text-ink-50">The AI read these pages. Check anything that matters.</p>
        <ol className="mt-1.5 flex flex-col gap-1 text-xs leading-4.5">
          {web.sources.map((s, i) => (
            <li key={s.url} className="flex gap-2" title={s.url}>
              <span className="font-mono text-ink-50 tabular">{i + 1}</span>
              <span className="min-w-0">
                <span className="text-ink">{s.title}</span> <span className="text-ink-50">{site(s.url)}</span>
              </span>
            </li>
          ))}
        </ol>
      </section>
      <section aria-label="Words searched" className="rounded-lg border border-line-soft bg-paper px-3.5 py-2.5">
        <h4 className="label-mono">Words searched · {web.words.length}</h4>
        <p className="mt-0.5 text-2xs leading-4 text-ink-50">Sent to {name}, after you checked them</p>
        <ul className="mt-1.5 flex flex-col gap-1 text-xs leading-4.5 text-ink">
          {web.words.map((w, i) => (
            <li key={`${i}-${w}`} className="flex items-center gap-1.5">
              <Globe className="size-3 shrink-0 text-ink-50" aria-hidden />
              {w}
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

/** "3 searches with Staan", beside the answer's actions. */
export function searchesWith(web: NonNullable<Message['web']>): string {
  const name = resourceById(web.service)?.provider ?? web.service
  return `${web.searches} ${web.searches === 1 ? 'search' : 'searches'} with ${name}`
}
