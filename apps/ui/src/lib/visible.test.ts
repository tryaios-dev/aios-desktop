import { afterEach, describe, expect, it, vi } from 'vitest'
import { onWindowShown, whenShown, windowHidden } from './visible'

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  document.dispatchEvent(new Event('visibilitychange'))
}

afterEach(() => setVisibility('visible'))

describe('ready for testing r1: the window rests while it is hidden', () => {
  it('a poll skips its turn while the window is hidden', () => {
    const look = vi.fn()
    const turn = whenShown(look)
    turn()
    expect(look).toHaveBeenCalledTimes(1)
    setVisibility('hidden')
    expect(windowHidden()).toBe(true)
    turn()
    turn()
    expect(look).toHaveBeenCalledTimes(1)
  })

  it('looks once as soon as the window shows again', () => {
    const look = vi.fn()
    const stop = onWindowShown(look)
    setVisibility('hidden')
    expect(look).not.toHaveBeenCalled()
    setVisibility('visible')
    expect(look).toHaveBeenCalledTimes(1)
    stop()
    setVisibility('hidden')
    setVisibility('visible')
    expect(look).toHaveBeenCalledTimes(1)
  })
})
