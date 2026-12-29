/**
 * Therapy plans (#635 W10), behind VITE_FEATURE_THERAPY_PLAN on the visit page. A plan holds
 * repeating medicines or sessions, a start and an optional end, and a status: made as a draft in the
 * visit, then started, held (with a reason), resumed, completed or stopped (with a reason). Nothing is
 * deleted (D14). Medicine dose, route and frequency are typed only (D126); the title, note and session
 * description may be dictated. Generated client only; plan text is never logged.
 */
import { etagOf } from '../../src/api/client'
import {
  activateTherapyPlan,
  completeTherapyPlan,
  createTherapyPlan,
  getTherapyPlan,
  holdTherapyPlan,
  listTherapyPlans,
  revokeTherapyPlan,
} from '../../src/api/generated/endpoints/medications/medications'
import type { TherapyPlan, TherapyPlanActivity, TherapyPlanList, TherapyPlanRepeatUnit, TherapyPlanStatus } from '../../src/api/generated/model'
import { orderProblem, type OrderProblem } from './labOrders'
import { hasPermission } from './opd'

/** Off unless the build sets VITE_FEATURE_THERAPY_PLAN=on. */
export function therapyPlanOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_THERAPY_PLAN === 'on'
}

export interface TherapyRights {
  read: boolean
  create: boolean
  changeStatus: boolean
}
export function therapyRights(may: (permission: string) => boolean = hasPermission): TherapyRights {
  return { read: may('therapy-plans:read'), create: may('therapy-plans:create'), changeStatus: may('therapy-plans:change-status') }
}

export const MIN_TEXT = 3
export const MAX_TITLE = 200
export const MAX_NOTE = 1000
export const MAX_REASON = 500

/** Free text of 3 to `max` characters; null when fine. */
export function textProblem(v: string, max: number, empty: string | null): string | null {
  const t = v.trim()
  if (t.length === 0) return empty
  if (t.length < MIN_TEXT) return `At least ${MIN_TEXT} characters.`
  if (t.length > max) return `At most ${max} characters.`
  return null
}

export const STATUS_WORD: Record<TherapyPlanStatus, string> = {
  draft: 'Draft',
  active: 'Active',
  'on-hold': 'On hold',
  completed: 'Completed',
  revoked: 'Stopped',
  'entered-in-error': 'Entered in error',
}

/** One line per activity: "Methotrexate · 15 mg · oral · once weekly", "Physical therapy · 12 sessions · every 1 week". */
export function activityLine(a: TherapyPlanActivity): string {
  if (a.kind === 'medication') {
    const name = a.medication?.text ?? a.medication?.codings?.[0]?.display ?? 'Medicine'
    return [name, a.dose, a.route, a.frequency].filter(Boolean).join(' · ')
  }
  const every = a.repeatEvery ? `every ${a.repeatEvery.value} ${a.repeatEvery.unit}${a.repeatEvery.value === 1 ? '' : 's'}` : ''
  const count = a.sessionCount ? `${a.sessionCount} session${a.sessionCount === 1 ? '' : 's'}` : ''
  return [a.description ?? 'Session', count, every].filter(Boolean).join(' · ')
}

/** Open plans first (active, on hold, draft), newest start first; finished ones after. */
export function sortPlans(list: TherapyPlan[]): TherapyPlan[] {
  const rank = (p: TherapyPlan) => ({ active: 0, 'on-hold': 1, draft: 2 } as Record<string, number>)[p.status] ?? 3
  return [...list].sort((a, b) => rank(a) - rank(b) || b.start.localeCompare(a.start))
}

export type PatientPlans = { kind: 'ok'; items: TherapyPlan[] } | { kind: 'problem'; problem: OrderProblem }

