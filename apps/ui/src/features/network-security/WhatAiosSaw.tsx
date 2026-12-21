import type { ReactNode } from 'react'
import { ART } from '@/assets/icons'
import { cn } from '@/lib/cn'
import type { ConnectedProgram, FindingLabel, FirewallProfile, ListeningProgram, NetworkSnapshot, SharedFolder } from '@/lib/types'
import { platform } from '@/lib/platform'
import { StatusDot, type DotTone } from '@/components/ui/chips'
import { Segmented } from '@/components/ui/fields'
import { FindingLabelBadge } from './FindingsList'
import type { PanelFact, PanelSubject } from './subject'
import { firewallRowId } from './view'
import { COULD_NOT_CHECK, LISTENING_MEANS, PLACE, PORT_MEANS, SCOPE, addressWords, firstSeenWords, placesWords } from './words'

const WINDOWS = platform.network

export type SawTab = 'connected' | 'listening' | 'firewall'


const firewallWords = (on: FirewallProfile['on']) => (on === null ? COULD_NOT_CHECK : on ? 'On' : 'Off')
/** Green means on. Brass means worth a look. Neutral means it could not be read. */
const firewallTone = (on: FirewallProfile['on']): DotTone => (on === null ? 'neutral' : on ? 'green' : 'brass')

/* ---------------- What the panel shows for one line ---------------- */

const programFacts = (p: { name: string; file: string; publisher: string; folder: string }): PanelFact[] => [
  { k: 'Program', v: p.name },
  ...(p.file !== p.name ? [{ k: 'File', v: p.file, mono: true }] : []),
  { k: 'Publisher', v: p.publisher },
  { k: 'Folder', v: p.folder, mono: true },
]

function connectedSubject(p: ConnectedProgram): PanelSubject {
  return {
    kind: 'row',
    id: p.id,
    art: ART.computer,
    title: p.name,
    facts: [
      ...programFacts(p),
      {
        k: p.addresses.length === 1 ? 'Address and port' : 'Addresses and ports',
        v: (
          <ul className="flex flex-col gap-1">
            {p.more > 0 && <li className="text-xs text-ink-50">and {p.more} more</li>}
            {p.addresses.map((a) => (
              <li key={`${a.address}:${a.port}`}>
                <span className="break-all font-mono text-xs tracking-[0.02em]">{addressWords(a)}</span> <span className="whitespace-nowrap text-xs text-ink-50">· {PLACE[a.place]}</span>
              </li>
            ))}
          </ul>
        ),
      },
    ],
    first_seen: p.first_seen,
    last_seen: p.last_seen,
  }
}

function listeningSubject(p: ListeningProgram): PanelSubject {
  return {
    kind: 'row',
    id: p.id,
    art: ART.network,
    title: p.name,
    facts: [...programFacts(p), { k: 'Port', v: String(p.port), mono: true }, { k: 'Listening', v: p.scope === 'network' ? `${SCOPE.network}. Whether other devices can reach it is not verified.` : SCOPE.this_computer }],
    first_seen: p.first_seen,
    last_seen: p.last_seen,
  }
}

function firewallSubject(profile: FirewallProfile): PanelSubject {
  return {
    kind: 'row',
    id: firewallRowId(profile.network),
    art: ART.settings,
    title: `${WINDOWS.firewall}, ${WINDOWS.networks[profile.network].toLowerCase()}`,
    facts: [
      { k: 'Kind of network', v: WINDOWS.networks[profile.network] },
      { k: WINDOWS.firewall, v: firewallWords(profile.on) },
    ],
  }
}

function shareSubject(s: SharedFolder): PanelSubject {
  return {
    kind: 'row',
    id: s.id,
    art: ART.folder,
    title: `${s.name}, a shared folder`,
    facts: [
      { k: 'Folder', v: s.name },
      { k: 'Where it is', v: s.path, mono: true },
      { k: 'Who can open the share', v: s.share_access ?? COULD_NOT_CHECK },
      { k: 'Who can open the files', v: s.file_access ?? COULD_NOT_CHECK },
    ],
  }
}

/* ---------------- The three lists ---------------- */

/**
 * Everything the last check read, whether or not it led to a finding, as three lists.
 * The tables are built like "Connections AIOS can make" in Settings. A line that led to a finding
 * wears that finding's label. A value that could not be read says "Could not check", never a blank.
 * Pressing a line opens the same panel a finding opens, with the facts.
 */
