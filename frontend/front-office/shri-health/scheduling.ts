// Scheduling on the SHRI_HEALTH API: who and when can be booked, the bookings, and check-in.
//
// As with patients (shri-health/patients.ts), every result is reconciled into the store and the screens
// keep their selectors. The contract's doctors, free times and bookings become Care Entry's
// providers, `serverSlots` and appointments; a server provider's slot grid is the server's free
// times plus its bookings (domain/selectors.getDoctorSchedule).
//
// Field mapping, Care Entry ⇄ contract:
//   Provider.providerId    ⇐ BookableProvider.id;  name ⇐ displayName
//   Provider.department    ⇐ specialties[0] (the contract has no departments)
//   consultationType       ⇐ whether any appointment type is `telehealth`
//   Appointment.date/slot  ⇄ startAt, shown in the facility's time zone (SHRI_HEALTH D40)
//   Appointment.mode       ⇄ the appointment type: In person → the first non-telehealth type,
//                            Teleconsult → the first telehealth type
//   Appointment.reason     ⇄ reasonForVisit
//   Appointment.status     ⇐ status: booked and arrived → Confirmed (the contract takes no payment
//                            before a visit), checked-in → Checked-in, fulfilled → Completed,
//                            cancelled → Cancelled, noshow → No-show
//   facility               ⇐ the first bookable facility (Care Entry has no facility choice)
//   queue token            ⇐ never (the contract has no tokens; the token stays Care Entry's own)
import {
  bookAppointment as apiBookAppointment,
  cancelAppointment as apiCancelAppointment,
  checkInAppointment as apiCheckInAppointment,
  listAppointments as apiListAppointments,
  listPatientAppointments as apiListPatientAppointments,
  listBookableAppointmentTypes as apiListBookableAppointmentTypes,
  listBookableFacilities as apiListBookableFacilities,
  listBookableProviders as apiListBookableProviders,
  listSlots as apiListSlots,
  recordVisitStatus as apiRecordVisitStatus,
  rescheduleAppointment as apiRescheduleAppointment,
  undoCheckIn as apiUndoCheckIn,
} from '../../src/api/generated/endpoints/scheduling/scheduling'
import type {
  Appointment as ApiAppointment,
  AppointmentSummary,
  BookableAppointmentType,
  BookableFacility,
  BookableProvider,
} from '../../src/api/generated/model'
import { API_BASE } from '../../src/api/client'
import { ApiError, REAL_API, newIdempotencyKey } from './client'
import { loadCandidates } from './patients'
import { getState, setState } from '../src/domain/store'
import { addDaysToKey } from '../src/domain/selectors'
import { setClinicTimeZone, slotLabel, todayKey } from '../src/domain/time'
import { formatDateKey } from '../src/utils/dates'
import type { Appointment, AppointmentStatus, ConsultMode, UnavailableParty } from '../src/types/appointment'
import type { Provider } from '../src/types/doctor'
import type { QueueTokenStatus } from '../src/types/queue'

const STATUS_FROM_API: Record<string, AppointmentStatus> = {
  booked: 'Confirmed',
  arrived: 'Confirmed',
  'checked-in': 'Checked-in',
  fulfilled: 'Completed',
  cancelled: 'Cancelled',
  noshow: 'No-show',
}

/** What the booking screens need from the server, loaded once per page open. */
interface Bookable {
  facility: BookableFacility
  types: BookableAppointmentType[]
}

let bookable: Promise<Bookable> | null = null
/** The appointment types, once loaded (for the mode of a booking). */
let bookableTypes: BookableAppointmentType[] = []
/** A bookable appointment type's name, once the schedule is loaded. */
export function appointmentTypeName(id?: string): string | undefined {
  return id ? bookableTypes.find((t) => t.id === id)?.name : undefined
}
/** The server's exact start of each free time shown, by `providerId|date|slot`. */
const startAtBySlot = new Map<string, string>()

/** `startAt` as the clinic's date and "HH:MM": the facility's time zone once it is the clinic's
 *  (SHRI_API=real, D40), else the browser's, like the sample data it sits beside. */
