import { act, renderHook } from '@testing-library/react'
import { FAILURE_HOLD_MS, qualityOf, useConnectionQuality } from './connectionQuality'

describe('qualityOf', () => {
  it('offline wins over everything', () => {
    expect(qualityOf(false, { effectiveType: '4g', rtt: 50, downlink: 10 }, false)).toBe('offline')
  })
  it('a failure the call reported is Poor', () => {
    expect(qualityOf(true, { effectiveType: '4g', rtt: 50, downlink: 10 }, true)).toBe('poor')
  })
  it('says Connected, never Good, without a measurement', () => {
    expect(qualityOf(true, undefined, false)).toBe('unknown')
    expect(qualityOf(true, {}, false)).toBe('unknown')
  })
  it('grades by type, round trip and bandwidth', () => {
    expect(qualityOf(true, { effectiveType: '4g', rtt: 80, downlink: 8 }, false)).toBe('good')
    expect(qualityOf(true, { effectiveType: '3g' }, false)).toBe('fair')
    expect(qualityOf(true, { effectiveType: '4g', rtt: 400 }, false)).toBe('fair')
    expect(qualityOf(true, { effectiveType: '4g', downlink: 1 }, false)).toBe('fair')
    expect(qualityOf(true, { effectiveType: '2g' }, false)).toBe('poor')
    expect(qualityOf(true, { rtt: 900 }, false)).toBe('poor')
    expect(qualityOf(true, { downlink: 0.3 }, false)).toBe('poor')
  })
})

describe('useConnectionQuality', () => {
  afterEach(() => vi.useRealTimers())

  it('follows online and offline, and holds a reported failure for 30 s', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useConnectionQuality())
    expect(result.current.quality).toBe('unknown')
    const onLine = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    act(() => {
      window.dispatchEvent(new Event('offline'))
    })
    expect(result.current.quality).toBe('offline')
    onLine.mockReturnValue(true)
    act(() => {
      window.dispatchEvent(new Event('online'))
    })
    expect(result.current.quality).toBe('unknown')
    act(() => result.current.reportFailure())
    expect(result.current.quality).toBe('poor')
    act(() => {
      vi.advanceTimersByTime(FAILURE_HOLD_MS)
    })
    expect(result.current.quality).toBe('unknown')
    onLine.mockRestore()
  })
})
