// SHRI_HEALTH data layer: signing a refill draft from the Refill requests screen's "Draft, not
// signed" panel (Thulasi on #85, 3 Dec: a renewal draft with no visit is signed like any draft, MD and
// APP only, with the same safety checks). Generated client only: getPrescription (with its ETag),
// updatePrescription (the pharmacy), checkPrescriptionSafety, overrideAlert and
// signAndSendPrescription (If-Match and Idempotency-Key). The server signs only a version whose
// safety check has run, whose high alerts are overridden, and that names a pharmacy.
import { ApiError, etagOf, ifMatch, newIdempotencyKey } from '../../src/api/client'
import { checkPrescriptionSafety, getPrescription, overrideAlert, signAndSendPrescription, updatePrescription } from '../../src/api/generated/endpoints/medications/medications'
import type { Prescription, SafetyAlert } from '../../src/api/generated/model'

/** The draft as last read, with the ETag the next change sends back. */
export interface SignableDraft {
  rx: Prescription & { safetyCheckedAt?: string }
  etag: string
}

/** A refusal, one per answer the panel says in its own words. */
export type SignProblem =
  | { kind: 'restricted' } // 403 break-glass-required
  | { kind: 'forbidden' } // 403 permission-denied: the Sign flow is hidden
  | { kind: 'not-draft' } // 409
  | { kind: 'changed' } // 412, 428: read again
  | { kind: 'rules'; reasons: string[] } // 422: what to fix first
  | { kind: 'rate-limited' } // 429
  | { kind: 'error' }

const RULE_WORDS: Record<string, string> = {
  '/dosageText': 'Add directions before signing.',
  '/quantity': 'Add a quantity before signing.',
  '/pharmacyId': 'Choose a pharmacy before signing.',
}

/** A refusal in plain words. 422 lists each rule the draft breaks, from the problem's pointers. */
export function signProblem(err: unknown): SignProblem {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  switch (err.status) {
    case 403:
      return err.problem.code === 'break-glass-required' ? { kind: 'restricted' } : { kind: 'forbidden' }
    case 409:
      return { kind: 'not-draft' }
    case 412:
    case 428:
      return { kind: 'changed' }
    case 422: {
      const reasons = (err.problem.errors ?? []).map((e) => {
        if (e.code === 'safety-check-stale') return 'Run the safety check again: the draft changed since it was last checked.'
        if (e.code === 'override-required') return 'A high alert needs an override with a reason.'
        return RULE_WORDS[e.pointer ?? ''] ?? 'Something on the draft needs fixing before it can be signed.'
      })
      return { kind: 'rules', reasons: reasons.length ? [...new Set(reasons)] : ['The draft can’t be signed yet.'] }
    }
    case 429:
      return { kind: 'rate-limited' }
    default:
      return { kind: 'error' }
  }
}

export const PROBLEM_TEXT: Record<Exclude<SignProblem['kind'], 'rules'>, string> = {
  restricted: 'Restricted chart. Open it through break-glass on the record before signing.',
  forbidden: 'Your role can’t sign prescriptions.',
  'not-draft': 'This draft was already signed or withdrawn. The panel has been updated.',
  changed: 'Someone changed this draft. It has been read again; check it and try again.',
  'rate-limited': 'Too many actions just now. Wait a minute, then try again.',
  error: 'That didn’t go through. Check your connection, then try again.',
}

/** The high alerts still waiting for an override. */
export const alertsToOverride = (alerts: SafetyAlert[]): SafetyAlert[] => alerts.filter((a) => a.severity === 'high' && a.overrideRequired && !a.override)

/** What still stands between the draft and Sign, in the order the doctor fixes it. */
export function blockers(d: SignableDraft): string[] {
  const out: string[] = []
  if (!d.rx.dosageText?.trim()) out.push(RULE_WORDS['/dosageText'])
  if (!d.rx.quantity) out.push(RULE_WORDS['/quantity'])
  if (!d.rx.pharmacyId) out.push(RULE_WORDS['/pharmacyId'])
  if (!d.rx.safetyCheckedAt) out.push('Run the safety check on this version of the draft.')
  else if (alertsToOverride(d.rx.alerts).length > 0) out.push('Override each high alert with a reason.')
  return out
}

type Result<T> = { ok: true; value: T } | { ok: false; problem: SignProblem }

async function attempt<T>(run: () => Promise<T>): Promise<Result<T>> {
  try {
    return { ok: true, value: await run() }
  } catch (err) {
    return { ok: false, problem: signProblem(err) }
  }
}

/** The draft and its ETag. */
export function readSignable(id: string): Promise<Result<SignableDraft>> {
  return attempt(async () => {
    const res = await getPrescription(id)
    return { rx: res.data as SignableDraft['rx'], etag: etagOf(res) ?? '' }
  })
}

/** Names the pharmacy on this version; the safety check then has to run again. */
export function choosePharmacy(d: SignableDraft, pharmacyId: string): Promise<Result<unknown>> {
  return attempt(() => updatePrescription(d.rx.id, { pharmacyId }, ifMatch(d.etag)))
}

export function runSafetyCheck(id: string): Promise<Result<unknown>> {
  return attempt(() => checkPrescriptionSafety(id))
}

export function overrideHighAlert(alertId: string, reason: string): Promise<Result<unknown>> {
  return attempt(() => overrideAlert(alertId, { reason }))
}

/** Signs exactly the version read, once per press (a retry reuses the key). */
export function signDraft(d: SignableDraft, idempotencyKey: string = newIdempotencyKey()): Promise<Result<unknown>> {
  return attempt(() => signAndSendPrescription(d.rx.id, { ...ifMatch(d.etag), 'Idempotency-Key': idempotencyKey }))
}
