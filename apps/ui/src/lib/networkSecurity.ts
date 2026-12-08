/**
 * Network security: what the backend's last check read, its findings, a check or explanation under
 * way (GET /network-security), in the words of features/network-security/view.ts.
 *
 * The backend does the checking, on its own clock, only while the skill is added and on; this store
 * only shows it. It asks again every second while a check or an explanation is under way, and every
 * 30 seconds otherwise, so the dot in the menu and the Home row follow a check that ran by itself.
 * Nothing here reads the computer or changes it.
 */
import { create } from 'zustand'
import type { NetworkState as Live } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { findingView, snapshotView } from '@/features/network-security/view'
import { NETWORK_SKILL_ID } from '@/features/network-security/words'
import { useExtras } from './extras'
import { useStore } from './store'
import type { NetworkFinding, NetworkSnapshot } from './types'

/** A check under way. */
export interface CheckRun {
  /** How many of the four parts have been read so far. */
  done: number
  /** Nothing older is kept: the first check after adding the skill, or after deleting the findings. */
  first: boolean
  /** Asked for from one finding's panel ("Check again"). */
  finding_id?: string
}

/** An explanation written by the AI model on this computer, kept with its finding. */
export interface Explanation {
  status: 'writing' | 'done'
  text: string
  model_id?: string
}

/** What "Check again" found out about one finding. */
export interface Recheck {
  status: 'still' | 'gone' | 'failed'
  at: string
}

interface NetworkState {
  snapshot: NetworkSnapshot | null
  findings: NetworkFinding[]
  check: CheckRun | null
  failed_at: string | null
  /** The findings were deleted and no check has finished since. */
  deleted: boolean
  unseen: boolean
  explanations: Record<string, Explanation>
  rechecks: Record<string, Recheck>
}

const EMPTY: NetworkState = { snapshot: null, findings: [], check: null, failed_at: null, deleted: false, unseen: false, explanations: {}, rechecks: {} }

export const useNetwork = create<NetworkState>()(() => ({ ...EMPTY }))

const PARTS = ['connected', 'listening', 'firewall', 'sharing'] as const

/** The backend's state in the screen's shapes. Rechecks are kept until the panel shows another. */
function apply(live: Live): void {
  const before = useNetwork.getState()
  const explanations: Record<string, Explanation> = {}
  for (const e of live.explanations) explanations[e.finding_id] = { status: 'done', text: e.text, model_id: e.model_id }
  if (live.explaining) explanations[live.explaining.finding_id] = { status: 'writing', text: live.explaining.text }
  const rechecks = { ...before.rechecks }
  if (live.recheck) rechecks[live.recheck.finding_id] = { status: live.recheck.result, at: live.recheck.at }
  if (live.running?.finding_id) delete rechecks[live.running.finding_id]
  useNetwork.setState({
    snapshot: live.last_check ? snapshotView(live.last_check) : null,
    findings: live.findings.map(findingView),
    check: live.running
      ? { done: Math.max(0, PARTS.indexOf(live.running.part)), first: !live.last_check, finding_id: live.running.finding_id ?? undefined }
      : null,
    failed_at: live.failed_at,
    deleted: before.deleted && !live.last_check,
    unseen: live.unseen,
    explanations,
    rechecks: live.added ? rechecks : {},
  })
  schedule(live.running || live.explaining ? FAST_MS : SLOW_MS)
}

const FAST_MS = 1_000
const SLOW_MS = 30_000
let timer: ReturnType<typeof setTimeout> | undefined
let watching = false

function schedule(ms: number): void {
  if (!watching) return
  if (timer !== undefined) clearTimeout(timer)
  timer = setTimeout(() => void refreshNetwork(), ms)
}

const added = () => useExtras.getState().installedSkills.some((s) => s.id === NETWORK_SKILL_ID)

/** GET /network-security, while the skill is added. */
export async function refreshNetwork(): Promise<void> {
  if (!added()) {
    useNetwork.setState({ ...EMPTY })
    schedule(SLOW_MS)
    return
  }
  try {
    apply(await bridge().networkSecurity.state())
  } catch {
    schedule(SLOW_MS) // the backend is restarting: ask again later
  }
}

/** Follow the backend from now on (the app shell calls this once). */
export function watchNetwork(): () => void {
  watching = true
  void refreshNetwork()
  // Adding, switching or removing the skill shows at once.
  let was = useExtras.getState().installedSkills.find((s) => s.id === NETWORK_SKILL_ID)
  const unsubscribe = useExtras.subscribe((s) => {
    const now = s.installedSkills.find((x) => x.id === NETWORK_SKILL_ID)
    if (now?.enabled === was?.enabled && !!now === !!was) return
    was = now
    void refreshNetwork()
  })
  return () => {
    watching = false
    unsubscribe()
    if (timer !== undefined) clearTimeout(timer)
  }
}

/** True if the backend did it; otherwise a toast says it was not done. */
async function call(title: string, run: () => Promise<Live | void>): Promise<boolean> {
  try {
    const live = await run()
    if (live) apply(live)
    else await refreshNetwork()
    return true
  } catch {
    useStore.getState().toast({ kind: 'caution', title, description: 'Nothing on this computer was changed. Try again.' })
    await refreshNetwork()
    return false
  }
}

/** What the screen asks the backend for. None of it changes the computer. */
export const networkActions = {
  checkNow: () => call('Could not start a check', () => bridge().networkSecurity.check()),
  checkAgain: (findingId: string) => call('Could not start a check', () => bridge().networkSecurity.check(findingId)),
  explain: (findingId: string) => call('Could not explain this finding', () => bridge().networkSecurity.explain(findingId)),
  deleteFindings: async () => {
    if (await call('Findings not deleted', () => bridge().networkSecurity.deleteFindings())) {
      useNetwork.setState({ deleted: true, explanations: {}, rechecks: {} })
    }
  },
  markSeen: () => {
    if (!useNetwork.getState().unseen) return
    useNetwork.setState({ unseen: false })
    void bridge()
      .networkSecurity.seen()
      .catch(() => undefined)
  },
}

/** An explanation is being written: it holds the AI model, so chat waits for it (and it for chat). */
export function useExplaining(): boolean {
  return useNetwork((s) => Object.values(s.explanations).some((e) => e.status === 'writing'))
}

/** Whether the person has the skill, and whether it is switched on. */
export function useNetworkSkill(): { added: boolean; on: boolean } {
  const skill = useExtras((s) => s.installedSkills.find((x) => x.id === NETWORK_SKILL_ID))
  return { added: !!skill, on: !!skill?.enabled }
}
