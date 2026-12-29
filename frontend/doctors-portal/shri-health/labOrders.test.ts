import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { rememberSuggestedDraft, suggestedDraft, suggestedDraftIds, showOrdersLink, cancelReasonText, cancelSignedOrder, cancellable, draftBody, draftOrder, signOrder, labOrdersOn, loadVisitOrders, orderProblem, orderRights, problemText, readOrder, readVisit, searchLabTests, toView } from './labOrders'

// A visit's lab orders (#486's API): the flag, the rights, the list, one order with its version,
// and how each answer reads. Plain stand-ins for the generated client. Synthetic only.
const listCalls: unknown[] = []
let encounterAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 200, data: { id: 'enc1', patientId: 'p1' } })
let listAnswers: Array<() => Promise<unknown>> = []
let orderAnswer: () => Promise<unknown> = () => Promise.reject(new Error('unset'))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({ getEncounter: () => encounterAnswer() }))
vi.mock('../../src/api/generated/endpoints/orders/orders', () => ({
  listOrders: (params: unknown) => {
    listCalls.push(params)
    return (listAnswers.shift() ?? (() => Promise.resolve({ status: 200, data: { items: [] } })))()
  },
  getOrder: () => orderAnswer(),
  listOrderableTests: (params: unknown) => {
    searchCalls.push(params)
    return searchAnswer()
  },
  cancelOrder: (id: unknown, body: unknown, headers: unknown) => {
    cancelCalls.push([id, body, headers])
    return Promise.resolve({ status: 200, data: order({ status: 'revoked', trackingStatus: 'cancelled', cancelReason: (body as { reason: string }).reason }) })
  },
  signAndSendOrder: (id: unknown, headers: unknown) => {
    signCalls.push([id, headers])
    return signAnswer()
  },
  createOrder: (body: unknown, headers: unknown) => {
    createCalls.push([body, headers])
    return createAnswer()
  },
}))
const searchCalls: unknown[] = []
let searchAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 200, data: { items: [] } })
const createCalls: unknown[] = []
const signCalls: unknown[] = []
const cancelCalls: unknown[] = []
let signAnswer: () => Promise<unknown> = () => Promise.reject(new Error('unset'))
let createAnswer: () => Promise<unknown> = () => Promise.reject(new Error('unset'))

const problem = (status: number, code: string, extra: Record<string, unknown> = {}) =>
  new ApiError({ type: 'about:blank', title: code, status, code, ...extra } as never, new Headers())
const order = (over: Record<string, unknown> = {}) => ({
  id: 'o1',
  patientId: 'p1',
  encounterId: 'enc1',
  category: 'laboratory',
  code: { text: 'Lipid panel' },
  display: 'Lipid panel',
  priority: 'routine',
  status: 'draft',
  trackingStatus: 'draft',
  ...over,
})

beforeEach(() => {
  listCalls.length = 0
  listAnswers = []
  encounterAnswer = () => Promise.resolve({ status: 200, data: { id: 'enc1', patientId: 'p1' } })
})

describe('flag and rights', () => {
  it('is off unless VITE_FEATURE_LAB_ORDERS is on', () => {
    expect(labOrdersOn({})).toBe(false)
    expect(labOrdersOn({ VITE_FEATURE_LAB_ORDERS: 'true' })).toBe(false)
    expect(labOrdersOn({ VITE_FEATURE_LAB_ORDERS: 'on' })).toBe(true)
  })
  it("shows the visit's Orders link only with the flag on and orders:read", () => {
    expect(showOrdersLink(false, () => true)).toBe(false)
    expect(showOrdersLink(true, (p) => p === 'orders:read')).toBe(true)
    expect(showOrdersLink(true, () => false)).toBe(false)
  })
  it('follows the role: MD all, RN draft only, MA read only', () => {
    const md = new Set(['orders:create', 'orders:sign-and-send', 'orders:cancel'])
    expect(orderRights((p) => md.has(p))).toEqual({ draft: true, sign: true, cancel: true })
    expect(orderRights((p) => p === 'orders:create')).toEqual({ draft: true, sign: false, cancel: false })
    expect(orderRights(() => false)).toEqual({ draft: false, sign: false, cancel: false })
  })
})

