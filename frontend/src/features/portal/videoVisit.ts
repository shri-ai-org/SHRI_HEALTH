/**
 * The patient's video visit (#635 Stage 4, D134; Vimal 7887030636): when "Join video visit" opens,
 * what each refusal of `joinMyVideoVisit` means for the screen, and how often the waiting room
 * asks again. Pure rules; the screens and the API call use them.
 */
import { ApiError } from '../../api/client'
import type { PortalAppointment } from '../../api/generated/model'
import { toProblem } from './api/useResource'

/** The button opens 10 minutes before the start time. */
export const OPENS_BEFORE_MS = 10 * 60_000
/** The waiting room asks every 10 seconds; the server allows 10 joins a minute. */
export const POLL_MS = 10_000

export type JoinWindow = { open: false; opensAt: Date } | { open: true }

export function joinWindow(startAt: string, now: Date): JoinWindow {
  const opensAt = new Date(new Date(startAt).getTime() - OPENS_BEFORE_MS)
  return now.getTime() >= opensAt.getTime() ? { open: true } : { open: false, opensAt }
}

/**
 * A video visit the patient can still join: booked, or checked in because the clinician pressed
 * "Start consultation" (Vimal 8022688179), until 60 minutes after its end. Other statuses and
 * in-person visits never.
 */
export function isJoinableVideoVisit(a: Pick<PortalAppointment, 'telehealth' | 'status'> & Partial<Pick<PortalAppointment, 'endAt'>>, now: Date = new Date()): boolean {
  return a.telehealth === true && (a.status === 'booked' || a.status === 'checked-in') && !joinClosed(a, now)
}

/** Joining stops 60 minutes after the visit's end, as the server's list does (Vimal 8109903697). */
export const CLOSES_AFTER_MS = 60 * 60_000

/** True once the visit ended more than 60 minutes ago, booked or checked in alike. */
export function joinClosed(a: Partial<Pick<PortalAppointment, 'endAt'>>, now: Date): boolean {
  return a.endAt !== undefined && now.getTime() > new Date(a.endAt).getTime() + CLOSES_AFTER_MS
}

/** A checked-in video visit opens at once, whatever the start time; a booked one as joinWindow. Both close as joinClosed. */
export function videoJoinWindow(a: Pick<PortalAppointment, 'status' | 'startAt'>, now: Date): JoinWindow {
  return a.status === 'checked-in' ? { open: true } : joinWindow(a.startAt, now)
}

/** What a refused join means for the patient's screen. */
export type JoinRefusal =
  | { kind: 'waiting' } // the clinician hasn't started the visit: stay in the waiting room
  | { kind: 'consent' } // telehealth consent isn't on file: the clinician asks for it, so keep waiting
  | { kind: 'slow-down'; retryInMs: number } // too many joins: wait as the server says
  | { kind: 'signed-out' } // the portal session ended
  | { kind: 'not-found' } // no such video visit for this patient
  | { kind: 'offline'; retryInMs: number } // the request never reached the server
  | { kind: 'not-allowed' } // the account may not join
  | { kind: 'failed' }

export function joinRefusal(error: unknown, now: number = Date.now()): JoinRefusal {
  if (error instanceof ApiError && error.networkError) return { kind: 'offline', retryInMs: POLL_MS }
  const p = toProblem(error)
  if (p.status === 0) return { kind: 'failed' }
  if (p.code === 'consent-required') return { kind: 'consent' }
  if (p.status === 409 && p.code === 'invalid-state-transition') return { kind: 'waiting' }
  if (p.status === 429) {
    const after = error instanceof ApiError ? error.retryAfterSeconds(now) : null
    return { kind: 'slow-down', retryInMs: Math.max(POLL_MS, (after ?? 0) * 1000) }
  }
  if (p.status === 401) return { kind: 'signed-out' }
  if (p.status === 404) return { kind: 'not-found' }
  if (p.status === 403 && p.code !== 'csrf-check-failed') return { kind: 'not-allowed' }
  return { kind: 'failed' }
}

/** Plain words for each refusal (U.S. English, patient-facing). */
export const REFUSAL_TEXT: Record<JoinRefusal['kind'], string> = {
  waiting: 'Your doctor will join shortly. You can stay on this page.',
  consent: 'Your doctor will ask you to agree to care by video when the visit starts. You can stay on this page.',
  'slow-down': 'Still connecting. We will try again in a moment.',
  'signed-out': 'You were signed out. Please sign in again to join your visit.',
  'not-found': 'We could not find this video visit. Please check your appointments.',
  offline: 'You seem to be offline. We will keep trying when you are back online.',
  failed: 'Something went wrong while joining. Try again, or call the clinic.',
  'not-allowed': "This visit can't be joined online with your account. Please call the clinic.",
}

/** Whether the waiting room keeps asking after this refusal, and after how long. */
export function nextAskInMs(refusal: JoinRefusal): number | null {
  switch (refusal.kind) {
    case 'waiting':
    case 'consent':
      return POLL_MS
    case 'slow-down':
    case 'offline':
      return refusal.retryInMs
    default:
      return null
  }
}
