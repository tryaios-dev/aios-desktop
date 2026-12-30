import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link2Off, QrCode, ShieldCheck, Trash2, X } from 'lucide-react'
import { errorCode, type DeviceGrants, type PairedDevice, type Pairing, type PhonePath, type Phones } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { useStore } from '@/lib/store'
import { platform } from '@/lib/platform'
import { relativeTime } from '@/lib/format'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/fields'
import { ConfirmDialog, Dialog } from '@/components/ui/overlays'
import { PanelNote, SettingGroup, SettingPanel, SettingRow } from '@/features/settings/SettingRow'
import { Grants } from './Grants'

const NONE: DeviceGrants = { projects: [], collections: [] }

/** Why a call failed, in words a person can act on. */
const PROBLEMS: Record<string, string> = {
  phone_access_off: 'Turn on Phone access first.',
  phone_access_locked: 'Phones are locked. Unlock them first.',
  no_local_network: 'This computer is not on a network. Connect it to the same Wi-Fi as the phone.',
  connector_unavailable: 'The phone link is not running yet. Wait a moment and try again.',
  project_not_found: 'One of the ticked projects is gone. Tick again and try once more.',
  collection_not_found: 'One of the ticked collections is gone. Tick again and try once more.',
  no_request: 'That phone stopped asking. Pair it again.',
  remote_unavailable: 'Your organisation has not set up an AIOS relay, so remote access cannot be turned on.',
  confirm_needed: 'Remote access was not turned on. Read the explanation and confirm.',
}

/** How a phone is connected now (MOB-CONN-04), in the words the phone uses too. */
const PATH_STATUS: Record<PhonePath, string> = {
  local: 'Connected now on this network',
  direct: 'Connected now, directly over the internet',
  relay: 'Connected now through the AIOS relay',
}

function useAct() {
  const toast = useStore((s) => s.toast)
  return async <T,>(run: () => Promise<T>): Promise<T | undefined> => {
    try {
      return await run()
    } catch (err) {
      toast({ kind: 'deny', title: 'That did not work', description: PROBLEMS[errorCode(err)] ?? 'Try again in a moment.' })
      return undefined
    }
  }
}

/** The link is up but has not reported its addresses yet: they follow within a second or so. */
export function linkStarting(phones: Phones | undefined): boolean {
  return !!phones && phones.enabled && !phones.locked && phones.running && !phones.addresses_known
}

/**
 * Phones and tablets (ADR 0023): phone access, remote access, the lock, pairing with a QR
 * picture, and the paired phones. Phones reach this computer over the local network only, unless
 * the person turns on remote access (MOB-CONN-01), which the organisation must offer by naming a
 * relay. The pairing secret never reaches this window; the QR comes as a picture.
 */
