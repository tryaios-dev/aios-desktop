import { ShieldCheck } from 'lucide-react'
import { api } from '@/lib/api'
import { relativeTime } from '@/lib/format'
import { useNetwork } from '@/lib/networkSecurity'
import { platform } from '@/lib/platform'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/chips'
import { Callout } from '@/components/ui/feedback'
import { NumberedList, SettingPanel } from '@/features/settings/SettingRow'
import { ADMIN_PROBLEM, ADMIN_PROMISE, ADMIN_TEXT, SOURCE_STATE } from './words'

const N = platform.network
const SOURCES = ['sign_ins', 'activity_log'] as const

/**
 * Administrator mode (version 2): the listed changes to the OS, one button for the one approval, and
 * what each log came to. Switching on needs the skill on; switching off is always offered, also
 * after the skill was removed, so the OS's changes can always be put back (R7).
 */
export function AdminCard({ skillOn }: { skillOn: boolean }) {
  const admin = useNetwork((s) => s.admin)
  const busy = admin.busy
  return (
    <div className="flex flex-col gap-3">
      {admin.problem && !busy && (
        <Callout tone="caution" title="Administrator mode was not switched.">
          {ADMIN_PROBLEM[admin.problem]}
        </Callout>
      )}
      <SettingPanel>
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-[min(100%,18rem)] flex-1">
            <h3 className="flex items-center gap-2 text-sm font-medium leading-5 text-ink">
              <ShieldCheck className="size-4 text-ink-50" aria-hidden />
              Administrator mode
              <Badge tone={admin.on ? 'green' : 'slate'}>{admin.on ? 'On' : 'Off'}</Badge>
            </h3>
            <p className="mt-1 max-w-2xl text-sm leading-5 text-ink-soft">{ADMIN_TEXT}</p>
            {admin.on && admin.since && <p className="mt-1 text-xs leading-4.5 text-ink-50">On since {relativeTime(admin.since)}.</p>}
          </div>
          {admin.on ? (
            <Button className="shrink-0" loading={busy === 'off'} disabled={!!busy} onClick={() => void api.networkSecurity.setAdmin(false)}>
              {busy === 'off' ? `Waiting for ${platform.os}…` : 'Switch off'}
            </Button>
          ) : (
            <Button variant="primary" className="shrink-0" loading={busy === 'on'} disabled={!!busy || !skillOn} onClick={() => void api.networkSecurity.setAdmin(true)}>
              {busy === 'on' ? 'Waiting for the approval…' : 'Switch on'}
            </Button>
          )}
        </div>
        {admin.on ? (
          <ul className="divide-y divide-line-soft" aria-label="The logs administrator mode reads">
            {SOURCES.map((source) => {
              const state = SOURCE_STATE[admin.sources?.[source] ?? 'failed']
              return (
                <li key={source} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 py-3 text-sm leading-5">
                  <span className="text-ink">{N.admin.logs[source]}</span>
                  <Badge tone={state.tone}>{state.text}</Badge>
                </li>
              )
            })}
            <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 py-3 text-sm leading-5">
              <span className="text-ink">Folders watched for bursts of file changes</span>
              <span className="text-ink-soft">{admin.folders?.length ? admin.folders.map((f) => N.admin.folders[f]).join(', ') : 'None found'}</span>
            </li>
          </ul>
        ) : (
          <div className="px-0 py-1">
            <p className="px-5 pt-2 text-xs font-medium uppercase tracking-wide text-ink-50">What the approval changes in {platform.os}</p>
            <NumberedList
              items={N.admin.changes.map((text) => ({
                title: <span className="font-normal text-ink-soft">{text}</span>,
              }))}
            />
          </div>
        )}
        {admin.on && <p className="border-t border-line-soft px-5 py-2.5 text-xs leading-4.5 text-ink-soft">{N.admin.everyProgram}</p>}
        <p className="bg-paper-raised px-5 py-2.5 text-xs leading-4.5 text-ink-50">{ADMIN_PROMISE}</p>
      </SettingPanel>
    </div>
  )
}
