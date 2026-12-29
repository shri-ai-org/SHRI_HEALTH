// SHRI_HEALTH data layer: the neuro checks worklist (#635 section B item 3, D140; contract #758).
// One list for the whole desk: the open visits at the user's facilities with neuro checks ordered
// or a NIHSS or GCS in the last 12 hours, overdue first. The server leaves out charts the user may
// not open (D138 (4)) and audits every patient it lists. Generated client only.
import { useSyncExternalStore } from 'react'

import { listNeuroCheckWorklist } from '../../src/api/generated/endpoints/encounters/encounters'
import type { NeuroCheckWorklist, NeuroCheckWorklistItem } from '../../src/api/generated/model'
import { useSession } from '../../src/api/session'
import type { Tone } from '../src/utils/tone'

import { problemMessage, REAL_API } from './client'
import { onLiveEvents } from './scheduling'
import { strokeFlowsheetOn } from './strokeFlowsheet'

/** How often the list reads again while it's on screen, besides the events below. */
export const WORKLIST_REFRESH_MS = 30_000
/** Events that change the list: an entry, a verification, the checks ordered or stopped, a visit's
 *  step, check-out or close. Events carry IDs only; the list is read again. */
export const WORKLIST_EVENTS = [
  'flowsheet.entry-saved',
  'flowsheet.entry-verified',
  'flowsheet.updated',
  'encounter.status-changed',
  'encounter.closed',
  'encounter.entered-in-error',
  'appointment.checked-in',
  'appointment.status-changed',
  'appointment.checked-out',
  'stream.reset',
] as const
/** At most this many pages of 100 (a clinic day has far fewer open stroke visits). */
const MAX_PAGES = 5

/** Who sees the worklist: the roles that read vitals and do neuro checks, with the flowsheet on. */
export function useNeuroWorklistOn(): boolean {
  const { state } = useSession()
  return (
    REAL_API &&
    strokeFlowsheetOn() &&
    state.status === 'signed-in' &&
    state.session.user.roles.some((r) => r === 'MA' || r === 'RN' || r === 'MD' || r === 'APP')
  )
}

export async function loadNeuroWorklist(): Promise<NeuroCheckWorklist> {
  const items: NeuroCheckWorklistItem[] = []
  let cursor: string | undefined
  let serverTime = ''
  for (let page = 0; page < MAX_PAGES; page++) {
    const res = await listNeuroCheckWorklist({ limit: 100, ...(cursor ? { cursor } : {}) })
    if (res.status !== 200) throw new Error('The neuro checks could not be read.')
    const body = res.data as NeuroCheckWorklist
    items.push(...body.items)
    serverTime ||= body.serverTime
    cursor = body.nextCursor ?? undefined
    if (!cursor) break
  }
  return { items, serverTime }
}

export type WorklistState =
  | { status: 'loading' }
  | { status: 'ready'; list: NeuroCheckWorklist; readAt: number }
  | { status: 'failed'; message: string; list?: NeuroCheckWorklist }

// One shared reader: the Patients tab's count and the page read the same list, once per interval,
// and only while one of them is on screen.
let state: WorklistState = { status: 'loading' }
const listeners = new Set<() => void>()
let timer: ReturnType<typeof setInterval> | undefined
let stopEvents: (() => void) | undefined
let inFlight: Promise<void> | undefined

function publish(next: WorklistState) {
  state = next
  for (const l of listeners) l()
}

/** Read the list now (after a flowsheet entry, or Try again). */
export function refreshNeuroWorklist(): Promise<void> {
  inFlight ??= loadNeuroWorklist()
    .then((list) => publish({ status: 'ready', list, readAt: Date.now() }))
    .catch((e: unknown) => {
      const last = state.status === 'loading' ? undefined : state.list
      publish({ status: 'failed', message: problemMessage(e), ...(last ? { list: last } : {}) })
    })
    .finally(() => {
      inFlight = undefined
    })
  return inFlight
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (listeners.size === 1) {
    void refreshNeuroWorklist()
    timer = setInterval(() => void refreshNeuroWorklist(), WORKLIST_REFRESH_MS)
    stopEvents = onLiveEvents(WORKLIST_EVENTS, () => void refreshNeuroWorklist())
  }
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) {
      if (timer) clearInterval(timer)
      timer = undefined
      stopEvents?.()
      stopEvents = undefined
    }
  }
}

const noop = () => () => undefined
const idle: WorklistState = { status: 'loading' }

/** The shared list; reading starts with the first screen that uses it and stops with the last. */
export function useNeuroWorklist(on: boolean): WorklistState {
  return useSyncExternalStore(on ? subscribe : noop, () => (on ? state : idle))
}

/** For tests: forget the shared list. */
export function resetNeuroWorklist(): void {
  state = { status: 'loading' }
  inFlight = undefined
}

export const STATUS_LABEL: Record<NeuroCheckWorklistItem['status'], string> = {
  overdue: 'Overdue',
  late: 'Due now',
  waiting: 'Waiting',
  'not-ordered': 'No checks ordered',
  stopped: 'Stopped',
}

export const STATUS_TONE: Record<NeuroCheckWorklistItem['status'], Tone> = {
  overdue: 'critical',
  late: 'warning',
  waiting: 'stable',
  'not-ordered': 'neutral',
  stopped: 'neutral',
}

export const STEP_LABEL: Record<NeuroCheckWorklistItem['visitStep'], string> = {
  'checked-in': 'Checked in',
  roomed: 'Ready for clinician',
  'with-provider': 'With provider',
  'under-observation': 'Under observation',
}

/** "Every 15 min", or nothing when no checks are ordered. */
export function intervalText(item: NeuroCheckWorklistItem): string | undefined {
  return item.intervalMinutes ? `Every ${item.intervalMinutes} min` : undefined
}

/** How many to show on the tab: the visits whose check is due now or overdue. */
export function dueCount(list: NeuroCheckWorklist | undefined): number {
  return list ? list.items.filter((i) => i.status === 'overdue' || i.status === 'late').length : 0
}

/** A span of minutes as people say it: "12 min", "2 hr 5 min", "3 days 19 hr". */
function span(minutes: number): string {
  if (minutes < 60) return `${minutes} min`
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  if (days > 0) return `${days} ${days === 1 ? 'day' : 'days'}${hours ? ` ${hours} hr` : ''}`
  const rest = minutes % 60
  return `${hours} hr${rest ? ` ${rest} min` : ''}`
}

/** "in 8 min", "due now", "12 min late" or "3 days 19 hr late", against the server's clock. */
export function dueText(nextDueAt: string | undefined, serverNow: number): string | undefined {
  if (!nextDueAt) return undefined
  const minutes = Math.round((Date.parse(nextDueAt) - serverNow) / 60000)
  if (minutes > 0) return `in ${span(minutes)}`
  if (minutes === 0) return 'due now'
  return `${span(-minutes)} late`
}

/** The server's time now, from the time it gave with the list and when the list was read. */
export function serverNowOf(list: NeuroCheckWorklist, readAt: number, now: number): number {
  return Date.parse(list.serverTime) + (now - readAt)
}