describe('loadVisitOrders', () => {
  it("reads the visit's patient, then that visit's orders, every page", async () => {
    listAnswers = [
      () => Promise.resolve({ status: 200, data: { items: [order()], nextCursor: 'c2' } }),
      () => Promise.resolve({ status: 200, data: { items: [order({ id: 'o2', trackingStatus: 'sent', status: 'active' })] } }),
    ]
    const r = await loadVisitOrders('enc1')
    expect(r).toMatchObject({ kind: 'ok', patientId: 'p1' })
    expect(r.kind === 'ok' && r.orders.map((o) => o.id)).toEqual(['o1', 'o2'])
    expect(listCalls).toEqual([
      { patientId: 'p1', encounterId: 'enc1', limit: 100 },
      { patientId: 'p1', encounterId: 'enc1', limit: 100, cursor: 'c2' },
    ])
  })
  it('turns a refusal into a problem, never sample data', async () => {
    encounterAnswer = () => Promise.reject(problem(403, 'break-glass-required'))
    expect(await loadVisitOrders('enc1')).toEqual({ kind: 'problem', problem: { kind: 'restricted' } })
    expect(listCalls).toEqual([])
  })
})

describe('readOrder', () => {
  it('keeps the ETag as the version for the next change', async () => {
    orderAnswer = () => Promise.resolve({ status: 200, data: order(), headers: new Headers({ ETag: 'W/"3"' }) })
    expect(await readOrder('o1')).toMatchObject({ kind: 'ok', etag: 'W/"3"', order: { id: 'o1', tracking: 'draft' } })
  })
  it('refuses an order without a version', async () => {
    orderAnswer = () => Promise.resolve({ status: 200, data: order(), headers: new Headers() })
    expect(await readOrder('o1')).toEqual({ kind: 'problem', problem: { kind: 'error' } })
  })
})

describe('orderProblem', () => {
  it.each([
    [401, 'session-expired', 'session-expired'],
    [403, 'break-glass-required', 'restricted'],
    [403, 'permission-denied', 'forbidden'],
    [404, 'not-found', 'not-found'],
    [409, 'duplicate-order', 'duplicate'],
    [409, 'patient-merged', 'merged'],
    [409, 'idempotency-request-in-progress', 'in-progress'],
    [409, 'invalid-state-transition', 'not-a-draft'],
    [412, 'precondition-failed', 'stale'],
    [428, 'precondition-required', 'stale'],
    [422, 'business-rule-violation', 'visit-closed'],
    [422, 'validation-failed', 'invalid'],
    [422, 'idempotency-key-reused', 'invalid'],
    [429, 'rate-limited', 'rate-limited'],
    [500, 'internal-error', 'error'],
  ])('%i %s reads as %s', (status, code, kind) => {
    const p = orderProblem(problem(status, code))
    expect(p.kind).toBe(kind)
    expect(problemText(p)).toMatch(/\w/)
  })
  it('keeps the current state of an order that moved on', () => {
    expect(orderProblem(problem(409, 'invalid-state-transition', { currentState: 'active' }))).toEqual({ kind: 'not-a-draft', currentState: 'active' })
  })
  it('says a stale version means reload', () => {
    expect(problemText({ kind: 'stale' })).toMatch(/Reload/)
  })
})

describe('toView', () => {
  it("keeps the contract's fields and the orderer's name", () => {
    expect(toView(order({ orderedBy: { id: 'u1', displayName: 'Dr. Example' }, reason: 'Annual check' }) as never)).toMatchObject({
      display: 'Lipid panel',
      orderedBy: 'Dr. Example',
      reason: 'Annual check',
    })
  })
})

