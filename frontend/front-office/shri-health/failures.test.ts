import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, keepsKey, problemMessage, timeRefused } from './client'
import { checkOut, DeskRefusal } from './checkout'
import { emptyRegistration, newSubmission, refusedFields, submitRegistration } from './registration'

// What the desk reads when a request is refused or fails, and whether the next try is a new request.
// Synthetic data only.

type Errors = Array<{ in: 'body' | 'path'; pointer?: string; name?: string; code: string }>
const failure = (status: number, code: string, errors?: Errors) => new ApiError({ type: 'about:blank', title: code, status, code, requestId: 'req-1', ...(errors ? { errors } : {}) }, new Headers(), status === 0)
const named = (pointer: string, code: string) => failure(422, 'validation-failed', [{ in: 'body', pointer, code }])

afterEach(() => vi.unstubAllGlobals())

describe('problemMessage', () => {
  it.each([
    [400, 'malformed-request'],
    [422, 'validation-failed'],
    [422, 'business-rule-violation'],
    [422, 'idempotency-key-reused'],
    [409, 'booking-conflict'],
    [409, 'invalid-state-transition'],
    [412, 'precondition-failed'],
    [401, 'session-expired'],
    [403, 'permission-denied'],
    [404, 'not-found'],
    [429, 'rate-limited'],
    [500, 'internal-error'],
    [503, 'service-unavailable'],
    [0, 'service-unavailable'],
  ])('%i %s: a reason and a next step, nothing about things that are not on the screen', (status, code) => {
    const text = problemMessage(failure(status, code))
    expect(text).toMatch(/try again|sign in again|choose another|reload|review the latest|ask your practice administrator/i)
    expect(text).not.toMatch(/highlighted|below/i)
  })

  it('names the fields the server refused', () => {
    expect(problemMessage(named('/phones/0/number', 'invalid-format'))).toBe('Phone number: This is not in the right format. Correct it and try again. (reference req-1)')
    expect(problemMessage(named('/address/postalCode', 'invalid-format'))).toMatch(/^ZIP code:/)
  })

  it('says a refused time is about the time', () => {
    const e = failure(422, 'business-rule-violation', [{ in: 'body', pointer: '/startAt', code: 'out-of-range' }])
    expect(timeRefused(e)).toBe(true)
    expect(problemMessage(e)).toMatch(/outside the doctor's hours or has passed\. Choose another time/)
  })
})

describe('keepsKey', () => {
  it('keeps the key only when the server may not have answered for good', () => {
    for (const e of [failure(0, 'service-unavailable'), failure(500, 'internal-error'), failure(429, 'rate-limited'), failure(409, 'idempotency-request-in-progress')]) expect(keepsKey(e)).toBe(true)
    for (const e of [failure(422, 'validation-failed'), failure(409, 'booking-conflict'), failure(403, 'permission-denied'), failure(404, 'not-found')]) expect(keepsKey(e)).toBe(false)
    expect(keepsKey(new Error('in words', { cause: failure(422, 'validation-failed') }))).toBe(false)
  })
})

/** Answers each call in turn, and keeps its Idempotency-Key. */
function serve(...answers: Array<[number, unknown]>) {
  const keys: Array<string | null> = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      if (String(url).includes('/auth/')) return Promise.resolve(new Response(JSON.stringify({ csrfToken: 't' }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      keys.push(new Headers(init?.headers).get('Idempotency-Key'))
      const [status, body] = answers.shift() ?? [500, {}]
      return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': status < 400 ? 'application/json' : 'application/problem+json' } }))
    }),
  )
  return keys
}
const refusal = (status: number, code: string, errors?: Errors) => [status, { type: 'about:blank', title: code, status, code, ...(errors ? { errors } : {}) }] as [number, unknown]

describe('registration', () => {
  it('sends a corrected form as a new request after a refusal, and the same one after no answer', async () => {
    const keys = serve(refusal(422, 'validation-failed', [{ in: 'body', pointer: '/phones/0/number', code: 'invalid-format' }]), refusal(500, 'internal-error'), refusal(500, 'internal-error'))
    const form = emptyRegistration()
    const first = await submitRegistration(form, newSubmission())
    if (first.kind !== 'failed') throw new Error(first.kind)
    expect(refusedFields(first.step, first.error)).toEqual([{ page: 0, field: 'basicInfo.phoneNo', message: 'Check the phone number' }])
    const second = await submitRegistration(form, first.submission)
    await submitRegistration(form, second.submission)
    expect(keys).toHaveLength(3)
    expect(keys[1]).not.toBe(keys[0])
    expect(keys[2]).toBe(keys[1])
  })

  it('points each step at its own controls', () => {
    expect(refusedFields('contact', named('/phones/0/number', 'invalid-format'))[0]?.field).toBe('basicInfo.relationPhoneno')
    expect(refusedFields('coverage', named('/memberId', 'too-long'))[0]).toMatchObject({ page: 1, field: 'choicesForm.policyNumber' })
    expect(refusedFields('patient', failure(500, 'internal-error'))).toEqual([])
  })
})

describe('check-out', () => {
  it('keeps the refusal it puts in words, so the next try can be a new request', async () => {
    serve(refusal(422, 'business-rule-violation', [{ in: 'body', pointer: '/followUp', code: 'required' }]))
    const e = await checkOut('a-1', 'p-1', '11111111-1111-4111-8111-111111111111').catch((x: unknown) => x)
    expect(e).toBeInstanceOf(DeskRefusal)
    expect(keepsKey(e)).toBe(false)
  })
})
