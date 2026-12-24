/**
 * At rest means at rest (Ready for testing R1): while the window is hidden (minimised), the
 * window's polls skip their turn, and look once as soon as it shows again. The answer being
 * written is followed whatever happens, so it is not paused.
 */
export function windowHidden(): boolean {
  return typeof document !== 'undefined' && document.visibilityState === 'hidden'
}

/** Calls `fn` each time the window shows again. Returns the function that stops it. */
export function onWindowShown(fn: () => void): () => void {
  if (typeof document === 'undefined') return () => undefined
  const listener = () => {
    if (!windowHidden()) fn()
  }
  document.addEventListener('visibilitychange', listener)
  return () => document.removeEventListener('visibilitychange', listener)
}

/** A poll's turn: `fn` only while the window is shown. */
export function whenShown(fn: () => void): () => void {
  return () => {
    if (!windowHidden()) fn()
  }
}
