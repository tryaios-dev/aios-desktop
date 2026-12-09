import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api } from '@/lib/api'
import { useStore, useStoreShallow } from '@/lib/store'
import { useExtras } from '@/lib/extras'
import { answerAllowOnce, maskPreview, updateAllowOnce } from '@/lib/allowOnce'
import { pluralise } from '@/lib/format'
import { isChatResource, resourceForModel, resourceModels } from '@/lib/types'
import { RESOURCES, formatCost, resourceById } from '@/data/resources'
import { modelLabel, sizeBlurb } from '@/lib/words'
import { catalogueEntry } from '@/data/catalogue'
import { ConfirmDialog, Dialog } from '@/components/ui/overlays'
import { Button } from '@/components/ui/button'
import { RadioCard, RadioGroup } from '@/components/ui/fields'
import { Callout } from '@/components/ui/feedback'
import { MaskReview } from '@/features/chat/masking/MaskReview'
import { MaskSummary } from '@/features/chat/masking/MaskSummary'
import { applyHide, applyPick } from '@/features/chat/masking/choices'

/** Dialogs the store can raise from anywhere: carrying on here when the company server drops, and choosing an AI model when one was removed. */
export function GlobalDialogs() {
  return (
    <>
      <ContinueLocallyDialog />
      <ModelChoiceDialog />
      <AllowOnceDialog />
    </>
  )
}

/** Lab only. The title is the specification sentence, word for word. */
function ContinueLocallyDialog() {
  const prompt = useStore((s) => s.continueLocally)
  const answer = useStore((s) => s.answerContinueLocally)
  const conv = useStore((s) => s.conversations.find((c) => c.id === prompt?.conversation_id))
  const defaultModel = useStore((s) => s.installedModels.find((m) => m.id === s.settings.default_model_id))
  const open = !!prompt
  const title = conv?.title ?? 'this conversation'
  const using = defaultModel ? ` using ${modelLabel(defaultModel)}` : ''
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={(o) => {
        if (!o) answer(false)
      }}
      eyebrow="Company server not reachable"
      title="Continue this conversation locally?"
      description={
        prompt?.partial_message_id
          ? `The connection to the company server dropped part-way through the answer. What arrived is saved. You can carry on with "${title}" on this computer${using}. Nothing is sent anywhere.`
          : `The company server cannot be reached right now. You can carry on with "${title}" on this computer${using}, and your message will be answered here. Nothing moves until you choose.`
      }
      confirmLabel="Continue on this computer"
      cancelLabel="Stay on the company server"
      onConfirm={() => {
        if (!prompt) return
        void api.conversations.continueLocally(
          prompt.conversation_id,
          prompt.partial_message_id ? { partialMessageId: prompt.partial_message_id } : { text: prompt.pending_text ?? '' },
        )
      }}
      disabled={!defaultModel || (!prompt?.partial_message_id && !prompt?.pending_text)}
    >
      {!defaultModel && <Callout tone="caution">No AI model is installed on this computer, so this conversation cannot continue here yet. Choose one in AI models.</Callout>}
    </ConfirmDialog>
  )
}

function ModelChoiceDialog() {
  const prompt = useStore((s) => s.modelChoice)
  const answer = useStore((s) => s.answerModelChoice)
  const installed = useStore((s) => s.installedModels)
  const defaultId = useStore((s) => s.settings.default_model_id)
  const removedId = useStore((s) => s.conversations.find((c) => c.id === s.modelChoice?.conversation_id)?.model_id)
  const [choice, setChoice] = useState<string | null>(null)
  const navigate = useNavigate()
  const valid = choice && installed.some((m) => m.id === choice) ? choice : null
  const selected = valid ?? (defaultId && installed.some((m) => m.id === defaultId) ? defaultId : null) ?? installed[0]?.id ?? null
  const open = !!prompt
  // "Standard · Qwen3 8B" when the catalogue still knows the removed model.
  const removedEntry = catalogueEntry(removedId)
  const removed = removedEntry ? modelLabel(removedEntry) : 'The AI model this conversation used'
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) answer(null)
      }}
      title="Which AI model should carry on?"
      description={`${removed} is no longer installed. Your message stays in the box; send it once you choose.`}
      width="sm"
      footer={
        <>
          <Button variant="ghost" onClick={() => answer(null)}>Cancel</Button>
          {installed.length === 0 ? (
            <Button variant="primary" onClick={() => { answer(null); navigate('/models') }}>Open AI models</Button>
          ) : (
            <Button variant="primary" onClick={() => prompt && selected && void api.conversations.chooseModel(prompt.conversation_id, selected)} disabled={!selected}>
              Use this AI model
            </Button>
          )}
        </>
      }
    >
      {installed.length === 0 ? (
        <Callout tone="caution">No AI model is installed. Choose one in AI models, then send your message again. Your message is kept in the box.</Callout>
      ) : (
        <RadioGroup key={prompt?.conversation_id} value={selected ?? undefined} onValueChange={setChoice} className="flex flex-col gap-2" aria-label="AI model">
          {installed.map((m) => (
            <RadioCard key={m.id} value={m.id} title={modelLabel(m)} description={sizeBlurb(m.tier)} />
          ))}
        </RadioGroup>
      )}
    </Dialog>
  )
}

/**
 * "Allow once" (Resources page design): before a message goes to a linked cloud AI model, the
 * person sees what would be sent and where, and allows it. Asked every time; "Stay on this
 * computer" sends nothing and keeps the message in the box.
 */
