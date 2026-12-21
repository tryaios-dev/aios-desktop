import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { RefreshCw, Trash2 } from 'lucide-react'
import { ART } from '@/assets/icons'
import { api } from '@/lib/api'
import { formatTime, pluralise } from '@/lib/format'
import { useNetwork, useNetworkSkill } from '@/lib/networkSecurity'
import type { FindingLabel, NetworkFinding } from '@/lib/types'
import { ArtTile } from '@/components/ui/art'
import { Button } from '@/components/ui/button'
import { Badge, ClassChip, CLASS_META } from '@/components/ui/chips'
import { Callout } from '@/components/ui/feedback'
import { Switch } from '@/components/ui/fields'
import { PageBody, PageHeader } from '@/components/ui/layout'
import { ConfirmDialog } from '@/components/ui/overlays'
import { NumberedList, SettingPanel } from '@/features/settings/SettingRow'
import { SectionHeading } from '@/features/skills/shared'
import { useSubject } from '@/features/skills/useSubject'
import { platform } from '@/lib/platform'
import { AdminCard } from './AdminCard'
import { FindingPanel } from './FindingPanel'
import { FindingsList } from './FindingsList'
import { HistorySection } from './HistorySection'
import { StatusCard } from './StatusCard'
import type { PanelSubject } from './subject'
import { WhatAiosSaw, type SawTab } from './WhatAiosSaw'
import { ADMIN_STAYS_ON, COULD_NOT_CHECK, DOES_NOT_DO, HISTORY_TEXT, KEPT_FULL, LISTENING_MEANS, NETWORK_SKILL_ID, PAGE_TEXT, UNCHECKED_INTRO } from './words'

/**
 * Network security, route /network-security. A skill with a screen of its own: what on this computer
 * is talking to the internet, what is listening on the network, and what has changed.
 *
 * Top to bottom: is it on and what did the last check come to; the findings; everything the check
 * read; what it could not read and why; what the skill does not do; what is kept, and a way to
 * delete it. AIOS only reads here. Nothing on this screen changes the computer.
 */