export function WhatAiosSaw({ snapshot, tab, onTab, flagged, onOpen }: { snapshot: NetworkSnapshot; tab: SawTab; onTab: (tab: SawTab) => void; /** The label of the finding each line led to, by line id. */ flagged: ReadonlyMap<string, FindingLabel>; onOpen: (rowId: string, subject: PanelSubject) => void }) {
  return (
    <div>
      <div className="max-w-full overflow-x-auto pb-px">
        <Segmented<SawTab>
          value={tab}
          onValueChange={onTab}
          label="Which list to show"
          options={[
            { value: 'connected', label: <Counted count={snapshot.connected.length}>Connected programs</Counted> },
            { value: 'listening', label: <Counted count={snapshot.listening.length}>Programs that listen</Counted> },
            { value: 'firewall', label: 'Firewall and sharing' },
          ]}
        />
      </div>

      {tab === 'connected' && (
        <>
          <Caption>One line for each program, not for each connection. An address is the computer a program is talking to, shown as numbers. {PORT_MEANS} Connections that stay inside this computer are left out.</Caption>
          <Panel>
            {snapshot.connected.length === 0 ? (
              <Empty>{snapshot.programs_unread ? `${COULD_NOT_CHECK}: which programs were connected. See Could not check below.` : 'No program was connected to the internet or your network at the last check.'}</Empty>
            ) : (
              <Table label="Connected programs" head={['Program', 'Folder', 'Talks to', 'First seen']}>
                {snapshot.connected.map((p) => (
                  <Row key={p.id} name={p.name} detail={programDetail(p)} label={flagged.get(p.id)} onOpen={() => onOpen(p.id, connectedSubject(p))}>
                    <td className="min-w-52 max-w-[17rem] py-3.5 pr-4">
                      <span className="break-all font-mono text-xs leading-5 tracking-[0.02em] text-ink-soft">{p.folder}</span>
                    </td>
                    <td className="py-3.5 pr-4">
                      {p.addresses.length === 1 && p.more === 0 ? <span className="whitespace-nowrap font-mono text-xs leading-5 tracking-[0.02em] text-ink-soft">{addressWords(p.addresses[0])}</span> : <span className="whitespace-nowrap leading-5 text-ink-soft">{p.addresses.length + p.more} addresses</span>}
                      <span className="mt-0.5 block whitespace-nowrap text-xs leading-4.5 text-ink-50">{placesWords(p.addresses)}</span>
                    </td>
                    <td className="whitespace-nowrap py-3.5 pr-5 leading-5 text-ink-soft">{firstSeenWords(p.first_seen)}</td>
                  </Row>
                ))}
              </Table>
            )}
          </Panel>
        </>
      )}

      {tab === 'listening' && (
        <>
          <Caption>
            {LISTENING_MEANS} The port is the numbered door it waits at. “{SCOPE.this_computer}” means it waits only for other programs on this computer. “{SCOPE.network}” means it also waits for connections from the network; whether other devices can reach it is not verified.
          </Caption>
          <Panel>
            {snapshot.listening.length === 0 ? (
              <Empty>{snapshot.programs_unread ? `${COULD_NOT_CHECK}: which programs were waiting for connections. See Could not check below.` : 'No program was waiting for connections at the last check.'}</Empty>
            ) : (
              <Table label="Programs that listen" head={['Program', 'Port', 'Listening']}>
                {snapshot.listening.map((p) => (
                  <Row key={p.id} name={p.name} detail={programDetail(p)} label={flagged.get(p.id)} onOpen={() => onOpen(p.id, listeningSubject(p))}>
                    <td className="py-3.5 pr-4">
                      <span className="whitespace-nowrap font-mono text-xs leading-5 tracking-[0.02em] tabular text-ink-soft">{p.port}</span>
                    </td>
                    <td className="py-3.5 pr-5">
                      <Stated tone={p.scope === 'network' ? 'brass' : 'neutral'}>{SCOPE[p.scope]}</Stated>
                    </td>
                  </Row>
                ))}
              </Table>
            )}
          </Panel>
        </>
      )}

      {tab === 'firewall' && (
        <>
          <Caption>
            {WINDOWS.firewall} has a setting for each kind of network. Under it are the folders shared from this computer, with who can open each share and who can open the files inside.
            {snapshot.other_firewalls && snapshot.other_firewalls.length > 0 && ` Another firewall is on: ${snapshot.other_firewalls.join(', ')}. While it is, ${WINDOWS.firewall} is usually off on purpose.`}
          </Caption>
          <div className="flex flex-col gap-4">
            <Panel>
              <Table label={WINDOWS.firewall} head={['Kind of network', WINDOWS.firewall]}>
                {snapshot.firewall.map((profile) => (
                  <Row key={profile.network} name={WINDOWS.networks[profile.network]} label={flagged.get(firewallRowId(profile.network))} onOpen={() => onOpen(firewallRowId(profile.network), firewallSubject(profile))}>
                    <td className="py-3.5 pr-5">
                      <Stated tone={firewallTone(profile.on)}>{firewallWords(profile.on)}</Stated>
                    </td>
                  </Row>
                ))}
              </Table>
            </Panel>
            <Panel>
              {snapshot.shares === null ? (
                <Empty>{COULD_NOT_CHECK}: which folders are shared from this computer. See Could not check below.</Empty>
              ) : snapshot.shares.length === 0 ? (
                <Empty>No folder is shared from this computer.</Empty>
              ) : (
                <Table label="Shared folders" head={['Shared folder', 'Who can open the share', 'Who can open the files']}>
                  {snapshot.shares.map((s) => (
                    <Row key={s.id} name={s.name} detail={<span className="break-all font-mono tracking-[0.02em]">{s.path}</span>} label={flagged.get(s.id)} onOpen={() => onOpen(s.id, shareSubject(s))}>
                      <td className="min-w-40 py-3.5 pr-4 leading-5 text-ink-soft">{s.share_access ?? <Unread />}</td>
                      <td className="min-w-40 py-3.5 pr-5 leading-5 text-ink-soft">{s.file_access ?? <Unread />}</td>
                    </Row>
                  ))}
                </Table>
              )}
            </Panel>
          </div>
        </>
      )}
    </div>
  )
}

