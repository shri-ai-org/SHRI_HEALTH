// @vitest-environment node
import type { Problem } from '../../../../design-system'
import { bookingFailure, upcomingBooked } from './bookingFailure'

const problem = (status: number, code: string, errors?: Problem['errors']): Problem => ({ type: 'about:blank', title: code, status, code, ...(errors ? { errors } : {}) })
const rule = (pointer: string, code: string) => problem(422, 'business-rule-violation', [{ in: 'body', pointer, code }])
const booking = { moving: false, upcoming: 0 }

describe('bookingFailure', () => {
  it.each([
    ['/reasonCode', 'required', 'sc-reason', 'Select a reason for visit'],
    ['/appointmentTypeId', 'invalid-reference', 'sc-type', /can't be booked online at this location/],
    ['/providerId', 'invalid-reference', 'sc-provider', /Choose another provider/],
    ['/facilityId', 'invalid-reference', 'sc-facility', /Choose another location/],
  ])('points %s at its field', (pointer, code, fieldId, words) => {
    const r = bookingFailure(rule(pointer, code), booking)
    expect(r.fields).toEqual([{ fieldId, message: expect.stringMatching(words) as string }])
    expect(r.failure).toBeNull()
    expect(r.timeGone).toBe(false)
  })

  it('asks for another time when it was taken, or is outside what can be booked', () => {
    expect(bookingFailure(problem(409, 'booking-conflict'), booking)).toMatchObject({ fields: [{ fieldId: 'sc-time', message: 'That time was just taken. Pick another time.' }], timeGone: true })
    expect(bookingFailure(rule('/startAt', 'out-of-range'), { moving: false, upcoming: 1 })).toMatchObject({ fields: [{ fieldId: 'sc-time' }], failure: null, timeGone: true })
  })

  it('names the limit, not the time, when the patient already has 2 visits ahead', () => {
    const r = bookingFailure(rule('/startAt', 'out-of-range'), { moving: false, upcoming: 2 })
    expect(r).toMatchObject({ fields: [], timeGone: false, failure: { seeAppointments: true } })
    expect(r.failure?.text).toMatch(/up to 2 upcoming appointments/)
  })

  it('mentions both causes when the list of visits could not be read', () => {
    expect(bookingFailure(rule('/startAt', 'out-of-range'), { moving: false, upcoming: null }).fields[0]?.message).toMatch(/outside the provider's hours.*already have 2 upcoming/)
  })

  it('explains a visit that cannot be moved', () => {
    const moving = { moving: true, upcoming: 0 }
    expect(bookingFailure(problem(422, 'business-rule-violation', [{ in: 'path', name: 'appointmentId', code: 'not-editable' }]), moving).failure?.text).toMatch(/as a follow-up/)
    expect(bookingFailure(rule('/startAt', 'out-of-range'), { ...moving, tooLate: true }).failure?.text).toMatch(/too late to move/)
    expect(bookingFailure(problem(409, 'invalid-state-transition'), moving).failure?.text).toMatch(/can't be moved anymore/)
    expect(bookingFailure(problem(404, 'not-found'), moving).failure?.text).toMatch(/couldn't find this appointment/)
  })

  it.each([
    [422, 'business-rule-violation', /online booking rules\. Try another time, or call the clinic/],
    [422, 'idempotency-key-reused', /Try another time/],
    [400, 'malformed-request', /Try another time/],
    [401, 'session-expired', /Sign in again/],
    [403, 'permission-denied', /call the clinic/],
    [403, 'csrf-check-failed', /Reload/],
    [429, 'rate-limited', /Wait a few minutes/],
    [500, 'internal-error', /on our side\. Try again/],
    [0, 'service-unavailable', /internet connection/],
  ])('gives %i %s a reason and a next step, and never talks of highlighted fields', (status, code, words) => {
    const r = bookingFailure(problem(status, code), booking)
    expect(r.fields).toEqual([])
    expect(r.failure?.text).toMatch(words)
    expect(r.failure?.text).not.toMatch(/highlighted/)
  })

  it('counts booked visits still ahead, without the one being moved', () => {
    const now = Date.parse('2027-01-02T12:00:00Z')
    const a = (id: string, startAt: string, status: 'booked' | 'cancelled' = 'booked') => ({ id, startAt, status })
    const list = [a('1', '2027-01-03T12:00:00Z'), a('2', '2027-01-04T12:00:00Z'), a('3', '2027-01-05T12:00:00Z', 'cancelled'), a('4', '2027-01-02T11:00:00Z')]
    expect(upcomingBooked(list, now)).toBe(2)
    expect(upcomingBooked(list, now, '1')).toBe(1)
  })
})