function AllowOnceDialog() {
  const prompt = useStore((s) => s.allowOnce)
  const conv = useStore((s) => s.conversations.find((c) => c.id === prompt?.conversation_id))
  // Shallow: a new array each time would render this dialog again and again.
  const history = useStoreShallow((s) => s.messages.filter((m) => m.conversation_id === prompt?.conversation_id))
  const count = history.length
  // The resource this conversation is on (its model): the one its history is sent to.
  const all = useExtras((s) => s.linkedResources)
  const priceList = useExtras((s) => s.priceList)
  const linked = resourceForModel(all, conv?.model_id) ?? all.find(isChatResource)
  const entry = RESOURCES.find((r) => r.id === linked?.id)
  // The model in use is named: each is charged at its own price.
  const models = linked ? resourceModels(linked) : []
  const model = models.find((m) => m.id === conv?.model_id) ?? (models.length === 1 ? models[0] : undefined)
  const name = model?.name ?? linked?.name ?? entry?.name ?? 'the linked AI model'
  const where = entry ? `, run by ${entry.provider} (based in ${entry.based})` : ''
  const sent = prompt?.again ? count : count + 1
  const title = conv?.title ?? 'this conversation'
  // The price the backend counts against the limit (list price, or the operator's), else the price list.
  const linkedModel = linked?.models?.find((m) => m.id === model?.id)
  const listed = priceList?.providers.find((p) => p.id === linked?.id)?.models.find((m) => m.id === model?.id)
  const priceIn = linkedModel?.price_in ?? listed?.price_in ?? null
  const priceOut = linkedModel?.price_out ?? listed?.price_out ?? null
  const cost = priceIn !== null && priceOut !== null ? estimateCost(history, priceIn, priceOut) : null
  const short = entry?.short ?? 'the provider'
  const target = linked?.name ?? entry?.name ?? 'the cloud AI model'
  const [busy, setBusy] = useState(false)
  const preview = prompt?.preview ?? null
  // Web search: the words go to the linked search service; the results then go to the model.
  const searchId = all.find((r) => r.kind === 'search')?.id
  const searchService = searchId ? (resourceById(searchId)?.provider ?? null) : null

  // A choice in Review: kept (or sent once), then the preview is asked for again.
  const refresh = async (sendOnce: string[]) => {
    if (!prompt) return
    const next = await maskPreview(prompt.conversation_id, prompt.again, prompt.text, sendOnce)
    updateAllowOnce({ sendOnce, ...(next && next !== 'failed' && next.applies ? { preview: next } : {}) })
  }

  if (prompt?.view === 'review' && preview) {
    return (
      <MaskReview
        open
        preview={preview}
        target={target}
        model={name}
        busy={busy}
        onPick={async (detail, pick) => {
          setBusy(true)
          try {
            await refresh(await applyPick(prompt.conversation_id, detail, pick, prompt.sendOnce))
          } finally {
            setBusy(false)
          }
        }}
        onHide={async (text, always) => {
          setBusy(true)
          try {
            await applyHide(prompt.conversation_id, text, always)
            await refresh(prompt.sendOnce)
          } finally {
            setBusy(false)
          }
        }}
        onBack={() => updateAllowOnce({ view: 'ask' })}
        onStay={() => answerAllowOnce(false)}
        onAllow={() => answerAllowOnce(true)}
      />
    )
  }

  return (
    <ConfirmDialog
      open={!!prompt}
      onOpenChange={(o) => {
        if (!o) answerAllowOnce(false)
      }}
      eyebrow="This will leave your computer"
      title={`Send ${pluralise(sent, 'message')} from “${title}” to ${name}${where}?`}
      description="Only this conversation goes, and only this time. Activity keeps a note of it."
      confirmLabel="Allow once"
      cancelLabel="Stay on this computer"
      onConfirm={() => answerAllowOnce(true)}
    >
      {conv?.web_search && !prompt?.again && searchService && (
        <div className="mb-3 rounded-lg border border-line bg-paper-raised px-3 py-2.5">
          <p className="text-sm font-medium text-ink">Search the web is on</p>
          <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">
            {name} suggests the searches. You check the words before each one, and they go to {searchService}. The results for this question then go to {name}, so it can answer.
          </p>
        </div>
      )}
      {preview && (
        <div className="mb-3">
          <MaskSummary preview={preview} target={target} onReview={() => updateAllowOnce({ view: 'review' })} />
        </div>
      )}
      <div className="flex items-baseline justify-between gap-4 rounded-lg border border-line bg-paper px-3 py-2.5 text-sm">
        <span className="text-ink-soft">Estimated cost</span>
        <span className="font-mono font-medium tabular text-ink">{cost === null ? 'No list price' : formatCost(cost)}</span>
      </div>
      <p className="mt-2 text-xs leading-4.5 text-ink-50">
        {cost === null ? `AIOS has no list price for this one. ${short === 'the provider' ? 'The provider' : short}’s bill is the real figure.` : `Worked out from ${short}’s list price. ${short === 'the provider' ? 'The provider' : short}’s bill is the real figure.`}
      </p>
    </ConfirmDialog>
  )
}

/** Tokens in a message, roughly: about four characters each. */
const roughTokens = (text: string) => Math.ceil(text.length / 4)
/** What an answer is assumed to write, until the provider says. */
const ANSWER_TOKENS = 500

/**
 * AIOS's estimate before anything is sent: the conversation read again, plus a typical answer, at
 * the provider's list price per million tokens. The answer's real count comes back with it.
 */
function estimateCost(history: { content: string }[], priceIn: number, priceOut: number): number {
  const read = history.reduce((n, m) => n + roughTokens(m.content), 0) + 200
  return (read * priceIn + ANSWER_TOKENS * priceOut) / 1_000_000
}
