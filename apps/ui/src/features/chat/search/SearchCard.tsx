import { useNavigate } from 'react-router'
import { AlertTriangle, Check, Globe, Lock, RotateCcw, X } from 'lucide-react'
import { cn } from '@/lib/cn'
import { useStore } from '@/lib/store'
import { useExtras } from '@/lib/extras'
import { formatTime } from '@/lib/format'
import { checkedWords, chooseOnCard, editWord, removeWord, type WebSearchCard } from '@/lib/webSearch'
import { formatMoney, resourceById } from '@/data/resources'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/fields'
import { Spinner } from '@/components/ui/feedback'

/** "Staan", "Brave": the name the card says the words go to. */
function provider(service: string): string {
  return resourceById(service)?.provider ?? service
}

/** "Staan", "Brave Search": the service's full name. */
function serviceName(service: string): string {
  return resourceById(service)?.name ?? service
}

/**
 * The web search card in the conversation (F3 to F6, F10): where the answer will appear, with the
 * same "This will leave your computer" label as Allow once. A card, not a pop-up, because it can
 * come back several times for one question.
 */
export function SearchCard({ conversationId, restricted, linkedModel }: { conversationId: string; restricted: boolean; /** A linked cloud model suggests the words. */ linkedModel: string | null }) {
  const card = useStore((s) => (s.webSearch?.conversation_id === conversationId ? s.webSearch : null))
  if (!card) return null
  return (
    <div className="flex flex-col gap-3 pt-4">
      {!card.again && (
        <div className="flex justify-end">
          <div className="max-w-[min(78%,640px)] whitespace-pre-wrap rounded-xl rounded-br-sm border border-line-soft bg-paper px-4 py-2.5 text-md leading-6 text-ink">{card.question}</div>
        </div>
      )}
      <section aria-label="Web search" className="overflow-hidden rounded-xl border border-line bg-white shadow-card">
        <header className="flex items-center justify-between gap-3 border-b border-line-soft bg-paper-raised px-4 py-2">
          <span className="label-mono flex items-center gap-1.5">
            <Globe className="size-3.5" aria-hidden />
            {card.stage === 'failed' ? 'Web search stopped' : 'Web search'} · {serviceName(card.service)} · {formatTime(card.started_at)}
          </span>
          {card.stage === 'check' && <span className="label-mono text-brass-text">This will leave your computer</span>}
        </header>
        <div className="px-4 py-3.5">
          {card.stage === 'suggesting' && <Suggesting card={card} linkedModel={linkedModel} />}
          {card.stage === 'check' && <CheckWords card={card} restricted={restricted} linkedModel={linkedModel} />}
          {card.stage === 'searching' && <Searching card={card} />}
          {card.stage === 'failed' && <Failed card={card} />}
        </div>
      </section>
    </div>
  )
}

function Suggesting({ card, linkedModel }: { card: WebSearchCard; linkedModel: string | null }) {
  return (
    <div className="flex items-start gap-3">
      <Spinner className="mt-0.5 size-4" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">{card.rounds ? 'Reading what was found' : 'Working out what to search for'}</p>
        <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">
          {card.rounds
            ? `${linkedModel ?? 'The AI on this computer'} is reading the results to see if it needs another search.`
            : `${linkedModel ? `${linkedModel} is reading your question.` : 'The AI on this computer is reading your question.'} Nothing has been searched yet.`}
        </p>
      </div>
      <Button size="sm" variant="ghost" onClick={() => chooseOnCard('cancel')}>
        Stop
      </Button>
    </div>
  )
}

function CheckWords({ card, restricted, linkedModel }: { card: WebSearchCard; restricted: boolean; linkedModel: string | null }) {
  const languageName = useExtras((s) => s.linkedResources.find((r) => r.id === card.service)?.language_name)
  const words = checkedWords(card)
  const lede = card.as_typed
    ? 'The AI did not suggest any searches, so these are your own words. Shorten or change them first if you like.'
    : card.rounds
      ? 'The AI has read the results and wants to check one more thing before it answers.'
      : `${linkedModel ?? 'The AI'} suggests these searches for your question. Change or remove any of them first.`
  const so = card.searches_so_far
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (words.length) chooseOnCard('search')
      }}
    >
      {card.rounds > 0 && (
        <p className="label-mono mb-1.5">
          Round {card.rounds} · {so} {so === 1 ? 'search' : 'searches'}, {card.pages_read} results read
        </p>
      )}
      <h3 className="text-sm font-semibold text-ink">{card.rounds ? 'Search once more?' : 'Search the web for these words?'}</h3>
      <p className="mt-0.5 text-xs leading-4.5 text-ink-soft">{lede}</p>
      {restricted && (
        <p className="mt-2.5 flex items-start gap-1.5 rounded-md bg-green-wash px-2.5 py-1.5 text-xs leading-4.5 text-green-dark">
          <Lock className="mt-0.5 size-3 shrink-0" aria-hidden />
          <span>
            <span className="font-medium">Restricted.</span> Nothing from this project goes with the search: no documents, no earlier messages, not your question. Only the words below.
          </span>
        </p>
      )}
      <ul className="mt-3 flex flex-col gap-2">
        {card.words.map((w, i) => (
          <li key={i}>
            {w.removed ? (
              <div className="flex h-9 items-center justify-between gap-3 rounded-md border border-dashed border-line px-3 text-sm text-ink-50">
                <span className="truncate line-through">{w.text}</span>
                <span className="flex shrink-0 items-center gap-2 text-xs">
                  Removed
                  <button type="button" className="font-medium text-green hover:underline" onClick={() => removeWord(i, false)}>
                    Put back
                  </button>
                </span>
              </div>
            ) : (
              <div className="flex items-center gap-1.5">
                <Input aria-label={`Search ${i + 1}`} value={w.text} maxLength={300} onChange={(e) => editWord(i, e.target.value)} className={cn('h-9 flex-1', w.flagged && 'border-brass')} />
                <button type="button" aria-label={`Remove search ${i + 1}`} className="inline-flex size-8 items-center justify-center rounded-md text-ink-50 hover:bg-ink-6 hover:text-ink" onClick={() => removeWord(i, true)}>
                  <X className="size-4" />
                </button>
              </div>
            )}
            {w.flagged && !w.removed && (
              <p className="mt-1 flex items-start gap-1.5 text-xs leading-4.5 text-brass-text">
                <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
                <span>A private detail from your conversation is in this search, and it would go to {provider(card.service)} as written. Remove the search, or change the words.</span>
              </p>
            )}
          </li>
        ))}
      </ul>
      <p className="mt-2.5 text-xs leading-4.5 text-ink-soft">
        Only these words go to {provider(card.service)}
        {languageName ? `, searched in ${languageName}` : ''}. {so === 0 ? 'No searches yet for this question.' : `${so} ${so === 1 ? 'search' : 'searches'} so far for this question.`}
      </p>
      <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
        <span className="mr-auto text-2xs text-ink-50">Enter to search</span>
        <Button type="button" variant="ghost" size="sm" onClick={() => chooseOnCard('cancel')}>
          Cancel
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={() => chooseOnCard('answer')}>
          Answer now
        </Button>
        <Button type="submit" variant="primary" size="sm" disabled={!words.length}>
          Search
        </Button>
      </div>
    </form>
  )
}