export function facilityTime(startAt: string): { date: string; slot: string } {
  const at = Date.parse(startAt)
  return { date: todayKey(new Date(at)), slot: slotLabel(at) }
}

function typeFor(mode: ConsultMode): BookableAppointmentType | null {
  return bookableTypes.find((t) => Boolean(t.telehealth) === (mode === 'Teleconsult')) ?? null
}

/** The visit types the desk can book in this mode (M10): in person or teleconsult, as the server lists them. */
export function bookableTypesFor(mode: ConsultMode): Array<{ id: string; name: string; minutes: number }> {
  return bookableTypes.filter((t) => Boolean(t.telehealth) === (mode === 'Teleconsult')).map((t) => ({ id: t.id, name: t.name, minutes: t.defaultDurationMinutes }))
}

function fromProvider(p: BookableProvider, types: BookableAppointmentType[], slotMinutes: number): Provider {
  const tele = types.some((t) => t.telehealth)
  const inPerson = types.some((t) => !t.telehealth)
  const specialty = p.specialties?.[0] ?? 'General Medicine'
  return {
    providerId: p.id,
    name: p.displayName,
    gender: 'Other',
    dateOfBirth: null,
    mobile: '',
    email: null,
    department: specialty,
    specialty,
    qualification: null,
    registrationNumber: '',
    experienceYears: 0,
    employeeId: '',
    consultationType: tele && inPerson ? 'Outpatient + Teleconsult' : tele ? 'Teleconsult only' : 'Outpatient',
    consultationFee: 0,
    room: null,
    loginEmail: null,
    role: 'Consultant',
    status: 'Active',
    // Only the slot length is used: a server provider's times come from the server (serverSlots).
    schedule: { workingDays: [0, 1, 2, 3, 4, 5, 6], startTime: '00:00', endTime: '23:59', slotMinutes, breaks: [] },
    createdAt: Date.now(),
  }
}

function fromAppointment(a: AppointmentSummary | ApiAppointment, existing: Appointment | undefined): Appointment {
  const { date, slot } = facilityTime(a.startAt)
  const provider = getState().providers.find((p) => p.providerId === a.provider.id)
  // The appointment's own type says whether it is a video visit (D134); the bookable list is only a
  // fallback, since it is not loaded on every screen (Vimal's audit, 8017699378: video follow-ups read "In person").
  const tele = a.appointmentType.telehealth ?? bookableTypes.find((t) => t.id === a.appointmentType.id)?.telehealth ?? false
  const cancellation = 'cancellation' in a ? a.cancellation : undefined
  return {
    appointmentId: a.id,
    patientId: a.patient.id,
    providerId: a.provider.id,
    department: provider?.department ?? 'General Medicine',
    date,
    slot,
    status: STATUS_FROM_API[a.status] ?? 'Confirmed',
    // The visit and token are Care Entry's own (written by its check-in), so a refresh keeps them.
    visitId: existing?.visitId ?? null,
    reason: a.reasonForVisit ?? null,
    mode: tele ? 'Teleconsult' : 'In person',
    createdAt: existing?.createdAt ?? ('createdAt' in a ? Date.parse(a.createdAt) : Date.now()),
    cancelledAt: cancellation ? Date.parse(cancellation.cancelledAt) : null,
    cancelledBy: cancellation ? 'Patient' : null,
    cancelReason: cancellation?.reasonText ?? null,
    reschedules: existing?.reschedules ?? [],
    ...(a.visitStatus ? { serverVisitStatus: a.visitStatus } : {}),
    // A single appointment doesn't say it, so the list's answer stays until the next list read.
    noteSigned: 'noteSigned' in a ? a.noteSigned : existing?.noteSigned,
    ...('encounterId' in a && a.encounterId ? { serverEncounterId: a.encounterId } : { serverEncounterId: existing?.serverEncounterId }),
  }
}

function reconcileAppointments(items: (AppointmentSummary | ApiAppointment)[]): Appointment[] {
  const byId = new Map(getState().appointments.map((a) => [a.appointmentId, a]))
  const mapped = items.map((a) => fromAppointment(a, byId.get(a.id)))
  if (mapped.length === 0) return mapped
  setState((state) => {
    const next = new Map(state.appointments.map((a) => [a.appointmentId, a]))
    for (const a of mapped) next.set(a.appointmentId, a)
    return { ...state, appointments: [...next.values()] }
  })
  return mapped
}