/** The patient's plans (entered-in-error left out), every page. */
export async function loadPatientPlans(patientId: string): Promise<PatientPlans> {
  try {
    const items: TherapyPlan[] = []
    let cursor: string | undefined
    for (let page = 0; page < 10; page++) {
      const res = await listTherapyPlans(patientId, { limit: 100, ...(cursor ? { cursor } : {}) })
      const list = res.data as TherapyPlanList
      items.push(...list.items.filter((p) => p.status !== 'entered-in-error'))
      if (!list.nextCursor) break
      cursor = list.nextCursor
    }
    return { kind: 'ok', items: sortPlans(items) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** One activity row of the form, as typed. */
export interface ActivityDraft {
  kind: 'medication' | 'session'
  name: string
  dose: string
  route: string
  frequency: string
  description: string
  sessions: string
  every: string
  unit: TherapyPlanRepeatUnit
}
export function emptyActivity(kind: ActivityDraft['kind']): ActivityDraft {
  return { kind, name: '', dose: '', route: '', frequency: '', description: '', sessions: '', every: '1', unit: 'week' }
}

/** A whole number from 1 to `max` (the contract's limits: at most 365 sessions, repeat every at most 52). */
const upTo = (v: string, max: number) => /^\d{1,3}$/.test(v.trim()) && Number(v) > 0 && Number(v) <= max

export const MAX_SESSIONS = 365
export const MAX_EVERY = 52

/**
 * Whether the same Idempotency-Key may be sent again after this outcome. Core stores every 4xx answer
 * (except 429) and replays it for the same key, so after any other refusal the next try needs a new
 * key; only offline, a 5xx or 429 keeps it (Vimal's review of #862).
 */
export function keepsKey(problem: OrderProblem): boolean {
  return problem.kind === 'offline' || problem.kind === 'unavailable' || problem.kind === 'rate-limited'
}

/** What is wrong with one activity row; null when fine. */
export function activityProblem(a: ActivityDraft): string | null {
  if (a.kind === 'medication') return a.name.trim() ? null : 'Name the medicine.'
  if (!a.description.trim()) return 'Describe the session.'
  if (a.sessions.trim() && !upTo(a.sessions, MAX_SESSIONS)) return `Sessions must be a whole number from 1 to ${MAX_SESSIONS}.`
  if (!upTo(a.every, MAX_EVERY)) return `Repeat every must be a whole number from 1 to ${MAX_EVERY}.`
  return null
}

export function toActivity(a: ActivityDraft): TherapyPlanActivity {
  const t = (v: string) => v.trim()
  if (a.kind === 'medication') {
    return {
      kind: 'medication',
      medication: { text: t(a.name) },
      ...(t(a.dose) ? { dose: t(a.dose) } : {}),
      ...(t(a.route) ? { route: t(a.route) } : {}),
      ...(t(a.frequency) ? { frequency: t(a.frequency) } : {}),
    }
  }
  return {
    kind: 'session',
    description: t(a.description),
    ...(t(a.sessions) ? { sessionCount: Number(a.sessions) } : {}),
    repeatEvery: { value: Number(a.every), unit: a.unit },
  }
}

export interface PlanInput {
  patientId: string
  encounterId: string
  title: string
  start: string
  end: string
  note: string
  activities: ActivityDraft[]
}

/** What stops the plan from being saved; null when fine. */
export function planProblem(d: PlanInput): string | null {
  const title = textProblem(d.title, MAX_TITLE, 'Give the plan a title.')
  if (title) return title
  if (!d.start) return 'Choose the first day.'
  if (d.end && d.end < d.start) return 'The last day must be on or after the first day.'
  if (d.activities.length === 0) return 'Add at least one medicine or session.'
  for (const a of d.activities) {
    const p = activityProblem(a)
    if (p) return p
  }
  return textProblem(d.note, MAX_NOTE, null)
}

export type PlanOutcome = { kind: 'done'; plan: TherapyPlan } | { kind: 'problem'; problem: OrderProblem }

/** Saves the plan as a draft on this visit. */
export async function createPlan(d: PlanInput, idempotencyKey: string): Promise<PlanOutcome> {
  try {
    const note = d.note.trim()
    const res = await createTherapyPlan(
      d.patientId,
      {
        encounterId: d.encounterId,
        title: d.title.trim(),
        start: d.start,
        ...(d.end ? { end: d.end } : {}),
        ...(note ? { note } : {}),
        activities: d.activities.map(toActivity),
      },
      { 'Idempotency-Key': idempotencyKey },
    )
    return { kind: 'done', plan: res.data as TherapyPlan }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type PlanAction = 'start' | 'hold' | 'resume' | 'complete' | 'stop'

/** The actions a plan in this status offers. */
export function actionsFor(status: TherapyPlanStatus): PlanAction[] {
  if (status === 'draft') return ['start']
  if (status === 'active') return ['hold', 'complete', 'stop']
  if (status === 'on-hold') return ['resume', 'stop']
  return []
}

/** Holding and stopping need a reason; the others take an optional one. */
export function reasonRequired(action: PlanAction): boolean {
  return action === 'hold' || action === 'stop'
}

/** Reads the current version, then changes exactly it (If-Match). */
export async function changePlan(id: string, action: PlanAction, reason: string, idempotencyKey: string): Promise<PlanOutcome> {
  try {
    const cur = await getTherapyPlan(id)
    const etag = etagOf(cur)
    if (!etag) throw new Error('No ETag')
    const t = reason.trim()
    const body = t ? { reason: t } : {}
    const headers = { 'If-Match': etag, 'Idempotency-Key': idempotencyKey }
    const call = action === 'start' || action === 'resume' ? activateTherapyPlan : action === 'hold' ? holdTherapyPlan : action === 'complete' ? completeTherapyPlan : revokeTherapyPlan
    const res = await call(id, body, headers)
    return { kind: 'done', plan: res.data as TherapyPlan }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}
