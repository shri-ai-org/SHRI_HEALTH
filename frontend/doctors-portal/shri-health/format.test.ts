import { describe, expect, it } from 'vitest'

import { formatDateLong, formatDate as formatDateShared } from '@/data/format'
import { formatClinicDateTime, formatDate, formatTime } from './format'

// No facility zone read yet: the clinic's clock is America/Los_Angeles, never the browser's.
describe('shared date formatters (QA 23 Dec)', () => {
  it('reads an instant as a U.S. date and 12-hour time in Pacific time', () => {
    expect(formatClinicDateTime('2026-12-23T17:30:00Z')).toBe('Dec 23, 2026, 9:30 AM')
    expect(formatTime('2026-12-23T21:05:00Z')).toBe('1:05 PM')
  })
  it('uses the clinic’s day, not the UTC day', () => {
    expect(formatDate('2026-12-24T03:00:00Z')).toBe('Dec 23, 2026')
  })
  it('shows a date with no time as that day, never a day early (#806 review)', () => {
    const tz = process.env.TZ
    process.env.TZ = 'America/Los_Angeles'
    try {
      expect(formatDate('2026-12-01')).toBe('Dec 1, 2026')
      expect(formatDateShared('2026-12-01')).toBe('Dec 1, 2026')
      expect(formatDateLong('2026-12-01')).toBe('Tue Dec 1, 2026')
    } finally {
      process.env.TZ = tz
    }
  })
})
