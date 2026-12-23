import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useVideoJoin } from './useVideoJoin'

const waiting = { type: 'about:blank', title: 'x', status: 409, code: 'invalid-state-transition' }
const join = { domain: 'meet.company-domain.invalid', roomName: 'r', token: 't', expiresAt: 'x', role: 'participant' as const }
const flush = () => act(async () => { await Promise.resolve() })

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('useVideoJoin (#635 Stage 4)', () => {
  it('waits every 10 s until the clinician starts, then joins', async () => {
    const call = vi.fn().mockRejectedValueOnce(waiting).mockRejectedValueOnce(waiting).mockResolvedValue(join)
    const { result } = renderHook(() => useVideoJoin('ap1', call))
    await flush()
    expect(result.current.state.phase).toBe('waiting')
    await act(async () => { await vi.advanceTimersByTimeAsync(9_999) })
    expect(call).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(call).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(result.current.state).toEqual({ phase: 'joined', join })
    expect(call).toHaveBeenCalledTimes(3)
  })

  it('stops for consent and asks again only on retry', async () => {
    const call = vi.fn().mockRejectedValueOnce({ ...waiting, code: 'consent-required' }).mockResolvedValue(join)
    const { result } = renderHook(() => useVideoJoin('ap1', call))
    await flush()
    expect(result.current.state).toMatchObject({ phase: 'stopped', refusal: { kind: 'consent' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(call).toHaveBeenCalledTimes(1)
    act(() => result.current.retry())
    await flush()
    expect(result.current.state.phase).toBe('joined')
  })

  it('stops asking when the page closes', async () => {
    const call = vi.fn().mockRejectedValue(waiting)
    const { unmount } = renderHook(() => useVideoJoin('ap1', call))
    await flush()
    unmount()
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(call).toHaveBeenCalledTimes(1)
  })
})
