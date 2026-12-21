import { describe, expect, it } from 'vitest'
import type { NetworkFinding, NetworkSnapshot } from '@aios/bridge-contract'
import { platform } from '@/lib/platform'
import { accessWords, adminFolders, findingView, snapshotView } from './view'
import { COULD_NOT_CHECK, findingsHeadline, networkSummary } from './words'

const AT = '2026-12-04T09:40:00Z'
const UPDATER = { key: 'c:\\programdata\\updater\\updater.exe', name: 'updater.exe', path: 'C:\\ProgramData\\Updater\\updater.exe', publisher: { status: 'none' as const }, first_seen: AT }
const HIDDEN = { key: 'name:hidden.exe', name: 'hidden.exe', path: null, publisher: { status: 'unknown' as const }, first_seen: null }
const base = { first_seen: AT, last_seen: AT }

describe('Network security in words', () => {
  it('words every kind of finding with a sentence, a first step and steps, and never a verdict', () => {
    const findings: NetworkFinding[] = [
      { id: '1', kind: 'unsigned_program_connected', label: 'new', ...base, program: UPDATER, remotes: [{ address: '203.0.113.142', port: 8443, place: 'internet' }] },
      { id: '2', kind: 'listening_on_network', label: 'listening', ...base, program: { ...HIDDEN, name: 'System' }, ports: [139, 445] },
      { id: '3', kind: 'firewall_off', label: 'changed', ...base, firewall: 'public', others_unknown: true },
      { id: '4', kind: 'share_unchecked', label: 'unchecked', ...base, share: { name: 'Clients', path: 'D:\\Shared\\Clients', share_access: null, file_access: [] } },
      { id: '5', kind: 'share_new', label: 'new', ...base, share: { name: 'Projects', path: 'D:\\Projects', share_access: [], file_access: [] } },
    ]
    for (const f of findings) {
      const v = findingView(f)
      expect(v.sentence.length).toBeGreaterThan(20)
      expect(v.first_step).not.toBe('')
      expect(v.steps.length).toBeGreaterThan(1)
      expect(v.rows.length).toBeGreaterThan(0)
      expect(JSON.stringify(v)).not.toMatch(/\b(safe|secure|protected|threat|attack|hacker|scan|score)\b/i)
    }
    const [updater, sharing, firewall, clients] = findings.map(findingView)
    expect(updater.sentence).toContain('updater.exe')
    expect(updater.facts.find((x) => x.k === 'Publisher')?.v).toBe('No publisher named')
    expect(sharing.sentence).toBe('File sharing is listening on your network. Whether other devices can reach it is not verified.')
    expect(firewall.sentence).toBe('The firewall for public networks was switched off since the last check.')
    expect(firewall.not_verified).toContain('another firewall')
    expect(clients.facts.find((x) => x.k === 'Who can open the share')?.v).toBe(COULD_NOT_CHECK)
  })

  it('says "Could not check" for what was not read, never a blank', () => {
    const snap: NetworkSnapshot = {
      checked_at: AT,
      connected: [{ program: HIDDEN, remotes: [{ address: '198.51.100.7', port: 443, place: 'internet' }] }],
      listening: [],
      firewall: null,
      shares: null,
      unchecked: [
        { part: 'firewall', reason: 'failed' },
        { part: 'sharing', reason: 'needs_administrator', item: 'Clients' },
      ],
    }
    const v = snapshotView(snap)
    expect(v.connected[0]).toMatchObject({ publisher: COULD_NOT_CHECK, folder: COULD_NOT_CHECK, first_seen: null })
    expect(v.firewall.map((p) => p.on)).toEqual([null, null, null])
    expect(v.shares).toBeNull()
    expect(v.unchecked.map((u) => u.what)).toEqual([expect.any(String), 'Who can open the Clients folder'])
    expect(v.unchecked[1].why).toMatch(/administrator/)
  })

  it('names accounts by SID, in any language', () => {
    expect(accessWords([{ who: 'Jeder', sid: 'S-1-1-0', rights: 'read' }])).toBe('Everyone, to read')
    expect(accessWords([])).toBe('Nobody')
    expect(accessWords(null)).toBeNull()
  })

  it('words the failed sign-ins finding, without a verdict and without the names typed', () => {
    const burst = { source: '192.168.1.23', place: 'local_network' as const, count: 41, started_at: AT, ended_at: AT, minutes: 10 }
    const findings: NetworkFinding[] = [
      { id: '6', kind: 'failed_sign_ins', label: 'new', ...base, burst: { ...burst, workstation: 'KALI', logon_types: [3, 10], unknown_accounts: 30 } },
    ]
    const [signIns] = findings.map(findingView)
    expect(signIns.steps.length).toBeGreaterThan(1)
    expect(JSON.stringify(signIns)).not.toMatch(/\b(safe|secure|protected|threat|attack|hacker|scan|score)\b/i)
    expect(signIns.subject).toBe('sign_in')
    expect(signIns.sentence).toBe('41 failed sign-in attempts to this computer in 10 minutes, from one device on your network.')
    expect(signIns.first_step).toBe('Find that device.')
    expect(signIns.facts.find((x) => x.k === 'Names tried that are not accounts here')?.v).toBe('30 of 41')
    expect(signIns.steps.some((s) => s.includes('Remote Desktop'))).toBe(true)
  })

  it('says every program can read the logs while administrator mode is on', () => {
    expect(platform.network.admin.everyProgram).toMatch(/every program you run/)
    expect(platform.network.admin.changes.join(' ')).toMatch(/every program you run/)
  })

  it('says which folders are watched, which could not be found, and why none are', () => {
    const on = { on: true }
    expect(adminFolders({ ...on, folders: ['desktop', 'documents', 'pictures'] })).toBe('Desktop, Documents, Pictures')
    expect(adminFolders({ ...on, folders: ['desktop'], folders_unread: ['documents'] })).toBe(
      'Desktop. Documents not watched: Windows did not say where it is, or it is outside your user folder.',
    )
    expect(adminFolders({ ...on, folders: ['documents'], folders_unread: ['desktop', 'pictures'] })).toBe(
      'Documents. Desktop not watched: Windows did not say where it is, or it is outside your user folder. ' +
        'Pictures not watched: Windows did not say where it is, or it is outside your user folder.',
    )
    expect(adminFolders({ ...on, folders: [], folders_unread: ['pictures'] })).toBe(
      'Pictures not watched: Windows did not say where it is, or it is outside your user folder.',
    )
    // Switched on before folders were watched: the way to add them, not "None found".
    expect(adminFolders({ ...on, folders: [], folders_off: 'update' })).toMatch(/off and on again/)
    expect(adminFolders({ ...on, folders: [], folders_off: 'company' })).toMatch(/organisation's Sysmon/)
    expect(adminFolders({ ...on, folders: [], folders_off: 'not_read' })).toMatch(/not being read/)
    expect(adminFolders({ ...on, folders: [] })).toBe('None found')
  })

  it('words a burst of file changes with counts and folders, never file names', () => {
    const fileBurst = { program_name: 'run.exe', program_path: 'C:\\Users\\Public\\run.exe', folders: ['documents' as const, 'pictures' as const], made: 60, deleted: 60, count: 120, started_at: AT, ended_at: AT, minutes: 2 }
    const view = findingView({ id: '9', kind: 'folder_burst', label: 'new', ...base, file_burst: fileBurst })
    expect(view.subject).toBe('files')
    expect(view.sentence).toBe('120 files in Documents and Pictures were changed within 2 minutes by one program, run.exe.')
    expect(view.facts.find((x) => x.k === 'Files deleted')?.v).toBe('60')
    expect(JSON.stringify(view)).not.toMatch(/\b(safe|secure|protected|threat|attack|hacker|scan|score)\b/i)
  })

  it('words a known warning sign and names the rule and its author', () => {
    const pattern = { rule_id: 'r', title: 'Outbound RDP Connections Over Non-Standard Tools', author: 'Markus Neis', url: 'https://github.com/SigmaHQ/sigma', group: 'remote_desktop' as const, program_name: 'tool.exe', program_path: 'C:\\Users\\Sam\\Downloads\\tool.exe', address: '198.51.100.9', port: 3389, count: 2 }
    const view = findingView({ id: '10', kind: 'known_pattern', label: 'new', ...base, pattern })
    expect(view.subject).toBe('pattern')
    expect(view.sentence).toBe("tool.exe opened a Remote Desktop connection, and is not Windows' own Remote Desktop.")
    expect(view.facts.find((x) => x.k === 'Rule by')?.v).toContain('Markus Neis')
    expect(view.facts.find((x) => x.k === 'Address and port')?.v).toBe('198.51.100.9:3389')
    expect(JSON.stringify(view)).not.toMatch(/\b(safe|secure|protected|threat|attack|hacker|scan|score)\b/i)
  })

  it('never says "Nothing to report" when the programs could not be read (R6, the Flatpak)', () => {
    const snap: NetworkSnapshot = { checked_at: AT, connected: [], listening: [], firewall: null, shares: null, unchecked: [{ part: 'connected', reason: 'access_denied' }] }
    const v = snapshotView(snap)
    expect(v.programs_unread).toBe(true)
    expect(findingsHeadline([], v.programs_unread)).toBe('Could not check your programs')
    expect(networkSummary({ on: true, snapshot: v, findings: [], checking: false, deleted: false }).line).not.toMatch(/Nothing to report/)
    expect(snapshotView({ ...snap, unchecked: [] }).programs_unread).toBe(false)
    expect(findingsHeadline([])).toBe('Nothing to report')
  })

  it('names the log a gap is about', () => {
    const snap: NetworkSnapshot = { checked_at: AT, connected: [], listening: [], firewall: null, shares: null, unchecked: [{ part: 'logs', reason: 'not_on', item: 'activity_log' }] }
    expect(snapshotView(snap).unchecked[0].what).toBe('Activity log (Sysmon, built into Windows 11)')
  })
})
