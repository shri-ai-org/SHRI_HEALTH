import type { PortalAppointment } from '../../../../api/generated/model'
import { fieldKey, type Problem } from '../../../../design-system'
import { failureText, fieldIssues, type FieldIssue, type FieldMap } from '../../failures'

/** The contract's limit (`bookPortalAppointment`): at most 2 upcoming appointments per patient. */
export const MAX_UPCOMING = 2

/** Booked visits still ahead, as the server counts them; the one being moved doesn't count. */
export function upcomingBooked(appointments: ReadonlyArray<Pick<PortalAppointment, 'id' | 'status' | 'startAt'>>, now: number, exceptId?: string): number {
  return appointments.filter((a) => a.status === 'booked' && Date.parse(a.startAt) > now && a.id !== exceptId).length
}

export const TAKEN = 'That time was just taken. Pick another time.'

/** Why the limit stops this booking and what to do, for the notice and the refusal. */
export function limitText(moving: boolean): string {
  return moving
    ? `You can have up to ${MAX_UPCOMING} upcoming appointments when you book or move one online. To move this one, please call the clinic.`
    : `You can have up to ${MAX_UPCOMING} upcoming appointments when you book online. Cancel visits you don't need, or call the clinic to book another.`
}

export interface BookingFailure {
  /** Fields to highlight, first problem first. */
  fields: FieldIssue[]
  /** The reason when no field explains it. */
  failure: { title: string; text: string; seeAppointments?: boolean } | null
  /** The chosen time can't be used: clear it and read the free times again. */
  timeGone: boolean
}

const BOOK_FIELDS: FieldMap = {
  '/facilityId': { fieldId: 'sc-facility', message: "This location doesn't take online bookings. Choose another location, or call the clinic." },
  '/appointmentTypeId': { fieldId: 'sc-type', message: "This type of visit can't be booked online at this location. Choose another type, or call the clinic." },
  '/reasonCode': { fieldId: 'sc-reason', message: 'Select a reason for visit' },
  '/providerId': { fieldId: 'sc-provider', message: "This provider can't be booked at this location. Choose another provider." },
}

const TIME_REFUSED = "This time can't be booked online. It may be too soon, too far ahead or outside the provider's hours. Pick another time."
const MOVE_REFUSED = "This appointment can't be moved to this time online. Pick another time, or call the clinic."

/**
 * A refused booking or reschedule in the patient's words. The server answers `/startAt`
 * `out-of-range` both for a time it can't book and for a patient at the upcoming limit, so
 * `upcoming` (the patient's other booked visits, or null when that couldn't be read) tells them apart.
 * `tooLate`: the server already said this visit can't be moved online (`canReschedule`).
 */
export function bookingFailure(problem: Problem, { moving, upcoming, tooLate = false }: { moving: boolean; upcoming: number | null; tooLate?: boolean }): BookingFailure {
  const title = moving ? 'Not rescheduled' : 'Not scheduled'
  const none = { fields: [], timeGone: false }
  if (problem.code === 'booking-conflict') return { fields: [{ fieldId: 'sc-time', message: TAKEN }], failure: null, timeGone: true }

  const errors = problem.errors ?? []
  if (errors.some((e) => fieldKey(e) === 'appointmentId')) {
    return { ...none, failure: { title, text: "Your clinic scheduled this visit as a follow-up, so it can't be changed online. Please call the clinic." } }
  }
  if (errors.some((e) => fieldKey(e) === '/startAt')) {
    if (upcoming !== null && upcoming >= MAX_UPCOMING) return { ...none, failure: { title, text: limitText(moving), seeAppointments: true } }
    if (tooLate) return { ...none, failure: { title, text: "It's too late to move this appointment online. Please call the clinic." } }
    const unsure = upcoming === null && !moving ? ` If you already have ${MAX_UPCOMING} upcoming appointments, call the clinic.` : ''
    return { fields: [{ fieldId: 'sc-time', message: (moving ? MOVE_REFUSED : TIME_REFUSED) + unsure }], failure: null, timeGone: true }
  }
  // While moving, only the provider and the time can be changed here.
  const fields = fieldIssues(problem, moving ? { '/providerId': BOOK_FIELDS['/providerId'] as FieldMap[string] } : BOOK_FIELDS)
  if (fields.length) return { fields, failure: null, timeGone: false }

  if (problem.status === 403 && problem.code !== 'csrf-check-failed') return { ...none, failure: { title, text: "Your record can't be used to book online. Please call the clinic." } }
  if (moving && problem.code === 'invalid-state-transition') return { ...none, failure: { title, text: "This appointment can't be moved anymore. It may have been canceled or already started.", seeAppointments: true } }
  if (moving && problem.status === 404) return { ...none, failure: { title, text: "We couldn't find this appointment anymore.", seeAppointments: true } }
  if (problem.status === 422 || problem.status === 400) {
    return { ...none, failure: { title, text: "This appointment doesn't fit the clinic's online booking rules. Try another time, or call the clinic." } }
  }
  return { ...none, failure: { title, text: failureText(problem) } }
}
