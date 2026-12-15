/**
 * Network security in words. The backend sends what a check read and which rule made each finding
 * (codes and data, @aios/bridge-contract `NetworkState`); this module turns that into what the screen
 * shows: one sentence per finding, its facts, why it matters, how sure the check is and the steps.
 * Every sentence the skill shows is written here or in ./words.ts, and the OS's own names come from
 * `@/lib/platform`. The steps are what a person does in the OS: AIOS changes nothing.
 */
import type { NetworkAdmin, NetworkFinding as LiveFinding, NetworkSnapshot as LiveSnapshot } from '@aios/bridge-contract'
import { pluralise, relativeTime } from '@/lib/format'
import { platform } from '@/lib/platform'
import type { ConnectedProgram, FindingSubject, ListeningProgram, NetworkAddress, NetworkFinding, NetworkSnapshot, SharedFolder, UncheckedItem } from '@/lib/types'
import { addressWords, CHECK_PARTS, COULD_NOT_CHECK, LISTENING_MEANS, PLACE, placesWords } from './words'

type LiveProgram = NonNullable<LiveFinding['program']>
type LiveShare = NonNullable<LiveFinding['share']>
type LiveAccess = NonNullable<LiveShare['file_access']>[number]
type LiveBurst = NonNullable<LiveFinding['burst']>
type LiveFileBurst = NonNullable<LiveFinding['file_burst']>
type LivePattern = NonNullable<LiveFinding['pattern']>

const N = platform.network

/** Ports used to reach a computer from outside, as a person would name what listens there. */
const PORT_NAMES: Record<number, string> = {
  21: 'File transfer (FTP)',
  22: 'Remote sign-in (SSH)',
  23: 'Remote sign-in (Telnet)',
  139: 'File sharing',
  445: 'File sharing',
  3389: N.remoteDesktop,
  5900: 'Screen sharing (VNC)',
  5985: 'Remote management',
  5986: 'Remote management',
}

/* ---------------- Programs ---------------- */

const fileName = (path: string) => path.split(/[\\/]/).at(-1) ?? path
const folderOf = (path: string | null) => (path ? path.slice(0, Math.max(0, path.length - fileName(path).length - 1)) || path : COULD_NOT_CHECK)

/** What a person would call it: AIOS, the service a shared host runs, or the program. */
export function programName(p: LiveProgram): string {
  if (p.own) return 'AIOS'
  const services = p.services ?? []
  if (services.length === 1) return services[0]
  if (services.length > 1) return `${services[0]} and ${services.length - 1} more`
  return p.name
}

const programFile = (p: LiveProgram) => (p.own ? 'AIOS' : p.path ? fileName(p.path) : p.name)

/** Read and named, read and naming none, or not read. "No publisher named" was read: it is not "Could not check". */
export function publisherWords(p: LiveProgram): string {
  if (p.own) return 'AIOS'
  switch (p.publisher.status) {
    case 'named':
      return p.publisher.name ?? COULD_NOT_CHECK
    case 'none':
      return 'No publisher named'
    case 'invalid':
      return 'Its signature does not check out'
    default:
      return COULD_NOT_CHECK
  }
}

function seen(p: LiveProgram, id: string, checkedAt: string) {
  return {
    id,
    name: programName(p),
    file: programFile(p),
    publisher: publisherWords(p),
    folder: p.own ? 'AIOS' : folderOf(p.path),
    first_seen: p.first_seen ?? null,
    last_seen: checkedAt,
  }
}

export const connectedRowId = (key: string) => `c:${key}`
export const listeningRowId = (key: string, port: number) => `l:${key}:${port}`
export const shareRowId = (name: string) => `s:${name.toLowerCase()}`
export const firewallRowId = (network: string) => `fw-${network}`

/* ---------------- Shared folders ---------------- */

const RIGHTS = { read: 'to read', change: 'to change', full: 'with full control' } as const

/** "Everyone, to read; Administrators of this computer, with full control". Accounts by SID, in any language. */
export function accessWords(access: LiveAccess[] | null): string | null {
  if (access === null) return null
  if (access.length === 0) return 'Nobody'
  return access.map((a) => `${N.accounts[a.sid] ?? a.who ?? a.sid}, ${RIGHTS[a.rights]}`).join('; ')
}

function share(s: LiveShare): SharedFolder {
  return { id: shareRowId(s.name), name: s.name, path: s.path ?? COULD_NOT_CHECK, share_access: accessWords(s.share_access), file_access: accessWords(s.file_access) }
}

/* ---------------- Could not check ---------------- */

