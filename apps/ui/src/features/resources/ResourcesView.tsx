import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Lock, RefreshCw } from 'lucide-react'
import { notInThisBuild } from '@/bridge/live'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import { useExtras } from '@/lib/extras'
import type { ResourceEntry } from '@/lib/types'
import { RESOURCES, SEARCH_RESOURCES, VIDEO_RESOURCES, resourceById } from '@/data/resources'
import { PageBody, PageHeader } from '@/components/ui/layout'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/feedback'
import { SectionHeading } from '@/features/skills/shared'
import { useSubject } from '@/features/skills/useSubject'
import { Guide } from './Guide'
import { LimitDialog, LinkDialog, UnlinkDialog } from './LinkDialog'
import { LinkedPanel } from './LinkedPanel'
import { ResourceGroup } from './ResourceList'
import { SearchLanguageDialog, SearchLimitDialog, SearchLinkDialog } from './SearchLinkDialog'
import { checkedOn } from './words'

const EASE: [number, number, number, number] = [0.2, 0.7, 0.2, 1]


/** Resources the backend can link today (aios_backend/linked_config.py SPECS). */
export const LINKABLE: ReadonlySet<string> = new Set(['claude', 'chatgpt', 'gemini-3-pro', 'mistral', 'deepseek-v4', 'kimi-k2', 'perplexity', 'hunyuan-video', 'staan', 'brave'])

/**
 * Add resources to my AI (Option 1). The person links an AI model in the cloud with their own
 * account and pays the provider directly; AIOS adds nothing. The guide starts from the job: it
 * works out whether this computer can already do it and, only if it cannot, what to link. Below it
 * is every AI model that can be linked, at the provider's own list price from the dated price list.
 * Linking sends nothing, and AIOS asks before every message that would leave this computer.
 */
