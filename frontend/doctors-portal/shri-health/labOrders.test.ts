import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { labOrdersOn, loadVisitOrders, orderProblem, orderRights, problemText, readOrder, toView } from './labOrders'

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
}))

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
