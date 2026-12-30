import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import type { MaskRecord } from '@aios/bridge-contract'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { resourceForModel, type Message } from '@/lib/types'
import { MaskRecordDialog } from './MaskRecordDialog'
import { details } from './words'

/**
 * Under a message sent to a cloud model: how many private details were hidden from it. Pressing
 * it shows the record of that send: what the model received and what each placeholder stood for.
 */
export function MaskShield({ message }: { message: Message }) {
  const target = useExtras((s) => resourceForModel(s.linkedResources, message.model_id)?.name) ?? 'the cloud AI model'
  const [record, setRecord] = useState<MaskRecord | null>(null)
  const [open, setOpen] = useState(false)
  const hidden = message.hidden ?? 0
  const parts = message.parts_sent ?? 0
  if (!hidden && !parts) return null
  return (
    <>
      <button
        type="button"
        onClick={async () => {
          const found = await api.masking.record(message.conversation_id, message.id)
          if (!found) return
          setRecord(found)
          setOpen(true)
        }}
        className="inline-flex h-5 items-center gap-1 rounded-sm px-1 text-2xs font-medium text-green-dark transition-colors duration-(--duration-micro) hover:bg-green-wash"
      >
        <ShieldCheck className="size-3" strokeWidth={2} aria-hidden />
        {hidden ? `${details(hidden)} hidden from ${target}` : `What ${target} received`}
      </button>
      <MaskRecordDialog open={open} onOpenChange={setOpen} record={record} target={target} />
    </>
  )
}
