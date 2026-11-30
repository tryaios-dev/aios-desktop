import { useEffect, useRef, useState } from 'react'
import { isSettled, type Line } from './setupSteps'

/** How long a part that was seen running stays open, done, before the next one comes. */
const LINGER_MS = 1500
/** How long a part that was already done when its turn came is shown before the next one. */
const QUICK_MS = 700

/**
 * The screen walks the parts in order, one at a time, whatever order the backend finishes them
 * in (it does them all at once). The part whose turn it is opens and shows its real jobs; once it
 * is done it stays a moment, closes, and the next one comes. A part that was already done comes
 * and goes quickly. So only one part is ever open (lead's note on Setting up).
 */
export function useOneByOne(all: Line[]): { cursor: number; current: Line | null } {
  const [cursor, setCursor] = useState(0)
  const seenRunning = useRef(false)
  const current = cursor < all.length ? all[cursor]! : null
  const settled = current ? isSettled(current) : false
  const there = current !== null
  // Only the turn changing, or the part becoming done, restarts the wait: the screen redraws
  // many times a second while a download runs, and that must not reset it.
  useEffect(() => {
    seenRunning.current = false
  }, [cursor])
  useEffect(() => {
    if (there && !settled) seenRunning.current = true
  }, [cursor, there, settled])
  useEffect(() => {
    if (!there || !settled) return
    const timer = window.setTimeout(() => setCursor((c) => c + 1), seenRunning.current ? LINGER_MS : QUICK_MS)
    return () => window.clearTimeout(timer)
  }, [cursor, there, settled])
  return { cursor, current }
}
