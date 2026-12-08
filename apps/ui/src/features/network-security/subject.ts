import type { ReactNode } from 'react'
import type { NetworkFinding } from '@/lib/types'

/** One line of "What was seen" in the panel. */
export interface PanelFact {
  k: string
  v: ReactNode
  /** A path, an address or a file name: set in the mono face. */
  mono?: boolean
}

/**
 * What the side panel is showing. A finding, or one line of "What AIOS saw" that led to no finding:
 * the same panel, with the facts and nothing to do.
 */
export type PanelSubject =
  | { kind: 'finding'; finding: NetworkFinding }
  | { kind: 'row'; id: string; art: string; title: string; facts: PanelFact[]; first_seen?: string | null; last_seen?: string }
