import { useId, useState } from 'react'
import { RadioGroup as RRadio } from 'radix-ui'
import { ArrowLeft, ArrowRight, ExternalLink } from 'lucide-react'
import { cn } from '@/lib/cn'
import { api, type LinkRefusal } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import type { ResourceEntry } from '@/lib/types'
import { formatUsd } from '@/data/resources'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/feedback'
import { ConfirmDialog, Dialog } from '@/components/ui/overlays'
import { Steps } from '@/features/skills/shared'
import { KindTile } from './ResourceParts'
import { DEFAULT_LIMIT, LIMIT_CHOICES, checkedOn, headlineModel, limitChoice, useProviderPrices } from './words'

/**
 * Linking an AI model with the person's own account, in two steps. First the trust step: who runs
 * it and where, the provider's own list prices (AIOS adds nothing), and exactly what happens each
 * time it is used, with a small copy of the question AIOS will ask. Then the key: where to get
 * one, copy it, press Link. Electron main reads it from the clipboard; it never shows on screen.
 * Linking itself sends nothing.
 */
export function LinkDialog({ open, onOpenChange, resource, onLink }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; /** Resolves to why it failed (shown here), or null. */ onLink: (resource: ResourceEntry, monthlyLimit: number | null) => Promise<LinkRefusal | null> }) {
  const [step, setStep] = useState<1 | 2>(1)
  const [limit, setLimit] = useState(DEFAULT_LIMIT)
  // Linking asks the provider about the key and its models: a few seconds.
  const [linking, setLinking] = useState(false)
  const [refusal, setRefusal] = useState<LinkRefusal | null>(null)
  if (!resource) return null
  const amount = LIMIT_CHOICES.find((c) => c.value === limit)?.amount ?? null

  const link = async () => {
    setLinking(true)
    setRefusal(null)
    try {
      setRefusal(await onLink(resource, amount))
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
              Next: your API key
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
        <StepMarks step={step} labels={STEP_LABELS} />
        {step === 1 ? <BeforeYouLink resource={resource} /> : <YourKey resource={resource} refusal={refusal} limit={limit} onLimit={setLimit} />}
      </div>
    </Dialog>
  )
}

const STEP_LABELS = ['Before you link', 'Your API key']

export function StepMarks({ step, labels }: { step: 1 | 2; labels: string[] }) {
  return (
    <ol className="flex items-center gap-2.5" aria-label="Steps">
      {labels.flatMap((label, i) => {
        const reached = step >= i + 1
        const mark = (
          <li key={label} className={cn('flex items-center gap-2 text-xs font-medium leading-5', reached ? 'text-ink' : 'text-ink-50')} aria-current={step === i + 1 ? 'step' : undefined}>
            <span className={cn('flex size-5 shrink-0 items-center justify-center rounded-full font-mono text-2xs font-medium tabular', reached ? 'bg-green text-white' : 'border border-line-strong bg-white text-ink-50')}>{i + 1}</span>
            <span>{label}</span>
          </li>
        )
        return i === 0 ? [mark] : [<li key={`line-${label}`} aria-hidden className="h-px w-8 shrink-0 bg-line" />, mark]
      })}
    </ol>
  )
}

/* ---------------- Step 1: before you link ---------------- */

function BeforeYouLink({ resource }: { resource: ResourceEntry }) {
  const prices = useProviderPrices(resource.id)
  const checked = useExtras((s) => s.priceList?.checked)
  return (
    <>
      {/* What it is, who runs it and where, and the provider's own list prices. */}
      <div className="rounded-lg border border-line bg-paper-raised p-4">
        <div className="flex items-center gap-3.5">
          <KindTile resource={resource} size="sm" />
          <div className="min-w-0 flex-1">
            <div className="text-sm font-semibold text-ink">{resource.kind === 'video' ? 'Video made in the cloud' : 'An AI model in the cloud'}</div>
            <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">
              Run by {resource.provider}, based in {resource.based}.
            </p>
          </div>
          <p className="max-w-[13.5rem] text-right text-xs leading-4.5 text-ink-soft">
            You pay {resource.provider} directly. <span className="font-medium text-ink">AIOS adds nothing.</span>
          </p>
        </div>
        {prices && prices.models.length > 0 && (
          <table className="mt-3.5 w-full border-collapse text-xs leading-5">
            <thead>
              <tr>
                <th className="pb-1.5 pr-3 text-left font-medium text-ink-50">
                  {resource.short}&rsquo;s list prices per million tokens{checked ? `, checked ${checkedOn(checked)}` : ''}
                </th>
                <th className="pb-1.5 pl-3 text-right font-medium text-ink-50">Read</th>
                <th className="pb-1.5 pl-3 text-right font-medium text-ink-50">Written</th>
              </tr>
            </thead>
            <tbody>
              {prices.models.map((m) => (
                <tr key={m.id} className="border-t border-line-soft">
                  <td className="py-1 pr-3 text-ink">{m.name}</td>
                  <td className="py-1 pl-3 text-right font-mono tabular text-ink">{formatUsd(m.price_in)}</td>
                  <td className="py-1 pl-3 text-right font-mono tabular text-ink">{formatUsd(m.price_out)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {!prices && resource.kind === 'video' && (
          <p className="mt-3 border-t border-line-soft pt-2.5 text-xs leading-4.5 text-ink-soft">
            {resource.provider} bills you for each video. AIOS has no list price for this one.
          </p>
        )}
        {prices && (prices.note || prices.models.length === 0) && (
          <p className="mt-3 border-t border-line-soft pt-2.5 text-xs leading-4.5 text-ink-soft">
            {prices.note}
            {prices.models.length === 0 && ' AIOS has no list price for this one.'}
          </p>
        )}
      </div>

      {/* What happens afterwards, with the question AIOS will ask. */}
      <section className="overflow-hidden rounded-xl border border-line">
        <h3 className="border-b border-line-soft bg-paper-raised px-4 py-2.5 text-sm font-semibold text-ink">What happens when you use it</h3>
        <div className="grid gap-x-5 gap-y-4 p-4 sm:grid-cols-[minmax(0,1fr)_17.5rem]">
          <Steps className="pt-0.5" items={['Linking sends nothing.', 'Each time, AIOS shows you exactly what would be sent and where, and waits for you to allow it.', 'Everything sent is listed in Activity.']} />
          <ConsentPreview resource={resource} model={headlineModel(prices)?.name ?? resource.name} />
        </div>
      </section>
    </>
  )
}

/**
 * A small, faithful copy of the question AIOS asks before anything leaves
 * this computer. It is a picture, not a control: nothing in it can be pressed.
 */
function ConsentPreview({ resource, model }: { resource: ResourceEntry; model: string }) {
  const question =
    resource.kind === 'video'
      ? `Send your description to ${resource.name}, run by ${resource.provider} (based in ${resource.based}), to make one video?`
      : `Send 3 messages from “Handbook rollout plan” to ${model}, run by ${resource.provider} (based in ${resource.based})?`
  return (
    <figure>
      <div role="img" aria-label={`The question AIOS asks each time. This will leave your computer. ${question} Estimated cost: less than $0.01. The choices are: Stay on this computer, or Allow once.`} className="rounded-lg bg-ink/[0.07] p-2.5">
        <div className="rounded-[10px] border border-line bg-white px-3.5 pb-3 pt-3 shadow-lift" aria-hidden>
          <div className="label-mono">This will leave your computer</div>
          <p className="mt-1.5 text-sm font-semibold leading-5 text-ink">{question}</p>
          <p className="mt-1 text-xs leading-4.5 text-ink-soft">
            Estimated cost: less than <span className="font-mono tabular text-ink">$0.01</span>.
          </p>
          <div className="mt-3 flex flex-wrap justify-end gap-1.5">
            <span className="inline-flex h-7 items-center rounded-sm px-2 text-xs font-medium text-ink-soft">Stay on this computer</span>
            <span className="inline-flex h-7 items-center rounded-sm bg-green px-2.5 text-xs font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_1px_2px_rgba(22,33,27,0.18)]">Allow once</span>
          </div>
        </div>
      </div>
      <figcaption className="mt-2 text-center text-xs leading-4.5 text-ink-50">What AIOS shows you each time</figcaption>
    </figure>
  )
}

/* ---------------- Step 2: your API key ---------------- */

function YourKey({ resource, refusal, limit, onLimit }: { resource: ResourceEntry; refusal: LinkRefusal | null; limit: string; onLimit: (value: string) => void }) {
  const prices = useProviderPrices(resource.id)
  const site = prices?.keys_site
  return (
    <>
      {refusal === 'resource_key_rejected' ? (
        <Callout tone="deny" title={`${resource.provider} refused this API key`}>
          Copy the current key{site ? ` from ${site}` : ''} and press Link again. Nothing was stored.
        </Callout>
      ) : refusal ? (
        <Callout tone="deny" title="That doesn’t look like an API key">
          Copy the whole key and try again.
        </Callout>
      ) : null}

      <Steps
        items={[
          <>
            <span className="block font-medium text-ink">Get an API key from {resource.provider}</span>
            <span className="mt-0.5 block text-ink-soft">
              Sign in to {resource.console}, set up billing and create a key. {resource.provider} bills you for what you use.
            </span>
            {prices && (
              <span className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <Button variant="secondary" size="sm" trailing={<ExternalLink className="size-3.5" />} onClick={() => api.resources.openPage(prices.keys_url)}>
                  Open {prices.keys_site}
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

      {resource.id === 'claude' && (
        <Callout tone="neutral" title="A Claude subscription is not an API key">
          Claude Pro and Max plans can&rsquo;t be used in other apps. The API key belongs to a separate account that is billed by use.
        </Callout>
      )}

      <LimitChoices value={limit} onChange={onLimit} hint="AIOS stops and asks when its own estimate reaches the limit. You can change it later." />
    </>
  )
}

/** An optional monthly limit, in US dollars. */
function LimitChoices({ value, onChange, hint }: { value: string; onChange: (value: string) => void; hint: string }) {
  const label = useId()
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <span id={label} className="text-sm font-medium text-ink">
          Monthly spending limit
        </span>
        <span className="text-xs leading-4.5 text-ink-50">Optional</span>
      </div>
      <p className="mt-0.5 text-xs leading-4.5 text-ink-50">{hint}</p>
      <RRadio.Root value={value} onValueChange={onChange} aria-labelledby={label} className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {LIMIT_CHOICES.map((choice) => (
          <RRadio.Item
            key={choice.value}
            value={choice.value}
            className="flex h-9 items-center justify-center rounded-md border border-line bg-white text-sm font-medium tabular text-ink-soft transition-[border-color,background-color,color,box-shadow] duration-(--duration-micro) ease-(--ease-out) hover:border-line-strong hover:text-ink data-[state=checked]:border-green data-[state=checked]:bg-green-wash data-[state=checked]:text-green-dark data-[state=checked]:shadow-[0_0_0_1px_var(--color-green)]"
          >
            {choice.label}
          </RRadio.Item>
        ))}
      </RRadio.Root>
    </div>
  )
}

/* ---------------- Change limit ---------------- */

/** The monthly limit of a linked AI model, changed after linking. Sends nothing to the provider. */
export function LimitDialog({ open, onOpenChange, resource, current, onSave }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; current: number | null; onSave: (monthlyLimit: number | null) => Promise<void> }) {
  const [value, setValue] = useState(() => limitChoice(current) ?? '')
  const [saving, setSaving] = useState(false)
  if (!resource) return null
  const choice = LIMIT_CHOICES.find((c) => c.value === value)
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
            disabled={!choice}
            onClick={async () => {
              if (!choice) return
              setSaving(true)
              try {
                await onSave(choice.amount)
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
      <div className="pt-1">
        <LimitChoices value={value} onChange={setValue} hint="AIOS stops and asks when its own estimate for this month reaches the limit." />
      </div>
    </Dialog>
  )
}

/* ---------------- Unlink ---------------- */

export function UnlinkDialog({ open, onOpenChange, resource, onConfirm }: { open: boolean; onOpenChange: (open: boolean) => void; resource: ResourceEntry | null; onConfirm: () => void }) {
  if (!resource) return null
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Unlink ${resource.name}?`}
      description={
        resource.kind === 'search'
          ? `Unlinking sends nothing. Search the web stops working until you link a search service again, and you can do that at any time. Your ${resource.provider} account is not changed.`
          : `Unlinking sends nothing. AIOS stops offering ${resource.name}, and you can link it again at any time.`
      }
      confirmLabel="Unlink"
      cancelLabel="Keep it linked"
      confirmVariant="destructive"
      onConfirm={onConfirm}
    />
  )
}