const programDetail = (p: { name: string; file: string; publisher: string }) => `${p.file !== p.name ? `${p.file} · ` : ''}${p.publisher}`

/* ---------------- Pieces ---------------- */

function Counted({ count, children }: { count: number; children: ReactNode }) {
  return (
    <>
      {children}
      <span className="ml-1.5 text-xs font-normal tabular text-ink-50">{count}</span>
    </>
  )
}

function Caption({ children }: { children: ReactNode }) {
  return <p className="mt-3 mb-3 max-w-3xl text-sm leading-5 text-ink-soft">{children}</p>
}

function Panel({ children }: { children: ReactNode }) {
  return <div className="overflow-hidden rounded-xl border border-line bg-white shadow-card">{children}</div>
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="px-5 py-4 text-sm leading-5 text-ink-soft">{children}</p>
}

function Table({ label, head, children }: { label: string; head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label={label}>
        <thead>
          <tr className="border-b border-line-soft bg-paper-raised">
            {head.map((h, i) => (
              <th key={h} scope="col" className={cn('label-mono h-9 pr-4 text-left font-normal', i === 0 && 'pl-5', i === head.length - 1 && 'pr-5')}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line-soft">{children}</tbody>
      </table>
    </div>
  )
}

/** One line of a table. The whole line opens the panel; the name is the button a keyboard reaches. */
function Row({ name, detail, label, onOpen, children }: { name: string; detail?: ReactNode; label?: FindingLabel; onOpen: () => void; children: ReactNode }) {
  return (
    <tr onClick={onOpen} className="cursor-pointer align-top transition-colors duration-(--duration-micro) ease-(--ease-out) hover:bg-paper-raised">
      <th scope="row" className="min-w-44 py-3.5 pl-5 pr-4 text-left font-normal">
        <button type="button" className="rounded-xs text-left font-medium leading-5 text-ink" aria-label={`${name}. See what the last check read`}>
          {name}
        </button>
        {detail && <span className="mt-0.5 block text-xs leading-4.5 text-ink-50">{detail}</span>}
        {label && <FindingLabelBadge label={label} className="mt-1.5" />}
      </th>
      {children}
    </tr>
  )
}

/** A state, with a dot and always in words. */
function Stated({ tone, children }: { tone: DotTone; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap leading-5 text-ink-soft">
      <StatusDot tone={tone} />
      {children}
    </span>
  )
}

function Unread() {
  return <Stated tone="neutral">{COULD_NOT_CHECK}</Stated>
}
