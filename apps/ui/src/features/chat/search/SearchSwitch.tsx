import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Globe } from 'lucide-react'
import { cn } from '@/lib/cn'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { useStore } from '@/lib/store'
import { searchesItself } from '@/lib/webSearch'
import type { Conversation } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/overlays'

/**
 * Search the web, under the message box (F1, R1). Off in every new conversation; on for this
 * conversation only. Before a search service is linked, pressing it opens "Link a search service"
 * and it stays off. Turned off in Settings, or in a Perplexity conversation (Perplexity searches
 * the web itself), it cannot be pressed, and the line says why.
 */
export function SearchSwitch({ conversation, disabled }: { conversation: Conversation; disabled?: boolean }) {
  const navigate = useNavigate()
  const allowed = useStore((s) => s.settings.allow_web_search !== false)
  const linked = useExtras((s) => s.linkedResources.some((r) => r.kind === 'search'))
  const itself = useExtras((s) => searchesItself(conversation, s.linkedResources))
  const [askLink, setAskLink] = useState(false)
  const [saving, setSaving] = useState(false)
  const on = !!conversation.web_search && allowed && !itself

  const toggle = async () => {
    if (!on && !linked) {
      setAskLink(true)
      return
    }
    setSaving(true)
    try {
      await api.conversations.setWebSearch(conversation.id, !on)
    } finally {
      setSaving(false)
    }
  }

  const button = (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      disabled={disabled || !allowed || itself || saving}
      onClick={() => void toggle()}
      className={cn(
        'inline-flex h-5 shrink-0 items-center gap-1.5 rounded-full border px-2 text-2xs font-medium transition-colors duration-(--duration-micro) disabled:cursor-not-allowed disabled:opacity-60',
        on ? 'border-green bg-green-wash text-green-dark' : 'border-line bg-white text-ink-soft hover:border-line-strong hover:text-ink',
      )}
    >
      <Globe className="size-3" aria-hidden />
      Search the web
    </button>
  )

  return (
    <Popover open={askLink} onOpenChange={setAskLink}>
      {/* An anchor, not a trigger: a trigger opens the box on every press, even with a service
          linked (seen on the VM). It opens only when nothing is linked. */}
      <PopoverAnchor asChild>{button}</PopoverAnchor>
      <PopoverContent align="start" className="w-80">
        <p className="text-sm font-semibold text-ink">Link a search service first</p>
        <p className="mt-1 text-xs leading-4.5 text-ink-soft">AIOS searches with Staan or Brave Search, using your own key. Both give about 1,000 free searches each month.</p>
        <div className="mt-3 flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setAskLink(false)}>
            Not now
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              setAskLink(false)
              navigate('/resources')
            }}
          >
            Choose one
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** The line beside the switch: what it means now, or what the search card is waiting for. */
export function SearchLine({ conversation }: { conversation: Conversation }) {
  const allowed = useStore((s) => s.settings.allow_web_search !== false)
  const stage = useStore((s) => (s.webSearch?.conversation_id === conversation.id ? s.webSearch.stage : null))
  const itself = useExtras((s) => searchesItself(conversation, s.linkedResources))
  if (itself) return <span>Perplexity searches the web itself, so AIOS search is off here.</span>
  if (!allowed)
    return (
      <span>
        Web search is turned off in{' '}
        <Link to="/settings/privacy" className="font-medium text-ink-soft underline decoration-line-strong underline-offset-2 hover:text-green">
          Settings
        </Link>
        .
      </span>
    )
  if (stage === 'suggesting') return <span>Suggesting searches. Stop ends it, and nothing is sent.</span>
  if (stage === 'check') return <span>Waiting for you to check the search words.</span>
  if (stage === 'searching') return <span>Searching. Your answer follows.</span>
  if (stage === 'failed') return <span>The search did not run. Choose what to do above.</span>
  if (conversation.web_search) return <span>You check the words before each search.</span>
  return null
}