const PART_LABEL: Record<LiveSnapshot['unchecked'][number]['part'], string> = {
  ...(Object.fromEntries(CHECK_PARTS.map((p) => [p.id, p.label])) as Record<(typeof CHECK_PARTS)[number]['id'], string>),
  logs: `${platform.os}'s own logs`,
}

function uncheckedWhat(u: LiveSnapshot['unchecked'][number]): string {
  if (!u.item) return PART_LABEL[u.part]
  if (u.part === 'logs') return N.admin.logs[u.item as keyof typeof N.admin.logs] ?? PART_LABEL.logs
  if (u.part === 'firewall') {
    if (u.item === 'other_firewalls') return 'Whether another firewall is on'
    const network = N.networks[u.item as keyof typeof N.networks]
    return network ? `${N.firewall}, ${network.toLowerCase()}` : PART_LABEL.firewall
  }
  if (u.part === 'sharing') return `Who can open the ${u.item} folder`
  return u.item
}

/* ---------------- The snapshot ---------------- */

export function snapshotView(s: LiveSnapshot): NetworkSnapshot {
  const at = s.checked_at
  const connected: ConnectedProgram[] = s.connected.map((c) => ({
    ...seen(c.program, connectedRowId(c.program.key), at),
    addresses: c.remotes,
    more: c.more_remotes ?? 0,
  }))
  const listening: ListeningProgram[] = s.listening.map((x) => {
    const row = seen(x.program, listeningRowId(x.program.key, x.port), at)
    return { ...row, name: x.scope === 'network' && PORT_NAMES[x.port] && !x.program.own ? PORT_NAMES[x.port] : row.name, port: x.port, scope: x.scope }
  })
  const kinds = ['domain', 'private', 'public'] as const
  return {
    checked_at: at,
    connected,
    listening,
    firewall: kinds.map((network) => ({ network, on: s.firewall?.profiles.find((p) => p.kind === network)?.on ?? null })),
    shares: s.shares ? s.shares.map(share) : null,
    other_firewalls: s.firewall ? s.firewall.others : null,
    unchecked: s.unchecked.map((u, i) => ({ id: `u${i}:${u.part}:${u.item ?? ''}`, what: uncheckedWhat(u), why: N.reasons[u.reason] }) satisfies UncheckedItem),
  }
}

/* ---------------- Findings ---------------- */

const STEPS_FIND_PROGRAM = (file: string) => [
  `Open ${N.taskManager} (${N.taskManagerKeys}), find ${file} under Details, right-click it and choose Open file location.`,
  'Right-click the file, choose Properties, and look on the Digital Signatures and Details tabs for a publisher you recognise.',
  `Look in ${N.installedApps} for something installed recently. If you did not mean to install it, remove it there.`,
  'Not sure what it is? Ask whoever looks after this computer before you remove anything.',
]

const addressesFact = (addresses: NetworkAddress[]) => ({
  k: addresses.length === 1 ? 'Address and port' : 'Addresses and ports',
  v: addresses
    .slice(0, 5)
    .map(addressWords)
    .join('; ') + (addresses.length > 5 ? ` and ${addresses.length - 5} more` : ''),
  mono: true,
})

function programFacts(p: LiveProgram) {
  return [
    { k: 'Program', v: programFile(p), mono: true },
    { k: 'Publisher', v: publisherWords(p) },
    { k: 'Folder', v: folderOf(p.path), mono: true },
  ]
}

type Words = Pick<NetworkFinding, 'subject' | 'sentence' | 'first_step' | 'facts' | 'why' | 'certain' | 'not_verified' | 'steps' | 'rows'>

function unsignedConnected(f: LiveFinding, p: LiveProgram): Words {
  const remotes = f.remotes ?? []
  const file = programFile(p)
  const invalid = p.publisher.status === 'invalid'
  const where = placesWords(remotes) === 'Internet' ? 'the internet' : placesWords(remotes) === 'Your network' ? 'your network' : 'the internet and your network'
  return {
    subject: 'program',
    sentence: `A program that ${invalid ? 'has a signature that does not check out' : 'names no publisher'}, ${file}, is connected to ${where}.`,
    first_step: 'Check its publisher and folder first.',
    facts: [...programFacts(p), addressesFact(remotes), { k: 'Where that is', v: placesWords(remotes) }],
    why: `Most programs that connect to ${where} are ordinary. This one ${invalid ? 'carries a signature that does not match the file' : 'does not say who made it'}, so it is worth knowing what it is and who put it there.`,
    certain: p.path ? 'the program is running from this folder and is connected to these addresses.' : 'the program is connected to these addresses.',
    not_verified: 'who made it, and what it is for. AIOS does not read what a program sends.',
    steps: STEPS_FIND_PROGRAM(file),
    rows: [connectedRowId(p.key)],
  }
}