export function PhonesSection() {
  const queryClient = useQueryClient()
  const act = useAct()
  const [busy, setBusy] = React.useState(false)
  // While the phone link is starting, ask often, so Pair is ready the moment the link is. Not
  // while the switch is still being applied: the answer would be half-way and make Pair flicker.
  const phones = useQuery({
    queryKey: ['phones'],
    queryFn: () => bridge().devices.status(),
    refetchInterval: (query) => (busy ? false : linkStarting(query.state.data) ? 500 : 5_000),
  }).data
  const put = (next: Phones | undefined) => next && queryClient.setQueryData(['phones'], next)
  const [pairing, setPairing] = React.useState(false)
  const [explaining, setExplaining] = React.useState(false)

  if (!phones) return <p className="text-sm text-ink-50">Checking…</p>

  const setAccess = async (on: boolean) => {
    if (busy) return
    setBusy(true)
    // Shown at once: the switch flips and Pair appears ready while the link starts behind it.
    // A status check already on its way would bring back the old state, so it is dropped.
    await queryClient.cancelQueries({ queryKey: ['phones'] })
    put(on ? { ...phones, enabled: true, running: true, addresses_known: false } : { ...phones, enabled: false, running: false })
    let next = await act(() => bridge().devices.setAccess(on))
    // Switching on asks for the one approval the network needs, if it is not given yet.
    if (on && next && (next.firewall === 'needed' || next.firewall === 'declined')) next = (await act(() => bridge().devices.addFirewall())) ?? next
    if (next) put(next)
    else refresh()
    if (!on) setPairing(false)
    setBusy(false)
  }
  const askFirewall = async () => {
    setBusy(true)
    put(await act(() => bridge().devices.addFirewall()))
    setBusy(false)
  }
  const setLock = async (locked: boolean) => {
    put(await act(() => bridge().devices.setLock(locked)))
    if (locked) setPairing(false)
  }
  // Remote access: on only after the relay is explained and confirmed; off never asks.
  const setRemote = async (on: boolean) => {
    if (on) {
      setExplaining(true)
      return
    }
    setBusy(true)
    put(await act(() => bridge().devices.setRemote(false)))
    setBusy(false)
  }
  const confirmRemote = async () => {
    setBusy(true)
    put(await act(() => bridge().devices.setRemote(true, true)))
    setExplaining(false)
    setBusy(false)
  }
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['phones'] })
  const relays = phones.relay_hosts.join(' and ')

  const blocked = phones.firewall === 'needed' || phones.firewall === 'declined'
  return (
    <>
      <SettingGroup
        title="Phone access"
        description={
          phones.remote
            ? 'Use AIOS from your phone, on the same network as this computer or, with remote access, from anywhere.'
            : 'Use AIOS from your phone while it is on the same network as this computer. Nothing goes through the internet.'
        }
      >
        <SettingPanel>
          <SettingRow
            htmlFor="phones-access"
            label="Phone access"
            hint={phones.enabled ? 'On. Paired phones on this network can reach AIOS.' : 'Off. No phone can reach AIOS.'}
            control={<Switch id="phones-access" checked={phones.enabled} onCheckedChange={(on) => void setAccess(on)} />}
          />
          {phones.enabled && blocked && (
            <SettingRow
              label="Permission for the network"
              hint={phones.firewall === 'declined' ? platform.phones.firewallDeclined : platform.phones.firewallPrompt}
              control={
                <Button size="sm" variant="primary" leading={<ShieldCheck className="size-3.5" />} loading={busy} onClick={() => void askFirewall()}>
                  {phones.firewall === 'declined' ? 'Ask again' : 'Allow'}
                </Button>
              }
            />
          )}
          {!phones.enabled && <PanelNote>{platform.phones.firewallPrompt}</PanelNote>}
          <SettingRow
            htmlFor="phones-lock"
            label="Lock all phones"
            hint={phones.locked ? 'Locked. Every phone is cut off until you unlock.' : 'Cuts off every phone at once, for example if one is lost.'}
            control={<Switch id="phones-lock" checked={phones.locked} disabled={!phones.enabled} onCheckedChange={(on) => void setLock(on)} />}
          />
          {phones.enabled && !phones.locked && !phones.running && !busy && <PanelNote tone="caution">The phone link did not start. Switch Phone access off and on again; if it still does not start, see Troubleshooting.</PanelNote>}
          {phones.enabled && !phones.locked && phones.running && phones.addresses_known && phones.addresses === 0 && <PanelNote tone="caution">This computer is not on a network now. Phones can connect when it is.</PanelNote>}
          <SettingRow
            htmlFor="phones-remote"
            label="Remote access"
            hint={
              !phones.remote_available
                ? 'Not available. Your organisation has not set up an AIOS relay, so phones can connect only on the same network as this computer.'
                : phones.remote
                  ? 'On. Paired phones can also connect from anywhere, directly or through the AIOS relay.'
                  : 'Off. Phones connect only on the same network as this computer.'
            }
            control={
              <Switch
                id="phones-remote"
                checked={phones.remote_available && phones.remote}
                disabled={busy || !phones.remote_available || (!phones.enabled && !phones.remote)}
                onCheckedChange={(on) => void setRemote(on)}
              />
            }
          />
        </SettingPanel>
      </SettingGroup>
      <ConfirmDialog
        open={explaining}
        onOpenChange={setExplaining}
        title="Turn on remote access?"
        description="Paired phones can then reach this computer from anywhere, over the internet."
        confirmLabel="Turn on remote access"
        loading={busy}
        onConfirm={() => void confirmRemote()}
        width="md"
      >
        <div className="flex flex-col gap-2 text-sm leading-5 text-ink-soft">
          <p>AIOS first tries a direct connection between the phone and this computer. If none opens, the traffic goes through the AIOS relay{relays ? ` (${relays})` : ''}, set up by your organisation.</p>
          <p>Everything stays encrypted between the phone and this computer. The relay cannot read questions, answers, documents or anything else you send.</p>
          <p>The relay does see the two devices' public keys, their internet addresses and when they exchange traffic.</p>
          <p>You can turn remote access off here at any time. On the same network, phones keep working without it.</p>
        </div>
      </ConfirmDialog>

      {phones.enabled && !phones.locked && (
        <SettingGroup title="Pair a phone" description="Install the AIOS app on the phone, then scan the code with it. Pair one phone at a time.">
          <SettingPanel>
            {pairing ? (
              <PairingPanel onDone={() => { setPairing(false); refresh() }} />
            ) : (
              <SettingRow
                label="Pair a phone"
                hint="Shows a code for two minutes. You approve the phone here before it sees anything."
                control={
                  <Button size="sm" variant="primary" leading={<QrCode className="size-3.5" />} disabled={blocked || (!busy && phones.running && phones.addresses_known && phones.addresses === 0)} onClick={() => setPairing(true)}>
                    Pair a phone
                  </Button>
                }
              />
            )}
          </SettingPanel>
        </SettingGroup>
      )}

      <SettingGroup title="Paired phones" description="Each phone sees only the projects and collections you tick for it.">
        <SettingPanel>
          {phones.devices.length === 0 ? (
            <PanelNote>No phone is paired yet.</PanelNote>
          ) : (
            phones.devices.map((d) => <DeviceRow key={d.id} device={d} onChanged={refresh} />)
          )}
        </SettingPanel>
      </SettingGroup>
    </>
  )
}