describe('drafting', () => {
  const input = { patientId: 'p1', encounterId: 'enc1', testId: 't1', priority: 'urgent' as const }
  it('searches the lab compendium only', async () => {
    searchAnswer = () => Promise.resolve({ status: 200, data: { items: [{ id: 't1', name: 'Lipid panel', providerName: 'Example Lab', requiresFasting: true, category: 'laboratory', code: {} }] } })
    expect(await searchLabTests('lipid')).toEqual({ kind: 'ok', tests: [{ id: 't1', name: 'Lipid panel', providerName: 'Example Lab', requiresFasting: true }] })
    expect(searchCalls.at(-1)).toEqual({ q: 'lipid', category: 'laboratory', limit: 25 })
  })
  it('leaves empty free text out of the body and trims the rest', () => {
    expect(draftBody({ ...input, reason: '  ', noteToPerformer: ' fasting since 8 ' })).toEqual({ ...input, noteToPerformer: 'fasting since 8' })
    expect(draftBody({ ...input, duplicateOverrideReason: 'Repeat after the new dose' })).toEqual({ ...input, duplicateOverrideReason: 'Repeat after the new dose' })
  })
  it('sends the Idempotency-Key it is given and returns the draft', async () => {
    createAnswer = () => Promise.resolve({ status: 201, data: order({ id: 'o9' }) })
    const out = await draftOrder(input, 'key-1')
    expect(out).toMatchObject({ kind: 'done', order: { id: 'o9', tracking: 'draft' } })
    expect(createCalls.at(-1)).toEqual([input, { 'Idempotency-Key': 'key-1' }])
  })
  it('reads a duplicate as such, and a closed visit as such', async () => {
    createAnswer = () => Promise.reject(problem(409, 'duplicate-order'))
    expect(await draftOrder(input, 'k')).toEqual({ kind: 'problem', problem: { kind: 'duplicate' } })
    createAnswer = () => Promise.reject(problem(422, 'business-rule-violation'))
    expect(await draftOrder(input, 'k')).toEqual({ kind: 'problem', problem: { kind: 'visit-closed' } })
  })
  it("reads the visit's patient", async () => {
    expect(await readVisit('enc1')).toEqual({ kind: 'ok', patientId: 'p1', finished: false })
  })
})

describe('signOrder', () => {
  it('sends the version read as If-Match, with the key', async () => {
    signAnswer = () => Promise.resolve({ status: 200, data: order({ status: 'active', trackingStatus: 'ordered' }) })
    expect(await signOrder('o1', 'W/"3"', 'key-9')).toMatchObject({ kind: 'done', order: { tracking: 'ordered' } })
    expect(signCalls.at(-1)).toEqual(['o1', { 'If-Match': 'W/"3"', 'Idempotency-Key': 'key-9' }])
  })
  it('reads a changed version as stale', async () => {
    signAnswer = () => Promise.reject(problem(412, 'precondition-failed'))
    expect(await signOrder('o1', 'W/"3"', 'k')).toEqual({ kind: 'problem', problem: { kind: 'stale' } })
  })
})

describe('cancel', () => {
  it('only offers signed orders the lab has not resulted', () => {
    const v = (status: string, trackingStatus: string) => toView(order({ status, trackingStatus }) as never)
    expect(cancellable(v('active', 'sent'))).toBe(true)
    expect(cancellable(v('active', 'error'))).toBe(true)
    expect(cancellable(v('draft', 'draft'))).toBe(false)
    expect(cancellable(v('completed', 'resulted'))).toBe(false)
    expect(cancellable(v('revoked', 'cancelled'))).toBe(false)
  })
  it('joins the chosen reason and the words added', () => {
    expect(cancelReasonText('Ordered in error', '  ')).toBe('Ordered in error')
    expect(cancelReasonText('Ordered in error', ' Wrong visit ')).toBe('Ordered in error. Wrong visit')
  })
  it('sends the reason with If-Match and the key', async () => {
    expect(await cancelSignedOrder('o1', '"5"', 'Patient declined', 'k-2')).toMatchObject({ kind: 'done', order: { tracking: 'cancelled', cancelReason: 'Patient declined' } })
    expect(cancelCalls.at(-1)).toEqual(['o1', { reason: 'Patient declined' }, { 'If-Match': '"5"', 'Idempotency-Key': 'k-2' }])
  })
})

describe('a suggested draft', () => {
  const base = { patientId: 'p1', encounterId: 'enc1', testId: 't1', aiChartAnswerId: 'a1' }
  it('is routine, with the suggestion as the reason and the answer as provenance', () => {
    const d = suggestedDraft({ ...base, text: '  Urine albumin-creatinine ratio.  ' })
    expect(d).toEqual({ ...base, priority: 'routine', reason: 'Urine albumin-creatinine ratio.' })
    expect(draftBody(d)).toEqual({ ...base, priority: 'routine', reason: 'Urine albumin-creatinine ratio.' })
  })
  it('cuts the reason to 500 characters and leaves out a too-short one', () => {
    expect(suggestedDraft({ ...base, text: 'x'.repeat(600) }).reason).toHaveLength(500)
    expect(suggestedDraft({ ...base, text: 'ok' })).not.toHaveProperty('reason')
  })
  it('remembers drafts made from suggestions by ID only, newest first', () => {
    sessionStorage.clear()
    rememberSuggestedDraft('o1')
    rememberSuggestedDraft('o2')
    rememberSuggestedDraft('o1')
    expect([...suggestedDraftIds()]).toEqual(['o1', 'o2'])
  })
})
