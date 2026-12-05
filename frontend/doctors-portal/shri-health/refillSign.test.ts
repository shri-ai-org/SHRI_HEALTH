import { describe, expect, it } from 'vitest'

import { ApiError } from '../../src/api/client'
import { alertsToOverride, blockers, signProblem, type SignableDraft } from './refillSign'

// The refill draft's sign flow: what still blocks Sign, and each refusal in plain words. Synthetic.

const problem = (status: number, code: string, extra: object = {}) => new ApiError({ type: 'about:blank', title: code, status, code, ...extra } as never, new Headers())
const HIGH = { id: 'a1', kind: 'allergy', severity: 'high', message: 'Allergy to a related drug.', overrideRequired: true } as const
const draft = (rx: object): SignableDraft => ({ etag: '"3"', rx: { id: 'rx1', alerts: [], dosageText: '1 tablet daily', quantity: { value: 30 }, pharmacyId: 'ph1', ...rx } as never })

describe('blockers', () => {
  it('lists what is missing, in order, and nothing once ready', () => {
    expect(blockers(draft({ dosageText: '', quantity: undefined, pharmacyId: undefined }))).toEqual([
      'Add directions before signing.', 'Add a quantity before signing.', 'Choose a pharmacy before signing.', 'Run the safety check on this version of the draft.',
    ])
    expect(blockers(draft({ safetyCheckedAt: '2026-12-03T06:00:00Z', alerts: [HIGH] }))).toEqual(['Override each high alert with a reason.'])
    expect(blockers(draft({ safetyCheckedAt: '2026-12-03T06:00:00Z', alerts: [{ ...HIGH, override: { reason: 'x' } }] }))).toEqual([])
  })
  it('only an unoverridden high alert needs an override', () => {
    expect(alertsToOverride([HIGH, { ...HIGH, id: 'a2', severity: 'warning' }, { ...HIGH, id: 'a3', override: { reason: 'r' } }] as never).map((a) => a.id)).toEqual(['a1'])
  })
})

describe('signProblem', () => {
  it('tells a restricted chart from a role that may not sign', () => {
    expect(signProblem(problem(403, 'break-glass-required'))).toEqual({ kind: 'restricted' })
    expect(signProblem(problem(403, 'permission-denied'))).toEqual({ kind: 'forbidden' })
  })
  it('says each 422 rule in words, and maps 409, 412, 428 and 429', () => {
    expect(signProblem(problem(422, 'business-rule-violation', { errors: [
      { pointer: '/alerts', code: 'safety-check-stale' }, { pointer: '/pharmacyId', code: 'required' }, { pointer: '/alerts/0', code: 'override-required' },
    ] }))).toEqual({ kind: 'rules', reasons: [
      'Run the safety check again: the draft changed since it was last checked.', 'Choose a pharmacy before signing.', 'A high alert needs an override with a reason.',
    ] })
    expect(signProblem(problem(409, 'invalid-state-transition'))).toEqual({ kind: 'not-draft' })
    expect(signProblem(problem(412, 'precondition-failed'))).toEqual({ kind: 'changed' })
    expect(signProblem(problem(428, 'precondition-required'))).toEqual({ kind: 'changed' })
    expect(signProblem(problem(429, 'rate-limited'))).toEqual({ kind: 'rate-limited' })
    expect(signProblem(new Error('offline'))).toEqual({ kind: 'error' })
  })
})