export function NetworkSecurityView() {
  const navigate = useNavigate()
  const { added, on } = useNetworkSkill()
  const snapshot = useNetwork((s) => s.snapshot)
  const findings = useNetwork((s) => s.findings)
  const check = useNetwork((s) => s.check)
  const failedAt = useNetwork((s) => s.failed_at)
  const deleted = useNetwork((s) => s.deleted)
  const unseen = useNetwork((s) => s.unseen)
  const adminOn = useNetwork((s) => s.admin.on)

  const [tab, setTab] = useState<SawTab>('connected')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const panel = useSubject<PanelSubject>()

  // Opening the screen is what clears the dot in the menu, the way opening AI models settles its New tag.
  useEffect(() => {
    if (added && unseen) api.networkSecurity.markSeen()
  }, [added, unseen])

  /** Which finding each line of "What AIOS saw" led to, if any. */
  const byRow = useMemo(() => {
    const map = new Map<string, NetworkFinding>()
    for (const f of findings) for (const id of f.rows) map.set(id, f)
    return map
  }, [findings])
  const flagged = useMemo(() => new Map<string, FindingLabel>([...byRow].map(([id, f]) => [id, f.label])), [byRow])

  if (!added) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <PageHeader title="Network security" description={PAGE_TEXT} />
        <PageBody>
          <div className="flex flex-col items-center rounded-xl border border-line bg-paper-raised px-6 py-12 text-center">
            <ArtTile src={ART.network} size="xl" dimmed />
            <h2 className="mt-4 text-base font-semibold text-ink">Network security is not added</h2>
            <p className="mt-1.5 max-w-md text-sm leading-5 text-ink-soft">It is a skill, and it is off until you add it. Before you do, AIOS shows you exactly what it reads.</p>
            <Button variant="primary" className="mt-5" onClick={() => navigate('/skills')}>
              Go to Add skills to my AI
            </Button>
          </div>
          {/* Removed while administrator mode was on: its changes are still in the OS until switched off. */}
          {adminOn && (
            <div className="mt-6">
              <AdminCard skillOn={false} />
            </div>
          )}
        </PageBody>
      </div>
    )
  }

  const checking = !!check
  const firstCheck = !!check?.first
  const hasKept = !!snapshot || findings.length > 0

  const openRow = (rowId: string, subject: PanelSubject) => {
    const finding = byRow.get(rowId)
    panel.show(finding ? { kind: 'finding', finding } : subject)
  }

  const deleteFindings = () => {
    setConfirmDelete(false)
    panel.setOpen(false)
    void api.networkSecurity.deleteFindings()
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title="Network security"
        description={PAGE_TEXT}
        actions={
          <>
            <Button leading={<RefreshCw className="size-3.5" />} loading={checking} disabled={!on} onClick={() => void api.networkSecurity.checkNow()}>
              {checking ? 'Checking…' : 'Check now'}
            </Button>
            <label className="flex h-8.5 items-center gap-2 pl-2 text-sm font-medium text-ink-soft">
              <span className="w-6 text-right">{on ? 'On' : 'Off'}</span>
              <Switch checked={on} onCheckedChange={(v) => void api.skills.setEnabled(NETWORK_SKILL_ID, v)} aria-label="Use Network security" />
            </label>
          </>
        }
      />
      <PageBody>
        <div className="flex flex-col gap-10 pb-6">
          <div className="flex flex-col gap-4">
            {!on && (
              <Callout
                tone="neutral"
                title="Network security is off."
                action={
                  <Button size="sm" variant="primary" onClick={() => void api.skills.setEnabled(NETWORK_SKILL_ID, true)}>
                    Turn on
                  </Button>
                }
              >
                Nothing is being checked. Findings from earlier checks are kept until they are 14 days old or you delete them.
                {adminOn && ` ${ADMIN_STAYS_ON}`}
              </Callout>
            )}
            {on && failedAt && !checking && (
              <Callout
                tone="caution"
                title="The last check did not finish."
                action={
                  <Button size="sm" onClick={() => void api.networkSecurity.checkNow()}>
                    Check again
                  </Button>
                }
              >
                Nothing on this computer was changed.{snapshot ? ` What you see is from the check at ${formatTime(snapshot.checked_at)}.` : ' There is no earlier check to show.'}
              </Callout>
            )}
            {deleted && !checking && (
              <Callout tone="neutral" title="Findings deleted.">
                The next check starts from nothing.
              </Callout>
            )}
            <StatusCard on={on} snapshot={snapshot} findings={findings} check={check} deleted={deleted} />
          </div>

          {/* ---------------- Findings ---------------- */}
          <section aria-labelledby="network-findings">
            <SectionHeading id="network-findings" title="Findings" right={snapshot && findings.length > 0 ? pluralise(findings.length, 'finding') : undefined}>
              What the last check flagged, and the first thing to do about each. {LISTENING_MEANS}
            </SectionHeading>
            {findings.length > 0 ? (
              <FindingsList findings={findings} onOpen={(finding) => panel.show({ kind: 'finding', finding })} className="mt-4" />
            ) : snapshot ? (
              <Quiet title={snapshot.programs_unread ? 'Your programs could not be checked.' : 'Nothing to report from this check.'}>{snapshot.programs_unread ? 'So there is nothing to flag, which does not mean there is nothing to find. See Could not check below.' : 'The checks ran and found nothing to flag. This skill is not antivirus, so there may be things it cannot see.'}</Quiet>
            ) : (
              <Quiet>{firstCheck ? 'The first check is running. Findings appear here when it finishes.' : deleted ? 'No findings are kept. Press Check now to read this computer again.' : on ? 'Nothing has been checked yet. Press Check now.' : 'Nothing has been checked yet.'}</Quiet>
            )}
          </section>

          {/* ---------------- What AIOS saw ---------------- */}
          <section aria-labelledby="network-saw">
            <SectionHeading id="network-saw" title="What AIOS saw">
              Everything the last check read, whether or not it led to a finding. Press a line for the facts.
            </SectionHeading>
            <div className="mt-4">{snapshot ? <WhatAiosSaw snapshot={snapshot} tab={tab} onTab={setTab} flagged={flagged} onOpen={openRow} /> : <Quiet flush>{firstCheck ? 'The first check is still reading this computer.' : 'Nothing is kept from an earlier check, so there is nothing to list.'}</Quiet>}</div>
          </section>

          {/* ---------------- History (version 2) ---------------- */}
          <section aria-labelledby="network-history">
            <SectionHeading id="network-history" title="History">
              {HISTORY_TEXT}
            </SectionHeading>
            <HistorySection checkedAt={snapshot?.checked_at ?? null} />
          </section>

          {/* ---------------- Could not check ---------------- */}
          <section aria-labelledby="network-unchecked">
            <SectionHeading id="network-unchecked" title="Could not check" right={snapshot && snapshot.unchecked.length > 0 ? pluralise(snapshot.unchecked.length, 'gap') : undefined}>
              {UNCHECKED_INTRO}
            </SectionHeading>
            {snapshot && snapshot.unchecked.length > 0 ? (
              <ul className="mt-4 divide-y divide-line-soft overflow-hidden rounded-xl border border-line bg-white shadow-card" aria-label="What the last check could not read">
                {snapshot.unchecked.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-start gap-x-4 gap-y-1.5 px-5 py-3.5">
                    <div className="min-w-0 flex-1">
                      <h3 className="text-sm font-medium leading-5 text-ink">{item.what}</h3>
                      <p className="mt-0.5 max-w-2xl text-sm leading-5 text-ink-soft">{item.why}</p>
                    </div>
                    <Badge tone="slate" className="mt-0.5 shrink-0">
                      {COULD_NOT_CHECK}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <Quiet>{snapshot ? 'The last check read everything it tried to read.' : 'Nothing has been checked yet, so there is nothing to list.'}</Quiet>
            )}
          </section>

          {/* ---------------- Administrator mode (version 2) ---------------- */}
          {platform.network.admin.changes.length > 0 && (
            <section aria-labelledby="network-admin">
              <SectionHeading id="network-admin" title="Administrator mode">
                Optional. Off until you switch it on.
              </SectionHeading>
              <div className="mt-4">
                <AdminCard skillOn={on} />
              </div>
            </section>
          )}

          {/* ---------------- What this skill does not do ---------------- */}
          <section aria-labelledby="network-limits">
            <SectionHeading id="network-limits" title="What this skill does not do">
              Six limits worth knowing.
            </SectionHeading>
            <SettingPanel className="mt-4">
              <NumberedList items={DOES_NOT_DO.map((text) => ({ title: <span className="font-normal text-ink-soft">{text}</span> }))} />
            </SettingPanel>
          </section>

          {/* ---------------- What is kept ---------------- */}
          <section aria-labelledby="network-kept">
            <SectionHeading id="network-kept" title="What is kept" />
            <div className="mt-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-4 rounded-xl border border-line bg-white px-5 py-4 shadow-card">
              <div className="min-w-[min(100%,18rem)] flex-1">
                <p className="max-w-2xl text-sm leading-5 text-ink">{KEPT_FULL}</p>
                <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs leading-4.5 text-ink-50">
                  <ClassChip value="restricted" />
                  {CLASS_META.restricted.summary}
                </p>
              </div>
              {/* Quiet until pressed: the confirmation that follows carries the solid red button. */}
              <Button className="shrink-0 border-deny/30 text-deny hover:border-deny/50 hover:bg-deny-soft active:bg-deny-tint" leading={<Trash2 className="size-3.5" />} disabled={!hasKept} onClick={() => setConfirmDelete(true)}>
                Delete findings now
              </Button>
            </div>
          </section>
        </div>
      </PageBody>

      <FindingPanel subject={panel.subject} open={panel.open} onOpenChange={panel.setOpen} on={on} />
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete all findings?"
        description="This deletes every finding and explanation Network security has kept. It cannot be undone. The next check starts from nothing."
        confirmLabel="Delete findings"
        cancelLabel="Keep them"
        confirmVariant="destructive"
        onConfirm={deleteFindings}
      />
    </div>
  )
}

/** A quiet panel for a section with nothing in it. Never a tick: an empty list is not a verdict. */
function Quiet({ title, flush, children }: { title?: string; /** No space above: the parent already leaves it. */ flush?: boolean; children: ReactNode }) {
  return (
    <div className={flush ? 'rounded-xl border border-line bg-paper-raised px-5 py-4' : 'mt-4 rounded-xl border border-line bg-paper-raised px-5 py-4'}>
      {title && <h3 className="text-sm font-medium leading-5 text-ink">{title}</h3>}
      <p className={title ? 'mt-0.5 text-sm leading-5 text-ink-soft' : 'text-sm leading-5 text-ink-soft'}>{children}</p>
    </div>
  )
}