function Searching({ card }: { card: WebSearchCard }) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-ink">Searching the web</h3>
      <ul className="mt-2 flex flex-col gap-1.5">
        {card.running.map((r) => (
          <li key={r.words} className="flex items-center justify-between gap-3 text-sm">
            <span className="truncate text-ink">{r.words}</span>
            <span className="flex shrink-0 items-center gap-1.5 text-xs text-ink-50">
              {r.status === 'searching' ? (
                <>
                  <Spinner className="size-3" /> searching
                </>
              ) : r.status === 'ok' ? (
                <>
                  <Check className="size-3 text-green" /> {r.pages} results
                </>
              ) : (
                'not searched'
              )}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2.5 text-xs leading-4.5 text-ink-soft">
        {card.running.length} {card.running.length === 1 ? 'search went' : 'searches went'} to {provider(card.service)}. Each brings back up to ten pages, with the passages that fit the question.
      </p>
    </div>
  )
}

/** Why the round did not run, in the words the app uses for an AI model, and what to do (F10). */
function Failed({ card }: { card: WebSearchCard }) {
  const navigate = useNavigate()
  const linked = useExtras((s) => s.linkedResources.find((r) => r.id === card.service))
  const name = provider(card.service)
  const limit = linked?.monthly_limit
  const words: Record<string, { title: string; body: string }> = {
    search_limit_reached: {
      title: limit != null ? `${name} has reached the ${formatMoney(limit, linked?.currency)} monthly limit you set` : `${name} has reached the monthly limit you set`,
      body: 'Nothing was sent. Raise the limit on Add resources to my AI, or get an answer without searching. The count starts again at the start of next month.',
    },
    search_unreachable: { title: `AIOS could not reach ${name}`, body: 'This computer looks offline, so no search was made. Check the connection and try again, or get an answer without searching.' },
    search_timeout: { title: `${name} did not answer in time`, body: 'No search result came back. Try again, or get an answer without searching.' },
    search_key_rejected: { title: `${name} refused your key`, body: `No search was made. The key may have been deleted or replaced. Link ${name} again with a current key, or get an answer without searching.` },
    search_refused: { title: `${name} did not run the search`, body: `${name} accepted your key but turned the search down. The free searches for this month may be used up with no balance left in your ${name} account. Check your account, then try again, or get an answer without searching.` },
  }
  const said = words[card.failed ?? ''] ?? words.search_unreachable
  const goToResources = () => {
    chooseOnCard('cancel')
    navigate('/resources')
  }
  return (
    <div>
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
        <AlertTriangle className="size-4 shrink-0 text-brass" aria-hidden />
        {said.title}
      </h3>
      <p className="mt-1 text-xs leading-4.5 text-ink-soft">{said.body}</p>
      <p className="label-mono mt-2.5">Not searched · {card.running.length}</p>
      <ul className="mt-1 flex flex-col gap-0.5 text-sm text-ink-soft">
        {card.running.map((r) => (
          <li key={r.words}>{r.words}</li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap justify-end gap-2">
        {card.failed === 'search_limit_reached' ? (
          <Button size="sm" variant="secondary" onClick={goToResources}>
            Change the limit
          </Button>
        ) : card.failed === 'search_key_rejected' ? (
          <Button size="sm" variant="secondary" onClick={goToResources}>
            Link {name} again
          </Button>
        ) : (
          <Button size="sm" variant="secondary" leading={<RotateCcw className="size-3.5" />} onClick={() => chooseOnCard('retry')}>
            Try again
          </Button>
        )}
        <Button size="sm" variant="primary" onClick={() => chooseOnCard('answer')}>
          Answer without searching
        </Button>
      </div>
    </div>
  )
}