/** Loaded once and shared by every caller (a failure is forgotten, so the next call tries again). */
function loadBookable(): Promise<Bookable> {
  bookable ??= fetchBookable().catch((err: unknown) => {
    bookable = null
    throw err
  })
  return bookable
}

async function fetchBookable(): Promise<Bookable> {
  const facilities = await apiListBookableFacilities({ limit: 100 })
  const facility = facilities.status === 200 ? facilities.data.items[0] : undefined
  if (!facility) throw new Error('No facility can be booked.')
  const [providers, types] = await Promise.all([apiListBookableProviders({ facilityId: facility.id, limit: 100 }), apiListBookableAppointmentTypes({ limit: 100 })])
  const typeItems = types.status === 200 ? types.data.items : []
  bookableTypes = typeItems
  // With the real server, the clinic's clock is the facility's (D40): today and every time follow it.
  if (REAL_API) {
    setClinicTimeZone(facility.timeZone)
    setState((state) => ({ ...state, today: todayKey() }))
  }
  const slotMinutes = typeItems.find((t) => !t.telehealth)?.defaultDurationMinutes ?? 15
  const incoming = providers.status === 200 ? providers.data.items.map((p) => fromProvider(p, typeItems, slotMinutes)) : []
  setState((state) => {
    const byId = new Map(state.providers.map((p) => [p.providerId, p]))
    for (const p of incoming) byId.set(p.providerId, p)
    return {
      ...state,
      providers: [...byId.values()],
      serverSlots: { ...state.serverSlots, ...Object.fromEntries(incoming.map((p) => [p.providerId, state.serverSlots?.[p.providerId] ?? {}])) },
    }
  })
  return { facility, types: typeItems }
}

/** The clinic: its facility and time zone (and, through them, today). main.tsx waits for it with
 *  SHRI_API=real, so no screen draws a day in the browser's time zone first. */
export function loadClinic(): Promise<void> {
  return loadBookable().then(() => undefined)
}

// Live updates: the event stream (GET /events/stream, streamEvents), one per tab, opened the first
// time today's bookings are read with SHRI_API=real. A check-in, a visit-status change or an
// encounter-status change, a booking, cancellation, reschedule or check-out, or a new or changed
// patient reads today's bookings again; the screens' 15 s refresh stays as the fallback. Events
// carry IDs and statuses only (core/events.py), and nothing from them is shown.
export const LIVE_TYPES = [
  'appointment.checked-in',
  'appointment.status-changed',
  'encounter.status-changed',
  'appointment.booked',
  'appointment.cancelled',
  'appointment.rescheduled',
  'appointment.checked-out',
  'patient.created',
  'patient.updated',
  'stream.reset',
]
let liveSource: EventSource | null = null

function listenLive(): void {
  if (liveSource || !REAL_API || typeof EventSource === 'undefined') return
  liveSource = new EventSource(`${API_BASE}/events/stream`)
  const reload = () => void loadAppointments(todayKey(), 1).catch(() => undefined)
  for (const type of LIVE_TYPES) liveSource.addEventListener(type, reload)
}

/** Another screen's listener on the same stream (the neuro checks worklist); returns its remover. */
export function onLiveEvents(types: readonly string[], listener: () => void): () => void {
  listenLive()
  const source = liveSource
  if (!source) return () => undefined
  for (const type of types) source.addEventListener(type, listener)
  return () => {
    for (const type of types) source.removeEventListener(type, listener)
  }
}