/** Seconds left until `expiresAt` (Unix seconds), counting down every second. */
function useSecondsLeft(expiresAt: number | null): number {
  const [now, setNow] = React.useState(() => Date.now())
  React.useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1_000)
    return () => clearInterval(t)
  }, [])
  return expiresAt === null ? 0 : Math.max(0, Math.round(expiresAt - now / 1000))
}

/** Waits (up to 20 s) until the phone link has started and reported its addresses, so Pair can
 * be pressed the moment phone access is switched on. False if it did not get there. */
async function linkReady(live: () => boolean): Promise<boolean> {
  for (let i = 0; i < 80 && live(); i++) {
    const p = await bridge().devices.status().catch(() => null)
    if (p && p.enabled && p.running && p.addresses_known) return true
    await new Promise((r) => setTimeout(r, 250))
  }
  return false
}

/** The pairing window: the QR picture and the countdown, then the phone asking, with its
 * matching code and what it may use. Closing it ends the window. */
function PairingPanel({ onDone }: { onDone: () => void }) {
  const act = useAct()
  const [pw, setPw] = React.useState<Pairing | null>(null)
  const [grants, setGrants] = React.useState<DeviceGrants>(NONE)
  const [deciding, setDeciding] = React.useState(false)
  const done = React.useRef(onDone)
  done.current = onDone

  React.useEffect(() => {
    let live = true
    void linkReady(() => live).then((ready) => (live && ready ? act(() => bridge().devices.openPairing()) : undefined)).then((opened) => {
      if (!live) return
      if (!opened) done.current()
      else setPw(opened)
    })
    return () => {
      live = false
    }
    // Opens once per panel.
  }, [])

  const state = pw?.state
  React.useEffect(() => {
    if (state !== 'open' && state !== 'waiting') return
    const t = setInterval(() => {
      void bridge()
        .devices.pairing()
        .then((p) => setPw((was) => (p.state === 'closed' ? { ...p, qr: null } : { ...p, qr: p.qr ?? was?.qr ?? null })))
        .catch(() => undefined)
    }, 1_000)
    return () => clearInterval(t)
  }, [state])

  const left = useSecondsLeft(pw?.expires_at ?? null)
  const cancel = async () => {
    await act(() => bridge().devices.closePairing())
    onDone()
  }
  const decide = async (approve: boolean) => {
    const request = pw?.request
    if (!request) return
    setDeciding(true)
    const ok = await act(() => (approve ? bridge().devices.approve(request.request_id, grants) : bridge().devices.reject(request.request_id)).then(() => true))
    setDeciding(false)
    if (ok) onDone()
  }

  if (!pw) return <PanelNote>Starting the phone link…</PanelNote>
  if (pw.state === 'closed' || (pw.state === 'open' && left === 0)) {
    return (
      <SettingRow
        label="The code has expired"
        hint="No phone was paired. Show a new code to try again."
        control={
          <Button size="sm" variant="secondary" onClick={onDone}>
            Close
          </Button>
        }
      />
    )
  }
  if (pw.state === 'waiting' && pw.request) {
    const request = pw.request
    return (
      <div className="flex flex-col gap-5 px-5 py-4">
        <div>
          <div className="text-sm font-medium text-ink">“{request.name}” wants to pair</div>
          <p className="mt-0.5 text-xs leading-4.5 text-ink-50">Check that the phone shows the same code. If it does not, reject it.</p>
          <div className="mt-3 font-mono text-3xl font-semibold tracking-[0.3em] text-ink tabular" aria-label={`Matching code ${request.code.split('').join(' ')}`}>
            {request.code}
          </div>
        </div>
        <div>
          <div className="mb-3 text-sm font-medium text-ink">What this phone may use</div>
          <Grants value={grants} onChange={setGrants} idPrefix="pair" />
          <p className="mt-3 text-xs leading-4.5 text-ink-50">Nothing is ticked yet. Leave it that way and the phone sees nothing until you change it.</p>
        </div>
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="secondary" disabled={deciding} onClick={() => void decide(false)}>
            Reject
          </Button>
          <Button size="sm" variant="primary" loading={deciding} onClick={() => void decide(true)}>
            Approve
          </Button>
        </div>
      </div>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-6 px-5 py-4">
      {pw.qr && <img src={pw.qr} alt="Pairing code to scan with the AIOS app" className="size-44 rounded-lg border border-line bg-white p-1 [image-rendering:pixelated]" draggable={false} />}
      <div className="flex min-w-[12rem] flex-1 flex-col gap-2">
        <div className="text-sm font-medium text-ink">Scan this with the AIOS app on your phone</div>
        <p className="text-xs leading-4.5 text-ink-50">The phone must be on the same network as this computer.</p>
        <p className="font-mono text-xs text-ink-soft tabular" aria-live="polite">
          Expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}
        </p>
        <div>
          <Button size="sm" variant="ghost" leading={<X className="size-3.5" />} onClick={() => void cancel()}>
            Cancel
          </Button>
        </div>
      </div>
    </div>
  )
}

