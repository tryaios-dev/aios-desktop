import { useEffect, useState } from 'react'
import { Building2, Cake, CreditCard, Eye, FileKey, HeartPulse, IdCard, Info, KeyRound, Landmark, Lock, Mail, MapPin, MapPinHouse, Phone, Plus, ShieldCheck, ShieldPlus, UserRound, UserSearch, X, type LucideIcon } from 'lucide-react'
import type { MaskingSettings, MaskingTerm, NamesModel } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { formatBytes } from '@/lib/format'
import { useStore } from '@/lib/store'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/fields'
import { SettingGroup, SettingPanel } from './SettingRow'

/** One row: what the person reads, and the categories behind it (bank accounts and IBAN are one). */
interface Row {
  label: string
  hint?: string
  icon: LucideIcon
  ids: string[]
}

const ALWAYS: Row[] = [
  { label: 'Passwords and PINs', icon: KeyRound, ids: ['PASSWORD'] },
  { label: 'API keys, tokens and private keys', icon: FileKey, ids: ['SECRET'] },
]
const BY_DEFAULT: Row[] = [
  { label: 'Names of people', icon: UserRound, ids: ['PERSON'] },
  { label: 'Email addresses', icon: Mail, ids: ['EMAIL'] },
  { label: 'Phone numbers', icon: Phone, ids: ['PHONE'] },
  { label: 'Street addresses', icon: MapPinHouse, ids: ['ADDRESS'] },
  { label: 'Bank accounts and IBAN', icon: Landmark, ids: ['IBAN', 'BANK_ACCOUNT'] },
  { label: 'Payment cards', icon: CreditCard, ids: ['CARD'] },
  { label: 'ID numbers', hint: 'Passport, national ID, tax and social security numbers', icon: IdCard, ids: ['ID_NUMBER'] },
  { label: 'Dates of birth', icon: Cake, ids: ['DATE_OF_BIRTH'] },
]
const SWITCHED_OFF: Row[] = [
  { label: 'Company names', icon: Building2, ids: ['COMPANY'] },
  { label: 'Cities and places', icon: MapPin, ids: ['PLACE'] },
  { label: 'Health details', icon: HeartPulse, ids: ['HEALTH'] },
]

function Tile({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-paper-deep text-ink-soft">
      <Icon className="size-3.5" strokeWidth={2} aria-hidden />
    </span>
  )
}

function LockBadge({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex h-5 items-center gap-1 rounded-sm border border-transparent bg-paper-deep px-1.5 text-2xs font-medium leading-none whitespace-nowrap text-ink-soft">
      <Lock className="size-3" strokeWidth={2} aria-hidden />
      {children}
    </span>
  )
}

/**
 * Settings > Privacy and connections: what AIOS hides before a message goes to a cloud AI model.
 * Four groups in plain words: always hidden, hidden by default, off by default, and the person's
 * own two lists. A lock and "Set by your organisation" shows where the organisation fixed a choice.
 */
