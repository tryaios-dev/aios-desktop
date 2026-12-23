import { api } from '@/lib/api'
import type { Conversation } from '@/lib/types'
import { askForDocument } from '@/features/documents/store'

/**
 * A question asked on Home, in the conversation it opened. Sent as from the conversation's own
 * message box: Use my knowledge is on Auto, and a request for a document gets a plan (B7).
 * True when it was sent; false when the words should go back into the message box.
 */
export async function askFromHome(conversation: Conversation, text: string): Promise<boolean> {
  const asked = await askForDocument(conversation, text, { knowledge_mode: 'auto' })
  if (asked.handled) return asked.ok || !asked.keepText
  return (await api.conversations.send(conversation.id, text, [], false, 'auto')).ok
}
