import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Pairing, Phones } from '@aios/bridge-contract'
import { simBridge } from '@/bridge/sim'
import { useStore } from '@/lib/store'
import { linkStarting, PhonesSection } from './PhonesSection'

const SECRET = 'c2VjcmV0LXRoYXQtbXVzdC1uZXZlci1zaG93'
const QR = 'data:image/png;base64,iVBORw0KGgo='
const PHONE = '5d'.repeat(32)

const phones = (over: Partial<Phones> = {}): Phones => ({
  enabled: true,
  locked: false,
  running: true,
  addresses: 1,
  addresses_known: true,
  firewall: 'added',
  remote_available: false,
  remote: false,
  relay_hosts: [],
  devices: [],
  ...over,
})
const device = {
  id: PHONE,
  name: 'Office phone',
  platform: 'android',
  paired_at: '2026-12-20T10:00:00Z',
  last_seen: '2026-12-28T09:00:00Z',
  connected: true,
  path: 'local' as const,
  projects: [],
  collections: [],
}
const open: Pairing = { state: 'open', qr: QR, expires_at: Math.floor(Date.now() / 1000) + 120, request: null }
const waiting: Pairing = { ...open, state: 'waiting', request: { request_id: 'req-1', name: 'New phone', platform: 'android', code: '482913' } }

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PhonesSection />
    </QueryClientProvider>,
  )

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.useRealTimers()
  useStore.setState({ projects: [] })
})

