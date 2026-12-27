// SHRI_HEALTH data layer: the medical assistant's stroke flowsheet entry at rooming (W8, #85
// 7759991689 and 7760817064; contract #670). The visit comes from its appointment, as rooming's
// does; an assessment is saved with recordFlowsheetEntry, and the server marks an MA's entry
// "pending" until an RN, MD or APP verifies it. Scoring is shared with the doctors' portal
// (src/features/flowsheet/scoring.ts). Generated client only.
import { getNeuroChecks, recordFlowsheetEntry } from '../../src/api/generated/endpoints/encounters/encounters'
import { getAppointment } from '../../src/api/generated/endpoints/scheduling/scheduling'
import type { FlowsheetEntry, FlowsheetItem, NeuroChecks } from '../../src/api/generated/model'
import { useSession } from '../../src/api/session'
import { totalOf, type Answer, type FlowsheetDefinition } from '../../src/features/flowsheet/scoring'

import { problemMessage } from './client'

/** The "Stroke flowsheet" action on the Outpatients list: behind VITE_FEATURE_STROKE_FLOWSHEET, off by default. */
export function strokeFlowsheetOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_STROKE_FLOWSHEET === 'on'
}

/** Who may record here: the roles that room patients (MA and RN), as rooming. */
export function useMayRecordFlowsheet(): boolean {
  const { state } = useSession()
  return state.status === 'signed-in' && state.session.user.roles.some((r) => r === 'MA' || r === 'RN')
}

/**
 * The visit to record against: its encounter, from the checked-in appointment, and how far this
 * device's clock is from the server's (from the neuro checks, as the doctor's timer), so the
 * assessment's time is the server's.
 */
export async function loadFlowsheetVisit(appointmentId: string): Promise<{ encounterId: string; skewMs: number }> {
  const appt = await getAppointment(appointmentId)
  if (appt.status !== 200) throw new Error('The visit could not be read.')
  const encounterId = appt.data.encounterId
  if (!encounterId) throw new Error('This visit is not checked in yet.')
  return loadFlowsheetVisitOf(encounterId)
}

/** The same, straight from the visit: the neuro checks worklist has no appointment for a visit
 *  under observation (#758). */
export async function loadFlowsheetVisitOf(encounterId: string): Promise<{ encounterId: string; skewMs: number }> {
  const checks = (await getNeuroChecks(encounterId)).data as NeuroChecks
  return { encounterId, skewMs: Date.parse(checks.serverTime) - Date.now() }
}

export type SaveResult = { ok: true; pending: boolean } | { ok: false; message: string }

/**
 * Save the reviewed assessment: every item a score or a reason, at least one scored. The key and
 * the time are the review's own, fixed when it opened, so a retry after a lost answer sends exactly
 * the same request (#674, 7766173189).
 */
export async function saveFlowsheetEntry(encounterId: string, def: FlowsheetDefinition, answers: Record<string, Answer>, idempotencyKey: string, at: Date): Promise<SaveResult> {
  const t = totalOf(def, answers)
  if (!t.allAnswered) return { ok: false, message: 'Score every item, or mark it not testable, with at least one scored, before saving.' }
  const items: FlowsheetItem[] = def.items.map((i) => ({ code: i.code, ...answers[i.code] }))
  try {
    const res = await recordFlowsheetEntry(encounterId, { flowsheet: def.kind, effectiveAt: at.toISOString(), total: t.total, items }, { 'Idempotency-Key': idempotencyKey })
    return { ok: true, pending: (res.data as FlowsheetEntry).verification === 'pending' }
  } catch (error) {
    return { ok: false, message: problemMessage(error) }
  }
}
