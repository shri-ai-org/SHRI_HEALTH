/**
 * #606, "Sent referrals", behind VITE_FEATURE_REFERRALS_API (Vimal, #85 7948480538; provisional):
 * the practice's outgoing referrals on the real API (listReferrals), patient names from ONE batched
 * summary read per page (getPatientSummaries, D54: at most 50 IDs), and the status moves
 * sent → scheduled → completed, or cancelled with a required note (updateReferralStatus, If-Match
 * with the referral's `version`). The incoming triage queue stays the sample page: no contract yet.
 */
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { createReferral, listReferrals, updateReferralStatus } from '../../src/api/generated/endpoints/orders/orders'
import { getPatientSummaries } from '../../src/api/generated/endpoints/patients/patients'
import type { PatientSummaryList, Referral, ReferralCreate, ReferralList, ReferralStatus, ReferralStatusUpdateStatus } from '../../src/api/generated/model'

/** Off unless the build sets VITE_FEATURE_REFERRALS_API=on. */
export function referralsApiOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_REFERRALS_API === 'on'
}

export interface SentReferralsPage {
  items: Referral[]
  /** Patient name by ID; a patient the summaries didn't return has none. */
  names: Record<string, string>
  nextCursor: string | null
}

/** One page of sent referrals, newest first as the server lists them, with their patients' names. */
export async function loadSentReferrals(status: ReferralStatus | undefined, cursor?: string): Promise<SentReferralsPage> {
  const list = (await listReferrals({ limit: 50, ...(status ? { status } : {}), ...(cursor ? { cursor } : {}) })).data as ReferralList
  const ids = [...new Set(list.items.map((r) => r.patientId))]
  const names: Record<string, string> = {}
  if (ids.length > 0) {
    const res = await getPatientSummaries({ patientIds: ids })
    for (const s of (res.data as PatientSummaryList).items) names[s.id] = [...(s.name.given ?? []), s.name.family].join(' ')
  }
  return { items: list.items, names, nextCursor: list.nextCursor ?? null }
}

/** The status moves a referral allows (the contract's rule; anything else is 409). */
export function nextStatuses(status: ReferralStatus): ReferralStatusUpdateStatus[] {
  if (status === 'sent') return ['scheduled', 'cancelled']
  if (status === 'scheduled') return ['completed', 'cancelled']
  return []
}

export async function moveReferral(r: Referral, status: ReferralStatusUpdateStatus, note?: string): Promise<Referral> {
  const res = await updateReferralStatus(r.id, { status, ...(note ? { note } : {}) }, { 'Idempotency-Key': newIdempotencyKey(), 'If-Match': r.version })
  return res.data as Referral
}

/** The referrals made in this visit, newest first. */
export async function visitReferrals(patientId: string, encounterId: string): Promise<Referral[]> {
  const found: Referral[] = []
  let cursor: string | undefined
  for (let page = 0; page < 20; page++) {
    const list = (await listReferrals({ patientId, limit: 100, ...(cursor ? { cursor } : {}) })).data as ReferralList
    found.push(...list.items.filter((r) => r.encounterId === encounterId))
    if (!list.nextCursor) break
    cursor = list.nextCursor
  }
  return found
}

/** Signs and sends a referral in one step (the contract has no draft of one). The same key on a retry of the same body. */
export async function sendReferral(body: ReferralCreate, idempotencyKey: string): Promise<Referral> {
  return (await createReferral(body, { 'Idempotency-Key': idempotencyKey })).data as Referral
}

/** What the page says when a call fails. */
export function referralProblem(e: unknown): string {
  if (e instanceof ApiError && e.status === 403) return 'Not available for your role.'
  if (e instanceof ApiError && (e.status === 409 || e.status === 412)) return 'Someone else changed this referral. The list has been refreshed.'
  return "That didn't work. Check the connection and try again."
}
