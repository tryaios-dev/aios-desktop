/**
 * The words of the Network security screen: labels, the sentences fixed in docs/GLOSSARY.md, and the
 * short lines that say what state the skill is in. Change words in the glossary first, then here.
 * The OS's own names (the firewall, its settings pages) are in `@/lib/platform`.
 *
 * Never used about this computer or a finding: safe, secure, protected, threat, attack, hacker, scan,
 * score, risk level. What could not be read says "Could not check" and why. It never says other
 * devices can reach something: it says a program is listening, and that reach is not verified.
 */
import { ART } from '@/assets/icons'
import { pluralise, relativeTime } from '@/lib/format'
import type { FindingLabel, FindingSubject, NetworkAddress, NetworkFinding, NetworkPlace, NetworkSnapshot } from '@/lib/types'
import type { BadgeTone, DotTone } from '@/components/ui/chips'
import { platform } from '@/lib/platform'

export const NETWORK_SKILL_ID = 'network-security'

export const PAGE_TEXT = 'What on this computer is talking to the internet, what is listening on the network, and what has changed. AIOS only reads. It changes nothing, and nothing leaves this computer.'

/** A value that could not be read. Never a blank. */
export const COULD_NOT_CHECK = 'Could not check'

/** Under every list of steps. */
export const YOU_DO_THESE = 'AIOS does not make changes. You do these yourself.'

export const KEPT_SHORT = 'Kept encrypted on this computer for 14 days, then deleted. Not in backups.'
export const KEPT_FULL = 'Findings and explanations are kept encrypted on this computer for 14 days, then deleted. They are not put in backups, logs or diagnostic files.'

export const UNCHECKED_INTRO = 'What AIOS tried to read and could not, and why. A gap is not a pass.'

/** The one plain line for each word a person may not know, said where the word first matters. */
export const LISTENING_MEANS = 'A program that is listening is waiting for other computers to connect to it.'
export const PORT_MEANS = 'A port is the numbered door a program uses at an address.'

/** What this skill does not do, in the numbered style of "What AIOS cannot protect you from". */
export const DOES_NOT_DO = [
  'It is not antivirus. It does not look for harmful programs, and they can hide from it.',
  'It is not DDoS protection. It blocks nothing. It only reads.',
  'It checks at intervals while AIOS is open, so a short connection between two checks can be missed. It reads connections a program makes, not the short messages some programs send without one.',
  'It flags what changed since the check before. A program with no publisher that was already connected at the first check, or when the findings were deleted, is listed under What AIOS saw but not flagged.',
]

/** The four things a check reads, in the order it reads them. */
export const CHECK_PARTS = [
  { id: 'connected', label: 'Connected programs' },
  { id: 'listening', label: 'Programs that listen' },
  { id: 'firewall', label: platform.network.firewall },
  { id: 'sharing', label: 'Shared folders' },
] as const

/** Brass means worth a look. Slate means AIOS could not read something. Never the red-brown colour. */
export const LABEL: Record<FindingLabel, { text: string; tone: BadgeTone }> = {
  new: { text: 'New', tone: 'brass' },
  changed: { text: 'Changed', tone: 'brass' },
  listening: { text: 'Listening on network', tone: 'brass' },
  firewall_off: { text: 'Firewall off', tone: 'brass' },
  unchecked: { text: COULD_NOT_CHECK, tone: 'slate' },
}

/** One colour icon for each kind of thing a finding is about. */
export const SUBJECT_ART: Record<FindingSubject, string> = {
  program: ART.computer,
  listening: ART.network,
  firewall: ART.settings,
  share: ART.folder,
}

export const PLACE: Record<NetworkPlace, string> = { internet: 'Internet', local_network: 'Your network' }

export const SCOPE = { this_computer: 'This computer only', network: 'On the network' } as const

export const addressWords = (a: NetworkAddress) => `${a.address}, port ${a.port}`

/** "Internet", "Your network", or both when a program talks to both. */
export function placesWords(addresses: NetworkAddress[]): string {
  const places = [...new Set(addresses.map((a) => a.place))]
  return places.length === 1 ? PLACE[places[0]] : 'Internet and your network'
}

/** When a line was first seen; nothing older than 14 days is kept. */
export const firstSeenWords = (iso: string | null) => (iso ? relativeTime(iso) : '14 days ago or more')

export interface FindingCounts {
  total: number
  /** Labelled New. */
  fresh: number
  /** Labelled Changed. */
  changed: number
}

export function countFindings(findings: Pick<NetworkFinding, 'label'>[]): FindingCounts {
  let fresh = 0
  let changed = 0
  for (const f of findings) {
    if (f.label === 'new') fresh += 1
    else if (f.label === 'changed') changed += 1
  }
  return { total: findings.length, fresh, changed }
}

/** "3 findings, 1 new", "2 findings", "Nothing to report". Never a verdict on the computer. */
export function findingsHeadline(findings: Pick<NetworkFinding, 'label'>[]): string {
  const { total, fresh, changed } = countFindings(findings)
  if (total === 0) return 'Nothing to report'
  return [pluralise(total, 'finding'), fresh ? `${fresh} new` : null, changed ? `${changed} changed` : null].filter(Boolean).join(', ')
}

export const lastCheckWords = (snapshot: Pick<NetworkSnapshot, 'checked_at'> | null) => (snapshot ? `Last check ${relativeTime(snapshot.checked_at)}` : 'Not checked yet')

/**
 * The skill in one line and one state word, for Home and anywhere else it is summed up.
 * Brass when something is new or changed, green when it is on, neutral when it is off.
 */
export function networkSummary({ on, snapshot, findings, checking, deleted }: { on: boolean; snapshot: Pick<NetworkSnapshot, 'checked_at'> | null; findings: Pick<NetworkFinding, 'label'>[]; checking: boolean; deleted: boolean }): { tone: DotTone; state: string; line: string } {
  if (!on) return { tone: 'neutral', state: 'Off', line: 'Off. Nothing is being checked.' }
  if (!snapshot) {
    if (checking) return { tone: 'green', state: 'Checking', line: 'The first check is running.' }
    return { tone: 'green', state: 'On', line: deleted ? 'Findings deleted. The next check starts from nothing.' : 'Not checked yet.' }
  }
  const { total, fresh, changed } = countFindings(findings)
  const line = `${findingsHeadline(findings)}. ${lastCheckWords(snapshot)}.`
  if (fresh > 0) return { tone: 'brass', state: `${fresh} new`, line }
  if (changed > 0) return { tone: 'brass', state: `${changed} changed`, line }
  return { tone: 'green', state: 'On', line: total === 0 ? `Nothing to report. ${lastCheckWords(snapshot)}.` : line }
}