function listeningOnNetwork(f: LiveFinding, p: LiveProgram): Words {
  const ports = f.ports ?? []
  const named = [...new Set(ports.map((port) => PORT_NAMES[port]).filter(Boolean))]
  const what = named.length ? named.join(' and ') : programFile(p)
  const plural = named.length > 1
  const portsText = ports.map(String).join(', ')
  const steps: string[] = []
  if (named.includes(N.remoteDesktop)) steps.push(`${N.remoteDesktop}: open ${N.remoteDesktopPage} and switch ${N.remoteDesktop} off.`)
  if (named.includes('File sharing')) steps.push(`File sharing: open ${N.sharingPage} and switch ${N.fileSharing} off for the kind of network you are on.`)
  if (steps.length === 0) steps.push(...STEPS_FIND_PROGRAM(programFile(p)))
  steps.push('Come back here and press Check again to see whether it is still listening.')
  return {
    subject: 'listening',
    sentence: `${what} ${plural ? 'are' : 'is'} listening on your network. Whether other devices can reach ${plural ? 'them' : 'it'} is not verified.`,
    first_step: named.length ? `Not needed? Switch ${plural ? 'them' : 'it'} off.` : 'Find out what installed it.',
    facts: [...programFacts(p), { k: ports.length === 1 ? 'Port' : 'Ports', v: portsText, mono: true }, { k: 'Listening', v: 'On the network' }],
    why: named.length
      ? `${LISTENING_MEANS} That is how ${plural ? 'these work' : 'this works'}, so it is expected if you use ${plural ? 'them' : 'it'}. If you do not, there is no reason to leave ${plural ? 'them' : 'it'} waiting.`
      : `${LISTENING_MEANS} This one does not say who made it, so it is worth knowing what it is before you leave it waiting.`,
    certain: `${plural ? 'they are' : 'it is'} listening on port${ports.length === 1 ? '' : 's'} ${portsText}.`,
    not_verified: named.length ? `whether other devices can reach ${plural ? 'them' : 'it'}.` : 'who made it, and whether other devices can reach it.',
    steps,
    rows: ports.map((port) => listeningRowId(p.key, port)),
  }
}

function firewallOff(f: LiveFinding): Words {
  const network = f.firewall ?? 'public'
  const name = N.networks[network].toLowerCase().replace(/ network$/, ' networks')
  const changed = f.label === 'changed'
  return {
    subject: 'firewall',
    sentence: changed ? `The firewall for ${name} was switched off since the last check.` : `The firewall for ${name} is off.`,
    first_step: `Switch it back on in ${N.securityApp}.`,
    facts: [{ k: `${N.firewall}, ${name}`, v: 'Off' }, ...(changed ? [{ k: 'At the check before', v: 'On' }] : []), { k: 'Another firewall on', v: f.others_unknown ? COULD_NOT_CHECK : 'None' }],
    why: `${N.firewall} decides which connections from other computers are let in. With it off for ${name}, nothing filters connections to the programs that are listening when this computer is on such a network.`,
    certain: changed ? 'it is off now, and it was on at the check before.' : 'it is off now.',
    not_verified: f.others_unknown ? 'whether another firewall is on in its place, and who or what switched it off.' : 'who or what switched it off.',
    steps: [
      `Open ${N.securityApp} and choose ${N.firewallPage}.`,
      `Choose ${N.networks[network]} and switch ${N.firewallSwitch} on.`,
      'If it switches itself off again, a program or a setting from your organisation is changing it. Ask whoever looks after this computer.',
    ],
    rows: [firewallRowId(network)],
  }
}