/** The facility's bookings from `from` for `days` days, with their patients' summaries. */
export async function loadAppointments(from: string, days: number): Promise<Appointment[]> {
  listenLive()
  const { facility } = await loadBookable()
  // The clinic's day turns over while a tab stays open: today follows the clinic's clock, so the
  // dashboard's lists move to the new day instead of filtering its bookings out.
  if (REAL_API && getState().today !== todayKey()) setState((state) => ({ ...state, today: todayKey() }))
  const items: AppointmentSummary[] = []
  let cursor: string | undefined
  do {
    const res = await apiListAppointments({ facilityId: facility.id, dateFrom: from, dateTo: addDaysToKey(from, days - 1), limit: 100, ...(cursor ? { cursor } : {}) })
    if (res.status !== 200) break
    items.push(...res.data.items)
    cursor = res.data.nextCursor
  } while (cursor && items.length < 1000)
  // The booking carries the patient's name only; the summaries add the MRN, age and sex (D54).
  const known = new Set(getState().patients.map((p) => p.patientId))
  const missing = [...new Set(items.map((a) => a.patient.id))].filter((id) => !known.has(id))
  for (let i = 0; i < missing.length; i += 50) await loadCandidates(missing.slice(i, i + 50))
  return reconcileAppointments(items)
}

/** The doctors, their free times for `days` days from `from`, and the bookings in that range. */
export async function loadSchedule(from: string, days: number): Promise<void> {
  const { facility } = await loadBookable()
  const dates = Array.from({ length: days }, (_, i) => addDaysToKey(from, i))
  const perDay = await Promise.all(
    dates.map(async (date) => {
      const res = await apiListSlots({ date, facilityId: facility.id, limit: 100 })
      return res.status === 200 ? res.data.items : []
    }),
  )
  const slots: Record<string, Record<string, string[]>> = {}
  for (const slot of perDay.flat()) {
    const { date, slot: label } = facilityTime(slot.startAt)
    const byDate = (slots[slot.providerId] ??= {})
    ;(byDate[date] ??= []).push(label)
    startAtBySlot.set(`${slot.providerId}|${date}|${label}`, slot.startAt)
  }
  setState((state) => {
    const serverSlots = { ...state.serverSlots }
    for (const providerId of Object.keys(serverSlots)) {
      serverSlots[providerId] = { ...serverSlots[providerId] }
      for (const date of dates) serverSlots[providerId]![date] = slots[providerId]?.[date] ?? []
    }
    return { ...state, serverSlots }
  })
  await loadAppointments(from, days)
}

/** Is this one of the server's doctors (booked through the API)? */
export function isServerProvider(providerId: string): boolean {
  return Boolean(getState().serverSlots?.[providerId])
}

export interface BookOnServerInput {
  patientId: string
  providerId: string
  date: string
  slot: string
  mode: ConsultMode
  reason?: string
  /** The visit type the desk chose (M10); without one, the mode's first type. */
  appointmentTypeId?: string
  /** The revisit, booked from check-out: the visit whose follow-up it answers. */
  followUpOfEncounterId?: string
}

/** Books on the server and puts the booking in the store. `key` is this attempt's Idempotency-Key. */
export async function bookOnServer(input: BookOnServerInput, key: string = newIdempotencyKey()): Promise<Appointment> {
  const { facility } = await loadBookable()
  const startAt = startAtBySlot.get(`${input.providerId}|${input.date}|${input.slot}`)
  if (!startAt) throw new Error('That time is no longer offered — choose another time.')
  const type = (input.appointmentTypeId ? bookableTypes.find((t) => t.id === input.appointmentTypeId) : undefined) ?? typeFor(input.mode)
  if (!type) throw new Error(`No appointment type allows ${input.mode === 'Teleconsult' ? 'a video visit' : 'an in-person visit'}.`)
  const res = await apiBookAppointment(
    {
      patientId: input.patientId,
      providerId: input.providerId,
      facilityId: facility.id,
      appointmentTypeId: type.id,
      startAt,
      ...(input.reason ? { reasonForVisit: input.reason } : {}),
      ...(input.followUpOfEncounterId ? { followUpOfEncounterId: input.followUpOfEncounterId } : {}),
    },
    { 'Idempotency-Key': key },
  )
  if (res.status !== 201) throw new Error('The booking did not complete')
  // The time is taken now: off the free list, onto the bookings.
  setState((state) => {
    const byDate = state.serverSlots?.[input.providerId]
    if (!byDate) return state
    return { ...state, serverSlots: { ...state.serverSlots, [input.providerId]: { ...byDate, [input.date]: (byDate[input.date] ?? []).filter((s) => s !== input.slot) } } }
  })
  return reconcileAppointments([res.data])[0]!
}