/** One paired phone: connected now or last seen, what it may use, Disconnect now and Remove. */
function DeviceRow({ device, onChanged }: { device: PairedDevice; onChanged: () => void }) {
  const act = useAct()
  const [editing, setEditing] = React.useState(false)
  const [removing, setRemoving] = React.useState(false)
  const [grants, setGrants] = React.useState<DeviceGrants>({ projects: device.projects, collections: device.collections })
  const projectNames = useStore((s) => s.projects)
  const named = device.projects.map((id) => projectNames.find((p) => p.id === id)?.name).filter(Boolean)
  const uses = [
    named.length ? `${named.length} ${named.length === 1 ? 'project' : 'projects'}` : null,
    device.collections.length ? `${device.collections.length} ${device.collections.length === 1 ? 'collection' : 'collections'}` : null,
  ].filter(Boolean)
  const status = device.connected ? PATH_STATUS[device.path ?? 'local'] : device.last_seen ? `Last seen ${relativeTime(device.last_seen)}` : 'Not connected yet'

  const save = async () => {
    const ok = await act(() => bridge().devices.setPermissions(device.id, grants).then(() => true))
    if (ok) {
      setEditing(false)
      onChanged()
    }
  }
  const disconnect = async () => {
    await act(() => bridge().devices.disconnect(device.id))
    onChanged()
  }
  const remove = async () => {
    await act(() => bridge().devices.remove(device.id))
    setRemoving(false)
    onChanged()
  }

  return (
    <SettingRow
      label={device.name}
      hint={`${status}. ${uses.length ? `Can use ${uses.join(' and ')}.` : 'Can use nothing yet.'}`}
      control={
        <>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setGrants({ projects: device.projects, collections: device.collections })
              setEditing(true)
            }}
          >
            Edit what it may use
          </Button>
          {device.connected && (
            <Button size="sm" variant="ghost" leading={<Link2Off className="size-3.5" />} onClick={() => void disconnect()}>
              Disconnect now
            </Button>
          )}
          <Button size="sm" variant="ghost" leading={<Trash2 className="size-3.5" />} onClick={() => setRemoving(true)}>
            Remove
          </Button>
        </>
      }
    >
      <Dialog
        open={editing}
        onOpenChange={setEditing}
        title={`What “${device.name}” may use`}
        description="The phone sees only what is ticked. Unticking takes effect at once."
        width="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => void save()}>
              Save
            </Button>
          </>
        }
      >
        <Grants value={grants} onChange={setGrants} idPrefix={`edit-${device.id.slice(0, 8)}`} />
      </Dialog>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Remove “${device.name}”?`}
        description="It is cut off at once and must pair again to use AIOS. Nothing on this computer is deleted."
        confirmLabel="Remove"
        confirmVariant="destructive"
        onConfirm={() => void remove()}
      />
    </SettingRow>
  )
}