function shareFinding(f: LiveFinding, s: LiveShare): Words {
  const unread = s.share_access === null || s.file_access === null
  const isNew = f.kind === 'share_new'
  const where = s.path ?? COULD_NOT_CHECK
  return {
    subject: 'share',
    sentence: isNew ? `The ${s.name} folder was shared since the last check.${unread ? ' AIOS could not check who can open it.' : ''}` : `The ${s.name} folder is shared. AIOS could not check who can open it.`,
    first_step: isNew ? 'Look at who can open it.' : 'Look at its sharing settings.',
    facts: [
      { k: 'Folder', v: s.name },
      { k: 'Where it is', v: where, mono: true },
      { k: 'Who can open the share', v: accessWords(s.share_access) ?? COULD_NOT_CHECK },
      { k: 'Who can open the files', v: accessWords(s.file_access) ?? COULD_NOT_CHECK },
    ],
    why: unread
      ? 'A shared folder can be opened from other computers by whoever it is shared with. AIOS could not read that list, so it cannot tell you who that is.'
      : 'A shared folder can be opened from other computers by whoever it is shared with. This one was not shared at the check before.',
    certain: isNew ? 'the folder is shared, and it was not at the check before.' : 'the folder is shared.',
    not_verified: unread ? 'who can open it.' : 'who shared it, and why.',
    steps: [
      `In ${N.fileExplorer}, right-click the ${s.name} folder (${where}) and choose Properties.`,
      'On the Sharing tab, choose Advanced Sharing, then Permissions, to see who can open the share.',
      'On the Security tab, see who can open the files inside.',
      'Remove anyone who should not be there, or stop sharing the folder if nobody needs it.',
    ],
    rows: [shareRowId(s.name)],
  }
}

/* ---------------- Version 2: from the OS's own logs ---------------- */

/** How a sign-in was tried, by the OS's logon type. */
const SIGN_IN_HOW: Record<number, string> = {
  3: 'File sharing or another sign-in over the network',
  8: 'A sign-in over the network with the password sent in clear',
  10: N.remoteDesktop,
}

const fromWhere = (b: LiveBurst) => (b.place === 'local_network' ? 'one device on your network' : b.place === 'internet' ? 'one address on the internet' : 'another computer')

const burstFacts = (b: LiveBurst) => [
  ...(b.source ? [{ k: 'From', v: `${b.source} (${b.place ? PLACE[b.place] : 'Not given'})`, mono: true }] : []),
  { k: 'When', v: `${relativeTime(b.ended_at)}, over ${pluralise(b.minutes, 'minute')}` },
]

const FIND_DEVICE = 'Find the device with this address: your router lists the devices connected to it, by address and name.'
const ASK = 'Not sure what it is? Ask whoever looks after this computer or your network.'

function failedSignIns(b: LiveBurst): Words {
  const types = b.logon_types ?? []
  const how = types.map((t) => SIGN_IN_HOW[t]).filter(Boolean)
  const local = b.place === 'local_network'
  const steps: string[] = []
  if (local) steps.push(FIND_DEVICE)
  if (types.includes(10)) steps.push(`${N.remoteDesktop} not needed? Switch it off in ${N.remoteDesktopPage}.`)
  if (types.includes(3)) steps.push(`File sharing not needed? Switch ${N.fileSharing} off in ${N.sharingPage}.`)
  steps.push(`Make sure your account has a long password, not only a PIN, in ${N.admin.signInPage}.`, ASK)
  return {
    subject: 'sign_in',
    sentence: `${b.count} failed sign-in attempts to this computer in ${pluralise(b.minutes, 'minute')}, from ${fromWhere(b)}.`,
    first_step: local ? 'Find that device.' : 'Switch off what lets other computers sign in, if you do not use it.',
    facts: [
      { k: 'Failed attempts', v: String(b.count) },
      ...burstFacts(b),
      ...(b.workstation ? [{ k: 'The name it gave itself', v: b.workstation, mono: true }] : []),
      { k: 'How', v: how.length ? how.join('; ') : 'Over the network' },
      { k: 'Names tried that are not accounts here', v: `${b.unknown_accounts ?? 0} of ${b.count}` },
    ],
    why: 'Someone or something tried to sign in to this computer from another device, many times in a short time. A wrong password now and then is normal. This many from one place in minutes is not how a person signs in.',
    certain: `${platform.os} noted these failed sign-ins, from this address, at this time.`,
    not_verified: 'who or what was behind them, and whether a later attempt worked. AIOS reads failed sign-ins only, and never the names typed.',
    steps,
    rows: [],
  }
}

/** Desktop, Documents and Pictures, as a list in words. */
function foldersWords(folders: LiveFileBurst['folders']): string {
  const names = folders.map((f) => N.admin.folders[f])
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : (names[0] ?? 'your folders')
}

const logProgram = (path: string | null, name: string) => (path ? fileName(path) : name)