export function ResourcesView() {
  const linked = useExtras((s) => s.linkedResources)
  const linkedIds = useMemo(() => new Set(linked.map((l) => l.id)), [linked])
  // Linked on this visit: their ticks draw themselves. Ticks for older links are already there.
  const [linkedHere, setLinkedHere] = useState<ReadonlySet<string>>(() => new Set())
  const linking = useSubject<ResourceEntry>()
  const unlinking = useSubject<ResourceEntry>()
  const limiting = useSubject<ResourceEntry>()
  const languaging = useSubject<ResourceEntry>()
  const priceList = useExtras((s) => s.priceList)
  const [checking, setChecking] = useState(false)

  // The price list ships with the app; read it again on arrival (it may have been checked since).
  useEffect(() => api.resources.loadPrices(), [])
  useEffect(() => api.resources.loadSearchServices(), [])
  const searchLinked = linked.find((l) => l.kind === 'search')

  // A linkable resource is linked with the API key the person copied (read by Electron main, never
  // by this window); the others still say linking is not in this build.
  const link = async (resource: ResourceEntry, monthlyLimit: number | null, language?: string) => {
    if (!LINKABLE.has(resource.id)) {
      notInThisBuild('Linking a resource')
      linking.setOpen(false)
      return null
    }
    const done = language === undefined ? await api.resources.link(resource.id, monthlyLimit) : await api.resources.link(resource.id, monthlyLimit, language)
    if (!done.ok) return done.reason // shown in the dialog, which stays open to try again
    linking.setOpen(false)
    setLinkedHere((s) => new Set(s).add(resource.id))
    useStore.getState().toast(
      resource.kind === 'search'
        ? { kind: 'success', title: `${resource.name} is linked`, description: 'Switch on Search the web under the message box. AIOS shows you the words before every search.' }
        : { kind: 'success', title: `${resource.name} is linked`, description: 'Pick it in a conversation. AIOS asks before anything is sent.' },
    )
    return null
  }

  const changeLanguage = async (language: string) => {
    const resource = languaging.subject
    if (!resource) return
    const done = await api.resources.setLanguage(resource.id, language)
    if (done) languaging.setOpen(false)
  }

  const changeLimit = async (monthlyLimit: number | null) => {
    const resource = limiting.subject
    if (!resource) return
    const done = await api.resources.setLimit(resource.id, monthlyLimit)
    if (done) limiting.setOpen(false)
  }

  const checkAgain = async () => {
    setChecking(true)
    try {
      await api.resources.checkPrices()
    } finally {
      setChecking(false)
    }
  }

  const unlink = () => {
    const resource = unlinking.subject
    unlinking.setOpen(false)
    if (!resource || !LINKABLE.has(resource.id)) {
      notInThisBuild('Unlinking a resource')
      return
    }
    void api.resources.unlink(resource.id)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader title="Add resources to my AI" description="Some jobs need a bigger AI model than this computer can hold. Link one with your own account. You pay the provider directly, and AIOS adds nothing.">
        {/* The promise stays in view while the prices scroll beneath it. */}
        <p className="flex items-center gap-2.5 pb-3.5 text-sm font-medium leading-5 text-ink">
          <span aria-hidden className="flex size-5 shrink-0 items-center justify-center rounded-full bg-green text-white">
            <Lock className="size-3" strokeWidth={2.25} />
          </span>
          Nothing leaves this computer unless you say so.
        </p>
      </PageHeader>

      <PageBody>
        <div className="pb-6">
          <Guide linkedIds={linkedIds} linkedHere={linkedHere} onLink={linking.show} />

          {/* Appears when the first resource is linked, and goes when the last is unlinked. */}
          <AnimatePresence initial={false}>
            {linked.length > 0 && (
              <motion.div
                key="linked"
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: 'auto', opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.3, ease: EASE }}
                className="-mx-3 -mb-6 overflow-hidden px-3 pb-6"
              >
                <div className="pt-10">
                  <LinkedPanel linked={linked} onUnlink={unlinking.show} onChangeLimit={limiting.show} onChangeLanguage={languaging.show} />
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          <section aria-labelledby="resources-search" className="mt-10">
            <SectionHeading id="resources-search" title="Web search you can link" right={`${SEARCH_RESOURCES.length} search services`}>
              Lets your AI look things up, with your say-so each time. AIOS uses one search service at a time, and shows you the words before every search.
            </SectionHeading>
            <div className="mt-4">
              <ResourceGroup
                id="resources-search-services"
                title="Search services"
                description="Each service’s own list price: Staan in euros, Brave Search in US dollars. You set a monthly limit when you link one."
                resources={SEARCH_RESOURCES}
                linkedIds={linkedIds}
                linkedHere={linkedHere}
                onLink={linking.show}
              />
            </div>
          </section>

          <section aria-labelledby="resources-all" className="mt-10">
            <SectionHeading id="resources-all" title="AI models you can link" right={`${RESOURCES.length} AI models`}>
              {priceList ? `Prices are each provider’s own list prices in US dollars, checked ${checkedOn(priceList.checked)}. ` : 'Prices are each provider’s own list prices in US dollars. '}
              A token is a piece of a word: 1,000 tokens is about 750 words.
            </SectionHeading>
            <div className="mt-4 flex flex-col gap-4">
              {priceList?.stale && (
                <Callout
                  tone="caution"
                  title="These prices may be out of date"
                  action={
                    <Button variant="secondary" size="sm" loading={checking} leading={<RefreshCw className="size-3.5" />} onClick={checkAgain}>
                      Check again
                    </Button>
                  }
                >
                  AIOS last checked them on {checkedOn(priceList.checked)} and could not get a newer list. Cost estimates may be off. Check the provider’s own prices before you rely on them.
                </Callout>
              )}
              <ResourceGroup
                id="resources-models"
                title="AI models in the cloud"
                description="Larger AI models than this computer can hold. What you ask goes to the provider and the answer comes back."
                resources={RESOURCES}
                linkedIds={linkedIds}
                linkedHere={linkedHere}
                onLink={linking.show}
              />
              <ResourceGroup
                id="resources-video"
                title="Video in the cloud"
                description="Makes short videos in Images & video. You pay fal.ai directly, and AIOS asks before every video."
                resources={VIDEO_RESOURCES}
                linkedIds={linkedIds}
                linkedHere={linkedHere}
                onLink={linking.show}
              />
            </div>
          </section>
        </div>
      </PageBody>

      {linking.subject?.kind === 'search' ? (
        <SearchLinkDialog
          key={linking.run}
          open={linking.open}
          onOpenChange={linking.setOpen}
          resource={linking.subject}
          linkedNow={searchLinked && searchLinked.id !== linking.subject.id ? (resourceById(searchLinked.id) ?? null) : null}
          onLink={link}
        />
      ) : (
        <LinkDialog key={linking.run} open={linking.open} onOpenChange={linking.setOpen} resource={linking.subject} onLink={link} />
      )}
      {limiting.subject?.kind === 'search' ? (
        <SearchLimitDialog
          key={`limit-${limiting.run}`}
          open={limiting.open}
          onOpenChange={limiting.setOpen}
          resource={limiting.subject}
          current={searchLinked?.monthly_limit ?? null}
          spent={searchLinked?.spent ?? 0}
          searches={searchLinked?.searches ?? 0}
          onSave={changeLimit}
        />
      ) : (
        <LimitDialog key={`limit-${limiting.run}`} open={limiting.open} onOpenChange={limiting.setOpen} resource={limiting.subject} current={linked.find((l) => l.id === limiting.subject?.id)?.monthly_limit ?? null} onSave={changeLimit} />
      )}
      <SearchLanguageDialog key={`language-${languaging.run}`} open={languaging.open} onOpenChange={languaging.setOpen} resource={languaging.subject} current={searchLinked?.language ?? null} onSave={changeLanguage} />
      <UnlinkDialog open={unlinking.open} onOpenChange={unlinking.setOpen} resource={unlinking.subject} onConfirm={unlink} />
    </div>
  )
}