export function MaskingSection() {
  const workspaceId = useStore((s) => s.ui.workspaceId)
  const [settings, setSettings] = useState<MaskingSettings | null>(null)
  const [terms, setTerms] = useState<MaskingTerm[]>([])

  useEffect(() => {
    void api.masking.settings().then(setSettings)
  }, [])
  useEffect(() => {
    if (workspaceId) void api.masking.terms(workspaceId).then(setTerms)
  }, [workspaceId])

  if (!settings) return null
  const byId = new Map(settings.categories.map((c) => [c.id, c]))
  const isOn = (row: Row) => row.ids.some((id) => byId.get(id)?.on)
  const isLocked = (row: Row) => row.ids.some((id) => byId.get(id)?.locked)
  const byOrganisation = (row: Row) => row.ids.some((id) => byId.get(id)?.by_organisation)
  const off = !settings.enabled

  const change = async (rows: Row[], on: boolean) => {
    const changes: Record<string, boolean> = {}
    for (const row of rows) if (!isLocked(row)) for (const id of row.ids) changes[id] = on
    if (!Object.keys(changes).length) return
    const next = await api.masking.update(changes)
    if (next) setSettings(next)
  }

  const master = BY_DEFAULT.some(isOn)

  const switchRow = (row: Row) => (
    <div key={row.label} className="flex items-center gap-3.5 px-5 py-2.5">
      <Tile icon={row.icon} />
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium leading-5 text-ink">{row.label}</div>
        {row.hint && <p className="text-xs leading-4.5 text-ink-50">{row.hint}</p>}
      </div>
      <span className="flex items-center gap-2.5">
        {byOrganisation(row) && <LockBadge>Set by your organisation</LockBadge>}
        <Switch checked={isOn(row)} disabled={off || isLocked(row)} onCheckedChange={(on) => void change([row], on)} aria-label={row.label} />
      </span>
    </div>
  )

  return (
    <>
      <section aria-labelledby="masking-title" className="overflow-hidden rounded-xl border border-line bg-white shadow-card">
        <div className="flex items-start gap-4 p-6">
          <span aria-hidden className="flex size-[52px] shrink-0 items-center justify-center rounded-[14px] border border-green/25 bg-green-wash text-green">
            <ShieldCheck className="size-7" strokeWidth={1.75} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="label-mono">Cloud AI models</div>
            <h3 id="masking-title" className="mt-1.5 text-2xl font-semibold leading-8 tracking-[-0.01em] text-ink">
              Hide private details before they are sent
            </h3>
            <p className="mt-1.5 max-w-2xl text-sm leading-5 text-ink-soft">
              When a message goes to a cloud AI model, AIOS swaps private details for placeholders and puts them back in the answer. All of this happens on this computer. You still see what will be sent, and you can change it each time.
            </p>
          </div>
          <Switch checked={!off && master} disabled={off} onCheckedChange={(on) => void change(BY_DEFAULT, on)} aria-label="Hide private details before they are sent" />
        </div>
        <div className="flex items-start gap-3 border-t border-line-soft bg-paper-raised px-6 py-3">
          <Info className="mt-0.5 size-4 shrink-0 text-ink-50" strokeWidth={1.75} aria-hidden />
          <p className="text-sm leading-5 text-ink-soft">
            {off ? 'Switched off by your organisation, so nothing is hidden. ' : ''}AIOS hides the private details it recognises. It can miss one. Not used for the AI model on this computer or the company server.
          </p>
        </div>
      </section>

      <NamesModelRow />

      <SettingGroup title="Always hidden" description="These never leave this computer. They cannot be switched off or sent.">
        <SettingPanel>
          {ALWAYS.map((row) => (
            <div key={row.label} className="flex items-center gap-3.5 px-5 py-2.5">
              <Tile icon={row.icon} />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium leading-5 text-ink">{row.label}</div>
              </div>
              <LockBadge>Always</LockBadge>
            </div>
          ))}
        </SettingPanel>
      </SettingGroup>

      <SettingGroup title="Hidden unless you choose to send" description="You can send any one of these from the review screen, once or for the whole conversation.">
        <SettingPanel>{BY_DEFAULT.map(switchRow)}</SettingPanel>
      </SettingGroup>

      <SettingGroup title="Not hidden unless you switch it on" description="Hiding these often makes answers worse, because they are usually what the question is about.">
        <SettingPanel>{SWITCHED_OFF.map(switchRow)}</SettingPanel>
      </SettingGroup>

      <SettingGroup title="Your own lists" description="Words and names that are special to you or your work.">
        <SettingPanel>
          <TermList
            kind="hide"
            icon={ShieldPlus}
            title="Always hide"
            hint="Client names, project names, anything AIOS would not know is private."
            terms={terms.filter((t) => t.kind === 'hide')}
            fixed={settings.organisation_hide ?? []}
            workspaceId={workspaceId}
            onChange={setTerms}
          />
          <TermList kind="allow" icon={Eye} title="Never hide" hint="Public names you ask about often." terms={terms.filter((t) => t.kind === 'allow')} fixed={[]} workspaceId={workspaceId} onChange={setTerms} />
        </SettingPanel>
      </SettingGroup>
    </>
  )
}