function folderBurst(b: LiveFileBurst): Words {
  const file = logProgram(b.program_path, b.program_name)
  return {
    subject: 'files',
    sentence: `${b.count} files in ${foldersWords(b.folders)} were changed within ${pluralise(b.minutes, 'minute')} by one program, ${file}.`,
    first_step: 'Check the program. Do not know it? Go offline and ask for help.',
    facts: [
      { k: 'Program', v: file, mono: true },
      { k: 'Folder', v: folderOf(b.program_path), mono: true },
      { k: 'Where', v: foldersWords(b.folders) },
      { k: 'Files made or overwritten', v: String(b.made) },
      { k: 'Files deleted', v: String(b.deleted) },
      { k: 'When', v: `${relativeTime(b.ended_at)}, over ${pluralise(b.minutes, 'minute')}` },
    ],
    why: 'Programs rarely change this many of your files at once. Copying, moving or syncing a folder can do it. So can a harmful program that scrambles files so they can no longer be opened.',
    certain: `${platform.os} noted these file changes by this program, at this time.`,
    not_verified: 'what changed inside the files, and whether they still open. AIOS keeps only how many files changed, never their names.',
    steps: [
      'Were you copying, moving or syncing files just then? Then this is most likely that.',
      `Open a few files you changed recently in ${foldersWords(b.folders)} and check that they still open.`,
      'If they do not open, or you do not know the program: switch off Wi-Fi or unplug the network cable, and ask whoever looks after this computer before you do anything else.',
      ...STEPS_FIND_PROGRAM(file).slice(0, 2),
    ],
    rows: [],
  }
}

function knownPattern(p: LivePattern): Words {
  const file = logProgram(p.program_path, p.program_name)
  const where = [
    ...(p.site ? [{ k: 'Site', v: p.site, mono: true }] : []),
    ...(p.address ? [{ k: 'Address and port', v: p.port ? `${p.address}:${p.port}` : p.address, mono: true }] : []),
  ]
  return {
    subject: 'pattern',
    sentence: `${file} ${N.admin.patterns[p.group]}`,
    first_step: 'Find out what the program is.',
    facts: [
      { k: 'Program', v: file, mono: true },
      { k: 'Folder', v: folderOf(p.program_path), mono: true },
      ...where,
      { k: 'Times seen', v: String(p.count ?? 1) },
      { k: 'Rule', v: p.title },
      { k: 'Rule by', v: `${p.author} (SigmaHQ, Detection Rule License 1.1)` },
    ],
    why: 'This matches a rule that security researchers wrote and share openly (SigmaHQ), reviewed for AIOS. It looks for something ordinary programs rarely do. It can also match a tool you use on purpose.',
    certain: `${platform.os} noted the program doing this.`,
    not_verified: 'why it did it, or what it sent. AIOS does not read what a program sends.',
    steps: [
      'Do you use this on purpose, such as a remote-support tool you installed yourself? Then you can leave it.',
      ...STEPS_FIND_PROGRAM(file),
    ],
    rows: [],
  }
}

const UNKNOWN: Words = {
  subject: 'program' as FindingSubject,
  sentence: 'Something the last check flagged.',
  first_step: 'Update AIOS to read this finding in full.',
  facts: [],
  why: '',
  certain: '',
  not_verified: '',
  steps: [],
  rows: [],
}

export function findingView(f: LiveFinding): NetworkFinding {
  let words: Words = UNKNOWN
  if (f.kind === 'unsigned_program_connected' && f.program) words = unsignedConnected(f, f.program)
  else if (f.kind === 'listening_on_network' && f.program) words = listeningOnNetwork(f, f.program)
  else if (f.kind === 'firewall_off') words = firewallOff(f)
  else if ((f.kind === 'share_new' || f.kind === 'share_unchecked') && f.share) words = shareFinding(f, f.share)
  else if (f.kind === 'failed_sign_ins' && f.burst) words = failedSignIns(f.burst)
  else if (f.kind === 'folder_burst' && f.file_burst) words = folderBurst(f.file_burst)
  else if (f.kind === 'known_pattern' && f.pattern) words = knownPattern(f.pattern)
  return { id: f.id, label: f.label, first_seen: f.first_seen, last_seen: f.last_seen, ...words }
}

export { PLACE }

/** The administrator card's line of watched folders: which ones, or why none (F9). */
export function adminFolders(admin: NetworkAdmin): string {
  if (admin.folders_off) return N.admin.foldersOff[admin.folders_off]
  const names = (admin.folders ?? []).map((f) => N.admin.folders[f])
  const unread = (admin.folders_unread ?? []).map((f) => `${N.admin.folders[f]} ${N.admin.foldersUnread}`)
  if (!names.length && !unread.length) return 'None found'
  if (!unread.length) return names.join(', ')
  // Each "not watched" line ends with its own full stop, so join with a space.
  return [names.length ? `${names.join(', ')}.` : '', ...unread].filter(Boolean).join(' ')
}
