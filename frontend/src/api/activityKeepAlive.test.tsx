import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KEEP_ALIVE_KEY, useActivityKeepAlive, type ActivityKeepAlive } from './activityKeepAlive'

// D129: activity is reported at most once a minute, never inside the warning window, and only
// while someone is signed in.
const START = Date.parse('2026-12-09T09:00:00Z')
const idleIn = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString()

function Probe(props: ActivityKeepAlive) {
  useActivityKeepAlive(props)
  return null
}

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  window.localStorage.clear()
})

describe('the activity keep-alive', () => {
  it('shares the minute with the other tabs: a report from another tab moves this tab’s next one (#635 0.2)', () => {
    vi.useFakeTimers({ now: START })
    const refresh = vi.fn().mockResolvedValue(undefined)
    window.localStorage.setItem(KEEP_ALIVE_KEY, String(START - 20_000)) // another tab, 20 s ago
    render(<Probe idleExpiresAt={idleIn(30)} warnBeforeMs={120_000} refresh={refresh} />)
    fireEvent.mouseMove(window)
    expect(refresh).not.toHaveBeenCalled() // that tab's minute isn't up yet
    act(() => vi.advanceTimersByTime(40_000))
    expect(refresh).toHaveBeenCalledTimes(1) // when it is, this tab's activity is reported
    expect(window.localStorage.getItem(KEEP_ALIVE_KEY)).toBe(String(START + 40_000))
  })

  it('reports the first activity at once, then at most once a minute, including activity late in the minute', () => {
    vi.useFakeTimers({ now: START })
    const refresh = vi.fn().mockResolvedValue(undefined)
    render(<Probe idleExpiresAt={idleIn(10)} warnBeforeMs={60_000} refresh={refresh} />)
    fireEvent.mouseMove(window)
    expect(refresh).toHaveBeenCalledTimes(1)
    for (const e of ['keyDown', 'scroll', 'touchStart', 'wheel', 'mouseDown'] as const) fireEvent[e](window)
    act(() => vi.advanceTimersByTime(30_000))
    fireEvent.mouseMove(window)
    expect(refresh).toHaveBeenCalledTimes(1)
    act(() => vi.advanceTimersByTime(30_000))
    expect(refresh).toHaveBeenCalledTimes(2)
    act(() => vi.advanceTimersByTime(5 * 60_000))
    expect(refresh).toHaveBeenCalledTimes(2) // no activity, no refresh
  })

  it('reports nothing in the last minute before the idle limit: only Stay signed in keeps the session then', () => {
    vi.useFakeTimers({ now: START })
    const refresh = vi.fn().mockResolvedValue(undefined)
    render(<Probe idleExpiresAt={idleIn(0.5)} warnBeforeMs={60_000} refresh={refresh} />)
    fireEvent.mouseMove(window)
    fireEvent.keyDown(window)
    act(() => vi.advanceTimersByTime(60_000))
    expect(refresh).not.toHaveBeenCalled()
  })

  it('reports nothing when nobody is signed in, and stops listening at sign-out', () => {
    vi.useFakeTimers({ now: START })
    const refresh = vi.fn().mockResolvedValue(undefined)
    const { rerender } = render(<Probe idleExpiresAt={null} warnBeforeMs={60_000} refresh={refresh} />)
    fireEvent.click(window)
    expect(refresh).not.toHaveBeenCalled()
    rerender(<Probe idleExpiresAt={idleIn(10)} warnBeforeMs={60_000} refresh={refresh} />)
    fireEvent.click(window)
    expect(refresh).toHaveBeenCalledTimes(1)
    rerender(<Probe idleExpiresAt={null} warnBeforeMs={60_000} refresh={refresh} />)
    act(() => vi.advanceTimersByTime(2 * 60_000))
    fireEvent.click(window)
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('ignores a failed refresh (the session’s own checks catch an ended session)', async () => {
    vi.useFakeTimers({ now: START })
    const refresh = vi.fn().mockRejectedValue(new Error('network'))
    render(<Probe idleExpiresAt={idleIn(10)} warnBeforeMs={60_000} refresh={refresh} />)
    fireEvent.mouseMove(window)
    await act(async () => undefined)
    expect(refresh).toHaveBeenCalledTimes(1)
  })
})
