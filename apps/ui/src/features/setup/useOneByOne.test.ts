import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Line, LineState } from './setupSteps'
import { useOneByOne } from './useOneByOne'

const line = (id: Line['id'], state: LineState): Line => ({ id, state, title: id })

describe('Setting up shows the parts one by one (lead note)', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('moves on from a done part even while the screen redraws all the time', () => {
    const lines = (): Line[] => [line('storage', 'done'), line('documents', 'done'), line('model', 'current')]
    const { result, rerender } = renderHook(({ all }) => useOneByOne(all), { initialProps: { all: lines() } })
    expect(result.current.cursor).toBe(0)
    // a download redraws the screen every 100 ms with new objects for the same states
    for (let i = 0; i < 30; i++) {
      act(() => vi.advanceTimersByTime(100))
      rerender({ all: lines() })
    }
    expect(result.current.current?.id).toBe('model') // storage and documents have come and gone
  })

  it('stays on a part that is still running', () => {
    const all = [line('storage', 'done'), line('voice', 'current'), line('model', 'done')]
    const { result } = renderHook(() => useOneByOne(all))
    act(() => vi.advanceTimersByTime(10_000))
    expect(result.current.current?.id).toBe('voice')
  })

  it('a part seen running stays a moment after it is done, then the next comes', () => {
    const { result, rerender } = renderHook(({ all }) => useOneByOne(all), {
      initialProps: { all: [line('voice', 'current'), line('memory', 'done')] },
    })
    rerender({ all: [line('voice', 'done'), line('memory', 'done')] })
    act(() => vi.advanceTimersByTime(1_000))
    expect(result.current.current?.id).toBe('voice')
    act(() => vi.advanceTimersByTime(600))
    expect(result.current.current?.id).toBe('memory')
    act(() => vi.advanceTimersByTime(800))
    expect(result.current.current).toBeNull() // all shown
  })
})
