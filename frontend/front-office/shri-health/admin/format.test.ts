import { afterEach, describe, expect, it, vi } from 'vitest'

import { setClinicTimeZone } from '../../src/domain/time'
import { dayBefore, when, words } from './format'

// The Administration screens' times (D40): the clinic's zone once read, else America/Los_Angeles,
// never the computer's. Run with TZ=Asia/Kolkata to prove the computer's zone is ignored.

afterEach(() => {
  setClinicTimeZone(null)
  vi.useRealTimers()
})

describe('when', () => {
  it('uses America/Los_Angeles in 12-hour US format when the clinic zone is not known', () => {
    setClinicTimeZone(null)
    expect(when('2026-11-19T23:10:00Z')).toBe('Nov 19, 2026, 3:10 PM')
    expect(when('2026-07-04T19:05:00Z')).toBe('Jul 4, 2026, 12:05 PM')
  })

  it('uses the clinic zone once the front office has read it', () => {
    setClinicTimeZone('America/New_York')
    expect(when('2026-11-19T23:10:00Z')).toBe('Nov 19, 2026, 6:10 PM')
  })

  it('shows a dash for no time', () => {
    expect(when(null)).toBe('—')
  })
})

describe('dayBefore', () => {
  it('counts days in Los Angeles when the clinic zone is not known', () => {
    setClinicTimeZone(null)
    vi.useFakeTimers()
    // 03:00 UTC on Dec 3 is still Dec 2 in Los Angeles (and already Dec 3 in India).
    vi.setSystemTime(new Date('2026-12-03T03:00:00Z'))
    expect(dayBefore(0)).toBe('2026-12-02')
    expect(dayBefore(6)).toBe('2026-11-26')
  })
})

describe('words', () => {
  it('keeps abbreviations in capitals (live test 28 Dec: "Phi read", "Ai")', () => {
    expect(words('phi-read')).toBe('PHI read')
    expect(words('phi-write')).toBe('PHI write')
    expect(words('ai')).toBe('AI')
    expect(words('breakGlass')).toBe('Break glass')
    expect(words('integration-messages')).toBe('Integration messages')
  })
})