export interface RescheduleOnServerInput {
  providerId: string
  date: string
  slot: string
  mode: ConsultMode
  by: UnavailableParty
  note?: string
}

/**
 * Moves a server booking (POST /appointments/{id}/reschedule, D61): the old one is cancelled with
 * the reason (who can't make it: HL7 `pat` or `prov`, the note its text) and a new one is booked in
 * one transaction. Returns the new booking; both go into the store. `key` is this attempt's
 * Idempotency-Key.
 */
export async function rescheduleOnServer(appointmentId: string, input: RescheduleOnServerInput, key: string = newIdempotencyKey()): Promise<Appointment> {
  const { facility } = await loadBookable()
  const startAt = startAtBySlot.get(`${input.providerId}|${input.date}|${input.slot}`)
  if (!startAt) throw new Error('That time is no longer offered — choose another time.')
  const type = typeFor(input.mode)
  const res = await apiRescheduleAppointment(
    appointmentId,
    {
      startAt,
      providerId: input.providerId,
      facilityId: facility.id,
      ...(type ? { appointmentTypeId: type.id } : {}),
      reasonCode: input.by === 'Doctor' ? 'prov' : 'pat',
      ...(input.note?.trim() ? { reasonText: input.note.trim() } : {}),
    },
    { 'Idempotency-Key': key },
  )
  if (res.status !== 201) throw new Error('The booking was not moved')
  setState((state) => {
    const byDate = state.serverSlots?.[input.providerId]
    if (!byDate) return state
    return { ...state, serverSlots: { ...state.serverSlots, [input.providerId]: { ...byDate, [input.date]: (byDate[input.date] ?? []).filter((s) => s !== input.slot) } } }
  })
  // The old booking is now cancelled on the server: read it again so the store shows it so.
  const old = getState().appointments.find((a) => a.appointmentId === appointmentId)
  if (old) await loadAppointments(old.date, 1).catch(() => undefined)
  return reconcileAppointments([res.data])[0]!
}

/**
 * The patient's Visit History: every booking, newest first, from listPatientAppointments (#241,
 * #242: cursor-paged, no date cap, the same facility and restricted-chart rules), into the store.
 * Every page is read; a cursor that never ends stops after MAX_HISTORY_PAGES.
 */
const MAX_HISTORY_PAGES = 50

export async function loadPatientAppointments(patientId: string): Promise<Appointment[]> {
  await loadBookable()
  const items: AppointmentSummary[] = []
  let cursor: string | undefined
  for (let page = 0; page < MAX_HISTORY_PAGES; page += 1) {
    const res = await apiListPatientAppointments(patientId, { limit: 100, ...(cursor ? { cursor } : {}) })
    if (res.status !== 200) break
    items.push(...res.data.items)
    cursor = res.data.nextCursor ?? undefined
    if (!cursor) break
  }
  return reconcileAppointments(items)
}

/**
 * Recent patients (D65: reached through the schedule, never a list of everyone): the patients booked
 * at this facility in the last 31 days, today included, most recent first, up to 50, with their
 * summaries put in the store. listAppointments (one 31-day window, D62, every page) then
 * POST /patients/summaries. Returns their IDs in that order.
 */
export async function loadRecentPatients(): Promise<string[]> {
  const { facility } = await loadBookable()
  const to = todayKey()
  const items: AppointmentSummary[] = []
  let cursor: string | undefined
  do {
    const res = await apiListAppointments({ facilityId: facility.id, dateFrom: addDaysToKey(to, -30), dateTo: to, limit: 100, ...(cursor ? { cursor } : {}) })
    if (res.status !== 200) break
    items.push(...res.data.items)
    cursor = res.data.nextCursor ?? undefined
  } while (cursor && items.length < 500)
  const ids = [...new Set([...items].sort((a, b) => (a.startAt < b.startAt ? 1 : -1)).map((a) => a.patient.id))].slice(0, 50)
  await loadCandidates(ids)
  return ids
}