describe('Settings > Phones and tablets (ADR 0023)', () => {
  it('MOB-PAIR-01 says the phone link did not start, not that the network is missing', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ running: false, addresses: 0 }))
    show()
    expect(await screen.findByText(/The phone link did not start/)).toBeTruthy()
    expect(screen.queryByText(/not on a network/)).toBeNull()
  })

  it('MOB-PAIR-01 while the link starts, Pair is ready at once and waits for the link when pressed', async () => {
    const status = vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ running: true, addresses: 0, addresses_known: false }))
    const opening = vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue(open)
    show()
    const pair = await screen.findByRole('button', { name: /Pair a phone/ })
    expect((pair as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByText(/not on a network/)).toBeNull()
    fireEvent.click(pair)
    expect(await screen.findByText(/Starting the phone link/)).toBeTruthy()
    expect(opening).not.toHaveBeenCalled()
    status.mockResolvedValue(phones())
    await waitFor(() => expect(opening).toHaveBeenCalledTimes(1))
  })

  it('MOB-PAIR-01 switching on shows Pair ready at once, with no warning, while the link starts', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ enabled: false, running: false, addresses: 0 }))
    vi.spyOn(simBridge.devices, 'setAccess').mockReturnValue(new Promise<Phones>(() => undefined))
    show()
    fireEvent.click(await screen.findByRole('switch', { name: 'Phone access' }))
    const pair = await screen.findByRole('button', { name: /Pair a phone/ })
    expect((pair as HTMLButtonElement).disabled).toBe(false)
    expect(screen.getByRole('switch', { name: 'Phone access' }).getAttribute('aria-checked')).toBe('true')
    expect(screen.queryByText(/did not start/)).toBeNull()
    expect(screen.queryByText(/not on a network/)).toBeNull()
  })

  it('MOB-PAIR-01 says the computer is off the network only once the addresses are known', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ running: true, addresses: 0, addresses_known: true }))
    show()
    expect(await screen.findByText(/not on a network/)).toBeTruthy()
  })

  it('MOB-PAIR-01 phone access is off until switched on', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ enabled: false, firewall: 'needed' }))
    const setAccess = vi.spyOn(simBridge.devices, 'setAccess').mockResolvedValue(phones({ firewall: 'needed' }))
    const addFirewall = vi.spyOn(simBridge.devices, 'addFirewall').mockResolvedValue(phones())
    show()
    const access = await screen.findByRole('switch', { name: 'Phone access' })
    expect(access.getAttribute('aria-checked')).toBe('false')
    expect(screen.queryByRole('button', { name: /Pair a phone/ })).toBeNull()
    fireEvent.click(access)
    await waitFor(() => expect(setAccess).toHaveBeenCalledWith(true))
    // Switching on asks for the one network permission it still needs.
    await waitFor(() => expect(addFirewall).toHaveBeenCalled())
  })

  it('MOB-PAIR-02 shows the QR as a picture and never the secret', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue(open)
    vi.spyOn(simBridge.devices, 'pairing').mockResolvedValue(open)
    const { container } = show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    const qr = await screen.findByRole('img', { name: /Pairing code to scan/ })
    expect(qr.getAttribute('src')).toBe(QR)
    expect(screen.getByText(/Expires in [12]:\d\d/)).toBeTruthy()
    expect(container.innerHTML).not.toContain(SECRET)
    expect(container.textContent).not.toMatch(/aios-pair:/)
  })

  it('MOB-PAIR-02 an expired code says so and pairs nothing', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue({ ...open, expires_at: Math.floor(Date.now() / 1000) - 1 })
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    expect(await screen.findByText('The code has expired')).toBeTruthy()
  })

  it('MOB-PAIR-04 shows the matching code; MOB-PAIR-05 nothing ticked by default', async () => {
    useStore.setState({ projects: [{ id: 'p1', name: 'Clients', archived: false } as never, { id: 'p2', name: 'Old', archived: true } as never] })
    vi.spyOn(simBridge.knowledge, 'collections').mockResolvedValue([{ name: 'Policies' } as never])
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue(waiting)
    vi.spyOn(simBridge.devices, 'pairing').mockResolvedValue(waiting)
    const approve = vi.spyOn(simBridge.devices, 'approve').mockResolvedValue(device)
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    expect(await screen.findByText('482913')).toBeTruthy()
    const clients = await screen.findByRole('checkbox', { name: 'Clients' })
    const policies = await screen.findByRole('checkbox', { name: 'Policies' })
    expect(clients.getAttribute('aria-checked')).toBe('false')
    expect(policies.getAttribute('aria-checked')).toBe('false')
    expect(screen.queryByRole('checkbox', { name: 'Old' })).toBeNull() // archived projects are not offered
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(approve).toHaveBeenCalledWith('req-1', { projects: [], collections: [] }))
  })

  it('MOB-PAIR-05 approves with only what was ticked', async () => {
    useStore.setState({ projects: [{ id: 'p1', name: 'Clients', archived: false } as never] })
    vi.spyOn(simBridge.knowledge, 'collections').mockResolvedValue([])
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue(waiting)
    vi.spyOn(simBridge.devices, 'pairing').mockResolvedValue(waiting)
    const approve = vi.spyOn(simBridge.devices, 'approve').mockResolvedValue(device)
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Clients' }))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(approve).toHaveBeenCalledWith('req-1', { projects: ['p1'], collections: [] }))
  })

  it('MOB-PAIR-04 reject leaves nothing paired', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockResolvedValue(waiting)
    vi.spyOn(simBridge.devices, 'pairing').mockResolvedValue(waiting)
    const reject = vi.spyOn(simBridge.devices, 'reject').mockResolvedValue()
    const approve = vi.spyOn(simBridge.devices, 'approve')
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(reject).toHaveBeenCalledWith('req-1'))
    expect(approve).not.toHaveBeenCalled()
  })

  it('MOB-AVL-02 lock cuts off every phone and hides pairing', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ devices: [device] }))
    const setLock = vi.spyOn(simBridge.devices, 'setLock').mockResolvedValue(phones({ locked: true, devices: [{ ...device, connected: false }] }))
    show()
    fireEvent.click(await screen.findByRole('switch', { name: 'Lock all phones' }))
    await waitFor(() => expect(setLock).toHaveBeenCalledWith(true))
    await waitFor(() => expect(screen.queryByRole('button', { name: /Pair a phone/ })).toBeNull())
    expect(screen.getByText(/Every phone is cut off/)).toBeTruthy()
  })

  it('MOB-DEV-01 shows connected now or last seen', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ devices: [device, { ...device, id: 'ab'.repeat(32), name: 'Tablet', connected: false, path: null }] }))
    show()
    expect(await screen.findByText(/Connected now on this network/)).toBeTruthy()
    expect(screen.getByText(/Last seen/)).toBeTruthy()
  })

  it('MOB-DEV-02 remove and disconnect', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ devices: [device] }))
    const disconnect = vi.spyOn(simBridge.devices, 'disconnect').mockResolvedValue()
    const remove = vi.spyOn(simBridge.devices, 'remove').mockResolvedValue()
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Disconnect now/ }))
    await waitFor(() => expect(disconnect).toHaveBeenCalledWith(PHONE))
    fireEvent.click(screen.getByRole('button', { name: /^Remove$/ }))
    const dialog = await screen.findByRole('alertdialog')
    expect(remove).not.toHaveBeenCalled() // asks first
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(remove).toHaveBeenCalledWith(PHONE))
  })

  it('MOB-TPD-02 edits what a paired phone may use', async () => {
    useStore.setState({ projects: [{ id: 'p1', name: 'Clients', archived: false } as never] })
    vi.spyOn(simBridge.knowledge, 'collections').mockResolvedValue([])
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ devices: [{ ...device, projects: ['p1'] }] }))
    const setPermissions = vi.spyOn(simBridge.devices, 'setPermissions').mockResolvedValue()
    show()
    expect(await screen.findByText(/Can use 1 project/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Edit what it may use/ }))
    const dialog = await screen.findByRole('dialog')
    const clients = within(dialog).getByRole('checkbox', { name: 'Clients' })
    expect(clients.getAttribute('aria-checked')).toBe('true')
    fireEvent.click(clients)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(setPermissions).toHaveBeenCalledWith(PHONE, { projects: [], collections: [] }))
  })

  it('says when a pairing could not open', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    vi.spyOn(simBridge.devices, 'openPairing').mockRejectedValue(new Error('no_local_network'))
    const toast = vi.spyOn(useStore.getState(), 'toast').mockImplementation(() => undefined)
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone/ }))
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: expect.stringMatching(/not on a network/) })))
  })
  it('MOB-CONN-01 without a relay, remote access is unavailable and says why', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones())
    const setRemote = vi.spyOn(simBridge.devices, 'setRemote')
    show()
    const remote = await screen.findByRole('switch', { name: 'Remote access' })
    expect(remote.getAttribute('aria-checked')).toBe('false')
    expect(remote.hasAttribute('disabled')).toBe(true)
    expect(screen.getByText(/has not set up an AIOS relay/)).toBeTruthy()
    fireEvent.click(remote)
    expect(setRemote).not.toHaveBeenCalled()
  })

  it('MOB-CONN-01 turning remote access on explains the relay first and asks to confirm', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ remote_available: true, relay_hosts: ['relay-1.test'] }))
    const setRemote = vi.spyOn(simBridge.devices, 'setRemote').mockResolvedValue(phones({ remote_available: true, remote: true }))
    show()
    const remote = await screen.findByRole('switch', { name: 'Remote access' })
    expect(remote.getAttribute('aria-checked')).toBe('false') // off by default
    fireEvent.click(remote)
    const dialog = await screen.findByRole('alertdialog')
    expect(within(dialog).getByText(/cannot read questions, answers, documents/)).toBeTruthy()
    expect(within(dialog).getByText(/relay-1\.test/)).toBeTruthy()
    expect(setRemote).not.toHaveBeenCalled() // nothing changes before the person agrees
    fireEvent.click(within(dialog).getByRole('button', { name: 'Turn on remote access' }))
    await waitFor(() => expect(setRemote).toHaveBeenCalledWith(true, true))
  })

  it('MOB-CONN-01 cancelling the explanation leaves remote access off', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ remote_available: true }))
    const setRemote = vi.spyOn(simBridge.devices, 'setRemote')
    show()
    fireEvent.click(await screen.findByRole('switch', { name: 'Remote access' }))
    const dialog = await screen.findByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(setRemote).not.toHaveBeenCalled()
  })

  it('MOB-CONN-01 turning remote access off never asks', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(phones({ remote_available: true, remote: true }))
    const setRemote = vi.spyOn(simBridge.devices, 'setRemote').mockResolvedValue(phones({ remote_available: true }))
    show()
    const remote = await screen.findByRole('switch', { name: 'Remote access' })
    expect(remote.getAttribute('aria-checked')).toBe('true')
    fireEvent.click(remote)
    await waitFor(() => expect(setRemote).toHaveBeenCalledWith(false))
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('MOB-CONN-04 shows how each phone is connected', async () => {
    vi.spyOn(simBridge.devices, 'status').mockResolvedValue(
      phones({
        remote_available: true,
        remote: true,
        devices: [
          { ...device, id: 'a1'.repeat(32), name: 'Phone A', path: 'local' },
          { ...device, id: 'b2'.repeat(32), name: 'Phone B', path: 'direct' },
          { ...device, id: 'c3'.repeat(32), name: 'Phone C', path: 'relay' },
        ],
      }),
    )
    show()
    expect(await screen.findByText(/Connected now on this network/)).toBeTruthy()
    expect(screen.getByText(/Connected now, directly over the internet/)).toBeTruthy()
    expect(screen.getByText(/Connected now through the AIOS relay/)).toBeTruthy()
  })
})

describe('linkStarting: how often the Phones page asks (MOB-PAIR-01)', () => {
  it('asks often only while the link is up and its addresses are not known yet', () => {
    expect(linkStarting(phones({ addresses_known: false }))).toBe(true)
    expect(linkStarting(phones())).toBe(false)
    expect(linkStarting(phones({ addresses_known: false, enabled: false }))).toBe(false)
    expect(linkStarting(phones({ addresses_known: false, locked: true }))).toBe(false)
    expect(linkStarting(phones({ addresses_known: false, running: false }))).toBe(false)
    expect(linkStarting(undefined)).toBe(false)
  })
})
