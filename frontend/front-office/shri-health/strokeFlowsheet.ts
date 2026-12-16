// SHRI_HEALTH data layer: the medical assistant's stroke flowsheet entry at rooming (W8, #85
// 7759991689 and 7760817064; contract #670). The visit comes from its appointment, as rooming's
// does; an assessment is saved with recordFlowsheetEntry, and the server marks an MA's entry
// "pending" until an RN, MD or APP verifies it. Scoring is shared with the doctors' portal
// (src/features/flowsheet/scoring.ts). Generated client only.
import { recordFlowsheetEntry } from '../../src/api/generated/endpoints/encounters/encounters'
import { getAppointment } from '../../src/api/generated/endpoints/scheduling/scheduling'
import type { FlowsheetEntry, FlowsheetItem } from '../../src/api/generated/model'
import { useSession } from '../../src/api/session'
import { totalOf, type Answer, type FlowsheetDefinition } from '../../src/features/flowsheet/scoring'

import { newIdempotencyKey, problemMessage } from './client'

/** Who may record here: the roles that room patients (MA and RN), as rooming. */
export function useMayRecordFlowsheet(): boolean {
  const { state } = useSession()
  return state.status === 'signed-in' && state.session.user.roles.some((r) => r === 'MA' || r === 'RN')
}

/** The visit to record against: its encounter, from the checked-in appointment. */
export async function loadFlowsheetVisit(appointmentId: string): Promise<{ encounterId: string }> {
  const appt = await getAppointment(appointmentId)
  if (appt.status !== 200) throw new Error('The visit could not be read.')
  const encounterId = appt.data.encounterId
  if (!encounterId) throw new Error('This visit is not checked in yet.')
  return { encounterId }
}

export type SaveResult = { ok: true; pending: boolean } | { ok: false; message: string }

/** Save the reviewed assessment: every item a score or a reason, at least one scored. */
export async function saveFlowsheetEntry(encounterId: string, def: FlowsheetDefinition, answers: Record<string, Answer>, idempotencyKey: string = newIdempotencyKey()): Promise<SaveResult> {
  const t = totalOf(def, answers)
  if (!t.allAnswered) return { ok: false, message: 'Score every item, or mark it not testable, with at least one scored, before saving.' }
  const items: FlowsheetItem[] = def.items.map((i) => ({ code: i.code, ...answers[i.code] }))
  try {
    const res = await recordFlowsheetEntry(encounterId, { flowsheet: def.kind, effectiveAt: new Date().toISOString(), total: t.total, items }, { 'Idempotency-Key': idempotencyKey })
    return { ok: true, pending: (res.data as FlowsheetEntry).verification === 'pending' }
  } catch (error) {
    return { ok: false, message: problemMessage(error) }
  }
}
