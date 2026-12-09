import { useId, useState } from 'react'
import { RadioGroup as RRadio } from 'radix-ui'
import { ArrowLeft, ArrowRight, ExternalLink } from 'lucide-react'
import { api, type LinkRefusal } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import type { ResourceEntry, SearchService } from '@/lib/types'
import { SEARCH_KEY_PAGES, formatLimit, formatMoney } from '@/data/resources'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/feedback'
import { Select } from '@/components/ui/fields'
import { Dialog } from '@/components/ui/overlays'
import { Steps } from '@/features/skills/shared'
import { StepMarks } from './LinkDialog'
import { KindTile } from './ResourceParts'
import { checkedOn } from './words'

const STEP_LABELS = (service: string) => ['Before you link', `Your ${service} key`]

/** What each service sees, from its own privacy notice. */
const SEES: Record<string, string> = {
  staan: 'Staan sees the words, your key and your internet address. It says it does not train AI on searches. It may pass the words to a US provider it does not name.',
  brave: 'Brave sees the words, your key and your internet address. It keeps search logs for 90 days and says it cannot link a search to a person. It is a US company, outside the EU.',
}

/** How AIOS counts a service's usage, under the limit choices. */
function counting(service: SearchService): string {
  const free = formatLimit(service.free, service.currency)
  return service.id === 'staan'
    ? `At ${free} you pay nothing. AIOS counts in Staan’s credits: a search with page text is 2 credits, or ${formatLimit(service.price, service.currency)}.`
    : `At ${free} you pay nothing. AIOS counts what ${service.name} bills: ${formatLimit(service.price, service.currency)} a search.`
}

/** The free part of a limit, in words: "the 1,000 searches Staan gives free each month". */
function freeSearches(service: SearchService): string {
  const searches = Math.round(service.free / service.price).toLocaleString('en-GB')
  return service.id === 'staan' ? `the ${searches} searches Staan gives free each month` : `the credit ${service.name} gives free each month, about ${searches} searches`
}

export function useSearchService(id: string | undefined): SearchService | undefined {
  return useExtras((s) => (id ? s.searchServices.find((x) => x.id === id) : undefined))
}

/**
 * Linking a web search service (F2), on the pattern of linking an AI model: first what it is, who
 * runs it, what a search costs and exactly what happens each time; then the key, the search
 * language and a monthly spending limit. The key is never typed or shown: Electron main reads it
 * from the clipboard. One service at a time: linking the second unlinks the first once the new key
 * is checked.
 */
