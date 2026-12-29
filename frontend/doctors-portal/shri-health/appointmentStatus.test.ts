import { describe, expect, it } from 'vitest'
import type { AppointmentSummary } from '../../src/api/generated/model'
import { statusOf } from './record'

// Live test 28 Dec: appointments on days that had passed, still "booked", were listed under "Also booked".
const at = (days: number, status: AppointmentSummary['status']) =>
  ({ startAt: new Date(Date.now() + days * 864e5).toISOString(), status }) as AppointmentSummary

describe('appointment status on the chart', () => {
  it('shows a past day that was never checked in as not checked in', () => {
    expect(statusOf(at(-3, 'booked'))).toBe('Not checked in')
    expect(statusOf(at(-2, 'arrived'))).toBe('Not checked in')
  })
  it('keeps future bookings booked', () => {
    expect(statusOf(at(3, 'booked'))).toBe('Booked')
  })
  it('keeps what the server says for finished, no-show and cancelled visits', () => {
    expect(statusOf(at(-3, 'fulfilled'))).toBe('Completed')
    expect(statusOf(at(-3, 'noshow'))).toBe('Missed')
    expect(statusOf(at(-3, 'cancelled'))).toBe('Cancelled')
  })
})