/** The better names model (Document masking specs D7): downloaded only when the person asks. */
function NamesModelRow() {
  const [model, setModel] = useState<NamesModel | null>(null)
  const busy = model?.state === 'downloading'
  useEffect(() => {
    let live = true
    const look = () => void api.masking.namesModel().then((m) => live && m && setModel(m))
    look()
    const timer = busy ? window.setInterval(look, 3_000) : undefined
    return () => {
      live = false
      window.clearInterval(timer)
    }
  }, [busy])
  if (!model) return null
  const download = async () => {
    const next = await api.masking.downloadNamesModel()
    if (next) setModel(next)
  }
  return (
    <SettingGroup title="Finding names">
      <SettingPanel>
        <div className="flex items-center gap-3.5 px-5 py-2.5">
          <Tile icon={UserSearch} />
          <div className="min-w-0 flex-1" role="status">
            <div className="text-sm font-medium leading-5 text-ink">Better name finder</div>
            <p className="text-xs leading-4.5 text-ink-50">
              {model.state === 'installed'
                ? 'On. It runs on this computer.'
                : busy
                  ? `Downloading ${formatBytes(model.received_bytes)} of ${formatBytes(model.total_bytes)}`
                  : `${model.state === 'failed' ? 'The download did not finish. ' : ''}Misses fewer names, also in Italian and in text typed without capitals. ${formatBytes(model.total_bytes)}, runs on this computer.`}
            </p>
          </div>
          {!busy && model.state !== 'installed' && (
            <Button variant="secondary" size="sm" onClick={() => void download()}>
              {model.state === 'failed' ? 'Try again' : 'Download'}
            </Button>
          )}
        </div>
      </SettingPanel>
    </SettingGroup>
  )
}

function TermList({ kind, icon, title, hint, terms, fixed, workspaceId, onChange }: { kind: 'hide' | 'allow'; icon: LucideIcon; title: string; hint: string; terms: MaskingTerm[]; /** The organisation's own words: shown with a lock, not removable here. */ fixed: string[]; workspaceId: string | null; onChange: (update: (terms: MaskingTerm[]) => MaskingTerm[]) => void }) {
  const [adding, setAdding] = useState(false)
  const [word, setWord] = useState('')

  const add = async () => {
    const clean = word.trim()
    if (!clean || !workspaceId) return
    const made = await api.masking.addTerm(workspaceId, clean, kind)
    if (!made) return
    onChange((all) => [...all, made])
    setWord('')
    setAdding(false)
  }

  return (
    <div className="px-5 py-3">
      <div className="flex items-center gap-3.5">
        <Tile icon={icon} />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium leading-5 text-ink">{title}</div>
          <p className="text-xs leading-4.5 text-ink-50">{hint}</p>
        </div>
        <Button variant="secondary" size="sm" leading={<Plus className="size-3.5" />} onClick={() => setAdding(true)} disabled={!workspaceId}>
          Add
        </Button>
      </div>
      {adding && (
        <form
          className="mt-2.5 flex items-center gap-2 pl-[2.625rem]"
          onSubmit={(e) => {
            e.preventDefault()
            void add()
          }}
        >
          <input
            autoFocus
            value={word}
            onChange={(e) => setWord(e.target.value)}
            maxLength={200}
            aria-label={`Add to ${title}`}
            placeholder={kind === 'hide' ? 'A client or project name' : 'A public name'}
            className="h-8 min-w-0 flex-1 rounded-md border border-line-control bg-white px-2.5 text-sm text-ink placeholder:text-ink-50 focus:border-green focus:outline-none focus:ring-2 focus:ring-green/20"
          />
          <Button type="submit" variant="primary" size="sm" disabled={!word.trim()}>
            Add
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => {
              setAdding(false)
              setWord('')
            }}
          >
            Cancel
          </Button>
        </form>
      )}
      {(terms.length > 0 || fixed.length > 0) && (
        <div className="mt-2.5 flex flex-wrap gap-1.5 pl-[2.625rem]">
          {fixed.map((t) => (
            <span key={`org-${t}`} className="inline-flex h-6 items-center gap-1 rounded-sm border border-line bg-paper px-1.5 text-xs font-medium text-ink" title="Set by your organisation">
              <Lock className="size-3 text-ink-50" strokeWidth={2} aria-hidden />
              {t}
            </span>
          ))}
          {terms.map((t) => (
            <span key={t.id} className="inline-flex h-6 items-center gap-1 rounded-sm border border-line bg-paper px-1.5 text-xs font-medium text-ink">
              {t.term}
              <button
                type="button"
                aria-label={`Remove ${t.term}`}
                className="rounded-xs text-ink-50 transition-colors hover:text-ink"
                onClick={async () => {
                  if (workspaceId && (await api.masking.removeTerm(workspaceId, t.id))) onChange((all) => all.filter((x) => x.id !== t.id))
                }}
              >
                <X className="size-3" strokeWidth={2} aria-hidden />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