export function SearchLinkDialog({ open, onOpenChange, resource, linkedNow, onLink }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; /** The other search service, if one is linked now. */ linkedNow: ResourceEntry | null; onLink: (resource: ResourceEntry, monthlyLimit: number, language: string) => Promise<LinkRefusal | null> }) {
  const service = useSearchService(resource?.id)
  const [step, setStep] = useState<1 | 2>(1)
  const [limit, setLimit] = useState<number | null>(null)
  const [language, setLanguage] = useState<string | null>(null)
  const [linking, setLinking] = useState(false)
  const [refusal, setRefusal] = useState<LinkRefusal | null>(null)
  if (!resource || !service) return null
  const chosenLimit = limit ?? service.free
  const chosenLanguage = language ?? service.default_language

  const link = async () => {
    setLinking(true)
    setRefusal(null)
    try {
      setRefusal(await onLink(resource, chosenLimit, chosenLanguage))
    } finally {
      setLinking(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width="lg"
      title={`Link ${resource.name} to my AI?`}
      footer={
        step === 1 ? (
          <>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Not now
            </Button>
            <Button variant="primary" trailing={<ArrowRight className="size-4" />} onClick={() => setStep(2)}>
              Next: your {resource.provider} key
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" className="mr-auto" leading={<ArrowLeft className="size-4" />} onClick={() => setStep(1)} disabled={linking}>
              Back
            </Button>
            <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={linking}>
              Not now
            </Button>
            <Button variant="primary" loading={linking} onClick={link}>
              {linking ? 'Checking the key…' : 'Link with the key I copied'}
            </Button>
          </>
        )
      }
    >
      <div className="flex flex-col gap-5 pt-1">
        {linkedNow && (
          <Callout tone="neutral" title={`${linkedNow.name} is linked now`}>
            AIOS uses one search service at a time. When your {resource.provider} key is checked, {resource.name} takes over and {linkedNow.name} is unlinked. Until then nothing changes.
          </Callout>
        )}
        <StepMarks step={step} labels={STEP_LABELS(resource.provider)} />
        {step === 1 ? (
          <BeforeYouLink resource={resource} service={service} />
        ) : (
          <YourKey resource={resource} service={service} refusal={refusal} limit={chosenLimit} onLimit={setLimit} language={chosenLanguage} onLanguage={setLanguage} />
        )}
      </div>
    </Dialog>
  )
}

/* ---------------- Step 1: before you link ---------------- */

function BeforeYouLink({ resource, service }: { resource: ResourceEntry; service: SearchService }) {
  const searches = Math.round(service.free / service.price).toLocaleString('en-GB')
  return (
    <>
      <div className="rounded-lg border border-line bg-paper-raised p-4">
        <div className="flex items-center gap-3.5">
          <KindTile resource={resource} size="sm" />
          <div className="min-w-0 flex-1">
            <div className="text-sm font-semibold text-ink">Web search</div>
            <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">
              Run by {service.company}, based in {resource.based}.
            </p>
          </div>
          <p className="max-w-[13.5rem] text-right text-xs leading-4.5 text-ink-soft">
            You pay {resource.provider} directly. <span className="font-medium text-ink">AIOS adds nothing.</span>
          </p>
        </div>
        <table className="mt-3.5 w-full border-collapse text-xs leading-5">
          <thead>
            <tr>
              <th className="pb-1.5 pr-3 text-left font-medium text-ink-50">
                {resource.short}&rsquo;s list prices{service.id === 'staan' ? ' for searches with page text' : ''}, checked {checkedOn(service.checked)}
              </th>
              <th className="pb-1.5 pl-3 text-right font-medium text-ink-50">Price</th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-t border-line-soft">
              <td className="py-1 pr-3 text-ink">{service.id === 'staan' ? `The first ${searches} searches each month` : `${formatLimit(service.free, service.currency)} of credit each month, about ${searches} searches`}</td>
              <td className="py-1 pl-3 text-right font-mono tabular text-ink">Free</td>
            </tr>
            <tr className="border-t border-line-soft">
              <td className="py-1 pr-3 text-ink">Every 1,000 searches after that, from a {service.id === 'staan' ? 'balance you top up by card' : 'prepaid balance'}</td>
              <td className="py-1 pl-3 text-right font-mono tabular text-ink">{formatLimit(service.price * 1000, service.currency)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <section className="overflow-hidden rounded-xl border border-line">
        <h3 className="border-b border-line-soft bg-paper-raised px-4 py-2.5 text-sm font-semibold text-ink">What happens when you use it</h3>
        <div className="grid gap-x-5 gap-y-4 p-4 sm:grid-cols-[minmax(0,1fr)_17.5rem]">
          <Steps
            className="pt-0.5"
            items={[
              'Linking sends nothing.',
              `Before every search, AIOS shows you the exact words and waits for you. Only those words go to ${resource.provider}.`,
              'Every search is listed in Activity, without the words.',
              SEES[service.id] ?? '',
            ]}
          />
          <CheckPreview provider={resource.provider} />
        </div>
      </section>
    </>
  )
}

/** A small copy of the check AIOS shows before every search. A picture: nothing in it can be pressed. */
function CheckPreview({ provider }: { provider: string }) {
  const words = ['UK bank holidays 2027', 'Scotland bank holidays 2027']
  return (
    <figure>
      <div role="img" aria-label={`The check AIOS shows before every search. This will leave your computer. ${words.join(', ')}. The choices are: Cancel, or Search.`} className="rounded-lg bg-ink/[0.07] p-2.5">
        <div className="rounded-[10px] border border-line bg-white px-3.5 pb-3 pt-3 shadow-lift" aria-hidden>
          <div className="label-mono">This will leave your computer</div>
          <ul className="mt-2 flex flex-col gap-1.5">
            {words.map((w) => (
              <li key={w} className="rounded-sm border border-line bg-paper px-2 py-1 text-xs text-ink">
                {w}
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-2xs leading-4 text-ink-soft">Only these words go to {provider}.</p>
          <div className="mt-2.5 flex flex-wrap justify-end gap-1.5">
            <span className="inline-flex h-7 items-center rounded-sm px-2 text-xs font-medium text-ink-soft">Cancel</span>
            <span className="inline-flex h-7 items-center rounded-sm bg-green px-2.5 text-xs font-medium text-white">Search</span>
          </div>
        </div>
      </div>
      <figcaption className="mt-2 text-center text-xs leading-4.5 text-ink-50">What AIOS shows you before every search</figcaption>
    </figure>
  )
}

/* ---------------- Step 2: your key, language and limit ---------------- */

function YourKey({ resource, service, refusal, limit, onLimit, language, onLanguage }: { resource: ResourceEntry; service: SearchService; refusal: LinkRefusal | null; limit: number; onLimit: (value: number) => void; language: string; onLanguage: (value: string) => void }) {
  const page = SEARCH_KEY_PAGES[service.id]
  return (
    <>
      {refusal === 'resource_key_rejected' ? (
        <Callout tone="deny" title={`${resource.provider} refused this key`}>
          Copy the current key from your {resource.provider} account and press Link again. Nothing was stored.
        </Callout>
      ) : refusal ? (
        <Callout tone="deny" title="That doesn’t look like a key">
          Copy the whole key and try again.
        </Callout>
      ) : null}

      <Steps
        items={[
          <>
            <span className="block font-medium text-ink">Get a key from {resource.provider}</span>
            <span className="mt-0.5 block text-ink-soft">
              {service.id === 'staan' ? 'Open a Staan account and create a key in its console.' : 'Open a Brave Search API account, choose the Search plan and create a key.'} {page?.signUp}
            </span>
            {page && (
              <span className="mt-2 flex">
                <Button variant="secondary" size="sm" trailing={<ExternalLink className="size-3.5" />} onClick={() => api.resources.openPage(page.url)}>
                  Open {page.site}
                </Button>
              </span>
            )}
          </>,
          <>
            <span className="block font-medium text-ink">Copy the key</span>
            <span className="mt-0.5 block text-ink-soft">Copy the whole key. You don&rsquo;t paste it anywhere, because AIOS never shows a key on screen.</span>
          </>,
          <>
            <span className="block font-medium text-ink">Press Link</span>
            <span className="mt-0.5 block text-ink-soft">AIOS reads the key from the clipboard, checks it with {resource.provider}, keeps it in this computer&rsquo;s key store and clears the clipboard.</span>
          </>,
        ]}
      />

      <LanguageField service={service} value={language} onChange={onLanguage} />
      <SearchLimitChoices service={service} value={limit} onChange={onLimit} hint={`${formatLimit(service.free, service.currency)} covers ${freeSearches(service)}. AIOS stops and asks at the limit. You can change it later.`} />
      <p className="-mt-2 text-xs leading-4.5 text-ink-50">{counting(service)}</p>
    </>
  )
}

function LanguageField({ service, value, onChange }: { service: SearchService; value: string; onChange: (value: string) => void }) {
  const id = useId()
  const few = service.languages.every((l) => /^(en|fr|de)/.test(l.code))
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        Search language
      </label>
      <p className="mt-0.5 text-xs leading-4.5 text-ink-50">
        {few ? `${service.name} searches in English, French and German.` : `${service.name} searches in many languages.`} Pick the one you ask in most. You can change it later.
      </p>
      <Select id={id} className="mt-2" value={value} onValueChange={onChange} options={service.languages.map((l) => ({ value: l.code, label: l.name }))} />
    </div>
  )
}

/** The monthly limit in the service's own currency, the free part first. There is no "No limit". */
function SearchLimitChoices({ service, value, onChange, hint }: { service: SearchService; value: number; onChange: (value: number) => void; hint: string }) {
  const label = useId()
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <span id={label} className="text-sm font-medium text-ink">
          Monthly spending limit
        </span>
        <span className="text-xs leading-4.5 text-ink-50">At list price</span>
      </div>
      <p className="mt-0.5 text-xs leading-4.5 text-ink-50">{hint}</p>
      <RRadio.Root value={String(value)} onValueChange={(v) => onChange(Number(v))} aria-labelledby={label} className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {service.limits.map((amount) => (
          <RRadio.Item
            key={amount}
            value={String(amount)}
            className="flex h-9 items-center justify-center rounded-md border border-line bg-white text-sm font-medium tabular text-ink-soft transition-[border-color,background-color,color,box-shadow] duration-(--duration-micro) ease-(--ease-out) hover:border-line-strong hover:text-ink data-[state=checked]:border-green data-[state=checked]:bg-green-wash data-[state=checked]:text-green-dark data-[state=checked]:shadow-[0_0_0_1px_var(--color-green)]"
          >
            {formatLimit(amount, service.currency)}
          </RRadio.Item>
        ))}
      </RRadio.Root>
    </div>
  )
}

/* ---------------- Change limit, change language ---------------- */

/** A linked search service's monthly limit (Change limit). Saving sends nothing. */
export function SearchLimitDialog({ open, onOpenChange, resource, current, spent, searches, onSave }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; current: number | null; spent: number; searches: number; onSave: (monthlyLimit: number) => Promise<void> }) {
  const service = useSearchService(resource?.id)
  const [value, setValue] = useState<number | null>(current)
  const [saving, setSaving] = useState(false)
  if (!resource || !service) return null
  const chosen = value ?? service.free
  const most = Math.max(0, chosen - service.free)
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Change the limit for ${resource.name}`}
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={saving}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={saving}
            onClick={async () => {
              setSaving(true)
              try {
                await onSave(chosen)
              } finally {
                setSaving(false)
              }
            }}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4 pt-1">
        <SearchLimitChoices service={service} value={chosen} onChange={setValue} hint={`AIOS stops and asks when this month’s searches reach the limit. You have used ${formatMoney(spent, service.currency)} so far, ${searches.toLocaleString('en-GB')} ${searches === 1 ? 'search' : 'searches'}.`} />
        <div className="rounded-lg border border-line-soft bg-paper px-3.5 py-2.5 text-xs leading-4.5 text-ink-soft">
          <div className="flex items-baseline justify-between gap-3">
            <span className="font-medium text-ink">The most you can pay at {formatLimit(chosen, service.currency)}</span>
            <span className="font-mono text-sm tabular text-ink">{formatMoney(most, service.currency)} a month</span>
          </div>
          <p className="mt-1">
            The first {formatLimit(service.free, service.currency)} each month is free: {freeSearches(service)}. {formatLimit(chosen, service.currency)} is about {Math.round(chosen / service.price).toLocaleString('en-GB')} searches. {resource.provider} takes the rest from the balance in your {resource.provider} account.
          </p>
        </div>
      </div>
    </Dialog>
  )
}

/** A linked search service's search language (Change language), from the next search. Sends nothing. */
export function SearchLanguageDialog({ open, onOpenChange, resource, current, onSave }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; current: string | null; onSave: (language: string) => Promise<void> }) {
  const service = useSearchService(resource?.id)
  const [value, setValue] = useState<string | null>(current)
  const [saving, setSaving] = useState(false)
  if (!resource || !service) return null
  const chosen = value ?? service.default_language
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Change the search language for ${resource.name}`}
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={saving}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={saving}
            onClick={async () => {
              setSaving(true)
              try {
                await onSave(chosen)
              } finally {
                setSaving(false)
              }
            }}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-2 pt-1">
        <LanguageField service={service} value={chosen} onChange={setValue} />
        <p className="text-xs leading-4.5 text-ink-50">Used from your next search. Questions in another language are searched in this one.</p>
      </div>
    </Dialog>
  )
}
