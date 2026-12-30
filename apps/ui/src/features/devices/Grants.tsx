import { useQuery } from '@tanstack/react-query'
import type { DeviceGrants } from '@aios/bridge-contract'
import { bridge } from '@/bridge'
import { useStore } from '@/lib/store'
import { Checkbox } from '@/components/ui/fields'

/** The projects and collections a phone may use. Nothing is ticked until the person ticks it
 * (MOB-PAIR-05): a phone sees only what is ticked here, nothing by class or by default. */
export function Grants({ value, onChange, idPrefix }: { value: DeviceGrants; onChange: (next: DeviceGrants) => void; idPrefix: string }) {
  const projects = useStore((s) => s.projects).filter((p) => !p.archived)
  const collections = useQuery({ queryKey: ['knowledge-collections'], queryFn: () => bridge().knowledge.collections() }).data ?? []
  const toggle = (kind: keyof DeviceGrants, item: string, on: boolean) => {
    const rest = value[kind].filter((x) => x !== item)
    onChange({ ...value, [kind]: on ? [...rest, item] : rest })
  }
  return (
    <div className="grid gap-5 sm:grid-cols-2">
      <TickList
        title="Projects"
        empty="No projects yet."
        items={projects.map((p) => ({ key: p.id, label: p.name }))}
        ticked={value.projects}
        onTick={(key, on) => toggle('projects', key, on)}
        idPrefix={`${idPrefix}-project`}
      />
      <TickList
        title="Collections in My secure knowledge"
        empty="No collections yet."
        items={collections.map((c) => ({ key: c.name, label: c.name }))}
        ticked={value.collections}
        onTick={(key, on) => toggle('collections', key, on)}
        idPrefix={`${idPrefix}-collection`}
      />
    </div>
  )
}

function TickList({ title, empty, items, ticked, onTick, idPrefix }: { title: string; empty: string; items: Array<{ key: string; label: string }>; ticked: string[]; onTick: (key: string, on: boolean) => void; idPrefix: string }) {
  return (
    <fieldset className="min-w-0">
      <legend className="label-mono mb-2">{title}</legend>
      {items.length === 0 ? (
        <p className="text-sm text-ink-50">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((item, i) => {
            const id = `${idPrefix}-${i}`
            return (
              <li key={item.key} className="flex items-center gap-2.5">
                <Checkbox id={id} checked={ticked.includes(item.key)} onCheckedChange={(on) => onTick(item.key, on === true)} />
                <label htmlFor={id} className="min-w-0 truncate text-sm text-ink">
                  {item.label}
                </label>
              </li>
            )
          })}
        </ul>
      )}
    </fieldset>
  )
}
