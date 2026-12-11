import { useEffect, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { api } from '@/lib/api'
import { pluralise, relativeTime } from '@/lib/format'
import { useNetwork } from '@/lib/networkSecurity'
import { cn } from '@/lib/cn'
import { HISTORY_FROM_CHECKS, HISTORY_FROM_LOG, PLACE } from './words'

/**
 * Each program's history (version 2, F6): where it connected over the last 14 days, on how many
 * days, how often at night, and the site names it looked up. Read when the section is shown, and
 * again after each check.
 */
export function HistorySection({ checkedAt }: { checkedAt: string | null }) {
  const history = useNetwork((s) => s.history)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    void api.networkSecurity.loadHistory()
  }, [checkedAt])

  if (!history) return <p className="mt-4 rounded-xl border border-line bg-paper-raised px-5 py-4 text-sm leading-5 text-ink-soft">Nothing is kept yet.</p>
  return (
    <div className="mt-4 flex flex-col gap-3">
      <p className="text-xs leading-4.5 text-ink-50">{history.activity_log ? HISTORY_FROM_LOG : HISTORY_FROM_CHECKS}</p>
      {history.programs.length === 0 ? (
        <p className="rounded-xl border border-line bg-paper-raised px-5 py-4 text-sm leading-5 text-ink-soft">No program has connected anywhere since the history started.</p>
      ) : (
        <ul className="divide-y divide-line-soft overflow-hidden rounded-xl border border-line bg-white shadow-card" aria-label="Each program's history">
          {history.programs.map((p) => {
            const days = new Set(p.destinations.flatMap((d) => Object.keys(d.days ?? {}))).size
            const night = p.destinations.reduce((n, d) => n + (d.night ?? 0), 0)
            const shown = open === p.key
            return (
              <li key={p.key}>
                <button type="button" aria-expanded={shown} onClick={() => setOpen(shown ? null : p.key)} className="flex w-full items-center gap-3 px-5 py-3 text-left hover:bg-paper-raised">
                  <ChevronRight className={cn('size-4 shrink-0 text-ink-50 transition-transform', shown && 'rotate-90')} aria-hidden />
                  <span className="min-w-0 flex-1 truncate font-mono text-sm text-ink">{p.name}</span>
                  <span className="shrink-0 text-xs leading-4.5 text-ink-50">
                    {pluralise(p.destinations.length + (p.more_destinations ?? 0), 'address', 'addresses')} · {pluralise(days, 'day')}
                    {night > 0 ? ' · also at night' : ''}
                  </span>
                </button>
                {shown && (
                  <table className="mb-3 ml-12 mr-5 w-[calc(100%-4.25rem)] text-left text-sm leading-5">
                    <thead className="text-xs text-ink-50">
                      <tr>
                        <th className="py-1 font-medium">Address and port</th>
                        <th className="py-1 font-medium">Site</th>
                        <th className="py-1 font-medium">Where</th>
                        <th className="py-1 font-medium">Days</th>
                        <th className="py-1 font-medium">Last seen</th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.destinations.map((d) => (
                        <tr key={`${d.address}:${d.port}`} className="border-t border-line-soft">
                          <td className="py-1.5 font-mono text-xs">
                            {d.address}, port {d.port}
                          </td>
                          <td className="py-1.5">{d.names?.length ? d.names.join(', ') : '—'}</td>
                          <td className="py-1.5">{PLACE[d.place]}</td>
                          <td className="py-1.5 tabular">
                            {Object.keys(d.days ?? {}).length}
                            {d.night ? ' (also at night)' : ''}
                          </td>
                          <td className="py-1.5 text-ink-soft">{relativeTime(d.last_seen)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