/**
 * Where a checked-in server booking is in the visit, from the server's visit status (not from a
 * queue token, which exists only for a check-in made on this page): checked in or arrived is
 * Waiting, roomed or with the provider is In consultation, checked out is Completed.
 */
export function serverQueueStatus(appointment: Appointment): QueueTokenStatus | null {
  if (appointment.status !== 'Checked-in') return null
  switch (appointment.serverVisitStatus) {
    case 'roomed':
    case 'with-provider':
      return 'In consultation'
    case 'checked-out':
      return 'Completed'
    default:
      return 'Waiting'
  }
}

/** Is this booking on the server (an opaque UUID, not one of Care Entry's own `apt-…` ids)? */
export function isServerAppointment(appointmentId: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(appointmentId)
}

/**
 * Checks in on the server, then updates the booking. Without `selfPay` the server uses the patient's
 * insurance and queues the eligibility check (D15; Vimal 8146184451); with no insurance on file it
 * answers 422 at `/selfPay` (see needsSelfPayChoice), and the desk then chooses self-pay.
 */
export async function checkInOnServer(appointmentId: string, key: string = newIdempotencyKey(), options: { selfPay?: boolean } = {}): Promise<void> {
  // Care Entry's check-in that follows takes only today's bookings: say so before the server is asked.
  const booked = getState().appointments.find((a) => a.appointmentId === appointmentId)
  if (booked && booked.date !== todayKey()) throw new Error(`This booking is for ${formatDateKey(booked.date)} — check the patient in on that day.`)
  await loadBookable()
  const res = await apiCheckInAppointment(appointmentId, { 'Idempotency-Key': key }, options.selfPay ? { selfPay: true } : {})
  if (res.status !== 200) throw new Error('The check-in did not complete')
  // Care Entry's own check-in (domain/actions) then adds the visit and the token, so the booking
  // goes back to Confirmed here for it to move on.
  reconcileAppointments([{ ...res.data.appointment, status: 'booked' }])
}

/** The server refused a check-in because the patient has no insurance on file: ask the desk "Self-pay?". */
export function needsSelfPayChoice(error: unknown): boolean {
  return error instanceof ApiError && error.status === 422 && (error.problem.errors ?? []).some((e) => e.pointer === '/selfPay')
}

/** One Idempotency-Key per action on a booking, kept while it is retried and dropped once it
 *  succeeds (#149: undoCheckIn and recordVisitStatus take one). */
const actionKeys = new Map<string, string>()
async function withActionKey<T>(action: string, call: (key: string) => Promise<T>): Promise<T> {
  const key = actionKeys.get(action) ?? newIdempotencyKey()
  actionKeys.set(action, key)
  const result = await call(key)
  actionKeys.delete(action)
  return result
}

/** Takes back a check-in on the server. The contract asks for a reason. */
export async function undoCheckInOnServer(appointmentId: string, reason: string): Promise<void> {
  const res = await withActionKey(`undo:${appointmentId}`, (key) => apiUndoCheckIn(appointmentId, { reason }, { 'Idempotency-Key': key }))
  if (res.status !== 200) throw new Error('The check-in could not be undone')
}

/** Marks a no-show on the server (`noshow` through the visit-status action); the store follows. */
export async function markNoShowOnServer(appointmentId: string): Promise<void> {
  const res = await withActionKey(`noshow:${appointmentId}`, (key) => apiRecordVisitStatus(appointmentId, { status: 'noshow' }, { 'Idempotency-Key': key }))
  if (res.status !== 200) throw new Error('The no-show could not be recorded')
}

/** Cancels on the server: who can't make it becomes the HL7 reason code (`pat` or `prov`), the note its text. */
export async function cancelOnServer(appointmentId: string, by: UnavailableParty, note: string): Promise<void> {
  await loadBookable()
  const res = await apiCancelAppointment(appointmentId, { reasonCode: by === 'Doctor' ? 'prov' : 'pat', ...(note.trim() ? { reasonText: note.trim() } : {}) })
  if (res.status !== 200) throw new Error('The booking could not be cancelled')
  reconcileAppointments([res.data])
}
