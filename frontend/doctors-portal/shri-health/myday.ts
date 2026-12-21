// SHRI_HEALTH data layer for My Day: the signed-in provider's own day and week (GET /me's
// practitionerId, #221). The day's bookings come from the status board and the appointment list
// (with each one's end, for the timeline), the open times from the slots; the week lists the
// provider's bookings per day. Each read runs when the screen opens.
import { useEffect, useState } from 'react'

import { getStatusBoard, listAppointments, listSlots } from '../../src/api/generated/endpoints/scheduling/scheduling'
import type { AppointmentSummary, Slot, StatusBoardItem } from '../../src/api/generated/model'

import { clinicDate, clinicNow } from './format'
import { onLiveChange, signedInUser, userFacility } from './opd'

export type Loaded<T> = { status: 'loading' } | { status: 'not-a-provider' } | { status: 'failed' } | { status: 'done'; value: T }

export interface ProviderDay {
  /** The day's bookings, by start time, without cancelled ones. */
  items: StatusBoardItem[]
  /** The day's open times, past ones included (the timeline draws them as gone). */
  slots: Slot[]
  /** The day's bookings as the appointment list has them (with their end), for the timeline. */
  appointments: AppointmentSummary[]
}

/** YYYY-MM-DD of a clinic-time Date. */
export const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

const REFRESH_MS = 30_000

// Reads when the screen opens, again on every live event (a booking, a check-in, a status change;
// onLiveChange) and every 30 s as the fallback while the tab is visible. A re-read keeps the last value on screen, with no
// flash back to loading, and a failed re-read keeps it too; only a failed first read shows failed.
function useLoaded<T>(key: string, load: (facilityId: string, providerId: string) => Promise<T>): Loaded<T> {
  const [state, setState] = useState<{ key: string; loaded: Loaded<T> }>({ key, loaded: { status: 'loading' } })
  useEffect(() => {
    let current = true
    const settle = (loaded: Loaded<T>) => {
      if (!current) return
      setState((prev) => (loaded.status === 'failed' && prev.key === key && prev.loaded.status === 'done' ? prev : { key, loaded }))
    }
    const read = () =>
      userFacility()
        .then(async (facility) => {
          const providerId = signedInUser()?.practitionerId
          if (!facility || !providerId) return settle({ status: 'not-a-provider' })
          settle({ status: 'done', value: await load(facility.id, providerId) })
        })
        .catch(() => settle({ status: 'failed' }))
    // One read at a time: a request during a read is covered by that read (anything later, by the
    // next event or the 30 s fallback). While the tab is hidden, live events and the fallback rest;
    // showing the tab again reads once.
    let reading = false
    const refresh = () => {
      if (!current || document.hidden || reading) return
      reading = true
      void read().finally(() => {
        reading = false
      })
    }
    refresh()
    const stop = onLiveChange(refresh)
    const timer = setInterval(refresh, REFRESH_MS)
    const onVisible = () => refresh()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      current = false
      stop()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
    // `load` is a fresh closure every render; the key names what it reads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return state.key === key ? state.loaded : { status: 'loading' }
}

/**
 * The provider's patients on the day, as "Today's schedule" lists them and the "Patients Today"
 * card counts them (#635 0.5b: one definition for both): the status board's rows for the
 * provider (not cancelled); for a day with no board rows, the appointment list's bookings.
 */
export function dayPatients(day: ProviderDay): StatusBoardItem[] {
  return day.items.length > 0
    ? day.items
    : day.appointments.map((a) => ({ appointmentId: a.id, patient: a.patient, initials: '', provider: a.provider, startAt: a.startAt, status: a.status, visitStatus: a.visitStatus, appointmentType: a.appointmentType, reasonForVisit: a.reasonForVisit }))
}

/**
 * My Day's "Patients Today" card for a provider (#635 0.5b): their own patients, counted as
 * dayPatients lists them, how many are new, and the clinic's whole day beside it when it differs.
 */
export function ownPatientsToday(day: ProviderDay, clinic: number): { value: number; sub: string } {
  const mine = dayPatients(day)
  const fresh = mine.filter((i) => i.appointmentType?.code?.includes('NEW')).length
  return { value: mine.length, sub: `${fresh} new${clinic !== mine.length ? ` · ${clinic} in the clinic` : ''}` }
}

/** The provider's day: today unless `date` (YYYY-MM-DD, clinic time) names another. */
export function useProviderDay(date: string = isoDay(clinicNow())): Loaded<ProviderDay> {
  return useLoaded(`day:${date}`, async (facilityId, providerId) => {
    const [board, open, booked] = await Promise.all([
      getStatusBoard({ facilityId, date, view: 'staff', providerId, limit: 100 }),
      listSlots({ facilityId, date, providerId, limit: 100 }),
      listAppointments({ facilityId, providerId, dateFrom: date, dateTo: date, limit: 100 }),
    ])
    return {
      items: (board.data as { items: StatusBoardItem[] }).items.filter((i) => i.status !== 'cancelled').sort((a, b) => a.startAt.localeCompare(b.startAt)),
      slots: (open.data as { items: Slot[] }).items,
      appointments: (booked.data as { items: AppointmentSummary[] }).items.filter((a) => a.status !== 'cancelled'),
    }
  })
}

/** The provider's bookings on each day of the week from `monday` (YYYY-MM-DD → bookings, by start time). */
export function useProviderWeek(monday: Date): Loaded<Map<string, AppointmentSummary[]>> {
  const from = isoDay(monday)
  const to = isoDay(new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + 6))
  return useLoaded(`week:${from}`, async (facilityId, providerId) => {
    const days = new Map<string, AppointmentSummary[]>()
    let cursor: string | undefined
    for (let page = 0; page < 20; page += 1) {
      const res = await listAppointments({ facilityId, providerId, dateFrom: from, dateTo: to, limit: 100, ...(cursor ? { cursor } : {}) })
      const data = res.data as { items: AppointmentSummary[]; nextCursor?: string | null }
      for (const a of data.items) {
        if (a.status === 'cancelled') continue
        const day = isoDay(clinicDate(a.startAt))
        days.set(day, [...(days.get(day) ?? []), a])
      }
      cursor = data.nextCursor ?? undefined
      if (!cursor) break
    }
    for (const list of days.values()) list.sort((a, b) => a.startAt.localeCompare(b.startAt))
    return days
  })
}
