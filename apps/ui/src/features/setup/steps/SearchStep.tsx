import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { useStore } from '@/lib/store'
import type { ResourceEntry, SearchService } from '@/lib/types'
import { SEARCH_KEY_PAGES, SEARCH_RESOURCES, formatLimit } from '@/data/resources'
import { Button } from '@/components/ui/button'
import { Steps } from '@/features/skills/shared'
import { KindTile } from '@/features/resources/ResourceParts'
import { SearchLinkDialog } from '@/features/resources/SearchLinkDialog'
import { Plate, StepBody, StepFooter, StepHeading } from '../SetupFrame'

/**
 * Step 5 (F2, R1). Says plainly that the AI cannot look up anything current without a search
 * service, shows the two services side by side, and can be skipped. Link opens the same two link
 * steps as Add resources to my AI, then setup carries on to Ready. Skipping changes nothing else.
 */
export function SearchStep({ note, onBack, onContinue }: { note?: string; onBack: () => void; onContinue: () => void }) {
  const services = useExtras((s) => s.searchServices)
  const linked = useExtras((s) => s.linkedResources.find((l) => l.kind === 'search'))
  const [linking, setLinking] = useState<ResourceEntry | null>(null)
  const [run, setRun] = useState(0)
  useEffect(() => api.resources.loadSearchServices(), [])

  const link = async (resource: ResourceEntry, monthlyLimit: number, language: string) => {
    const done = await api.resources.link(resource.id, monthlyLimit, language)
    if (!done.ok) return done.reason
    setLinking(null)
    useStore.getState().toast({ kind: 'success', title: `${resource.name} is linked`, description: 'Search stays off until you switch it on in a conversation.' })
    onContinue()
    return null
  }

  return (
    <>
      <StepBody>
        <StepHeading
          note={note}
          title="Let your AI look things up"
          lede="Your AI runs on this computer and cannot go online by itself. Without a search service it cannot look up anything current, such as news, prices or opening hours. Link one and it can, with your say-so each time."
        />
        <div className="mt-6 grid gap-3 sm:grid-cols-2">
          {SEARCH_RESOURCES.map((resource) => (
            <ServiceCard
              key={resource.id}
              resource={resource}
              service={services.find((s) => s.id === resource.id)}
              linked={linked?.id === resource.id}
              onLink={() => {
                setRun((r) => r + 1)
                setLinking(resource)
              }}
            />
          ))}
        </div>
        <Plate tone="paper" className="mt-4">
          <Steps
            items={[
              'You use your own account and key. You pay the service directly, and AIOS adds nothing.',
              'Search stays off until you switch it on in a conversation.',
              'AIOS shows you the exact words before every search. Only those words go out.',
            ]}
          />
        </Plate>
        <p className="mt-4 text-sm leading-5 text-ink-soft">
          Not sure yet? Skip this step and link one later in Add resources to my AI. Until then your AI answers from what it already knows and says when it cannot look something up.
        </p>
      </StepBody>
      <StepFooter
        onBack={onBack}
        secondary={
          <Button variant="ghost" size="lg" onClick={onContinue}>
            {linked ? 'Continue' : 'Skip for now'}
          </Button>
        }
      />
      <SearchLinkDialog
        key={run}
        open={linking !== null}
        onOpenChange={(open) => !open && setLinking(null)}
        resource={linking}
        linkedNow={linked && linking && linked.id !== linking.id ? (SEARCH_RESOURCES.find((r) => r.id === linked.id) ?? null) : null}
        onLink={link}
      />
    </>
  )
}

function ServiceCard({ resource, service, linked, onLink }: { resource: ResourceEntry; service: SearchService | undefined; linked: boolean; onLink: () => void }) {
  const searches = service ? Math.round(service.free / service.price).toLocaleString('en-GB') : '1,000'
  const rows: Array<[string, string]> = [
    ['Free each month', service?.id === 'brave' ? `About ${searches} searches` : `${searches} searches`],
    ['After that', service ? `${formatLimit(service.price * 1000, service.currency)} per 1,000` : ''],
    ['To sign up', SEARCH_KEY_PAGES[resource.id]?.signUp.replace(/^.* asks for your /, '').replace(/\.$/, '').replace(/^./, (c) => c.toUpperCase()) ?? ''],
  ]
  return (
    <Plate as="section" aria-label={resource.name} className="flex flex-col">
      <div className="flex items-center gap-3">
        <KindTile resource={resource} size="sm" />
        <div className="min-w-0">
          <h3 className="text-md font-semibold text-ink">{resource.name}</h3>
          <p className="text-xs leading-4.5 text-ink-50">
            {service?.company ?? resource.provider}, {resource.based === 'the United States' ? 'United States' : resource.based}
          </p>
        </div>
      </div>
      <p className="mt-2.5 text-xs leading-4.5 text-ink-soft">Languages: {resource.id === 'staan' ? 'English, French and German' : 'Many, beyond those three'}</p>
      <dl className="mt-2.5 flex flex-col gap-1 text-xs leading-4.5">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-ink-50">{k}</dt>
            <dd className="text-right text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-auto pt-3.5">
        <Button variant={linked ? 'ghost' : 'secondary'} size="sm" className="w-full" disabled={linked || !service} onClick={onLink}>
          {linked ? `${resource.name} is linked` : `Link ${resource.name}`}
        </Button>
      </div>
    </Plate>
  )
}
