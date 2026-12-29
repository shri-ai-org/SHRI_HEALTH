import { describe, expect, it } from 'vitest'

import { relativeDayLabel, shortDayLabel } from '../src/utils/dates'

// Live test 28 Dec (dep): the front office showed "Sun 27 Dec"; U.S. order is "Sun Dec 27".
describe('front office day labels in U.S. order', () => {
  it('puts the month before the day', () => {
    expect(shortDayLabel('2026-12-27')).toBe('Sun Dec 27')
    expect(shortDayLabel('2026-10-14')).toBe('Wed Oct 14')
    expect(relativeDayLabel('2026-12-31', '2026-12-28')).toBe('Thu Dec 31')
    expect(relativeDayLabel('2026-12-29', '2026-12-28')).toBe('Tomorrow')
  })
})
