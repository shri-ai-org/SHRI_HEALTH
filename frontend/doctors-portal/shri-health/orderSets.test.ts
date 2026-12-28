import { describe, expect, it } from 'vitest'

import { ApiError } from '../../src/api/client'
import type { OrderSet } from '../../src/api/generated/model'
import { applyBody, defaultPicks, duplicateItemIds, orderSetsOn } from './orderSets'

// #635 W2: the body sends only ticked items, a priority only when changed, an override only where
// the server asked for one; a 409 names its items by pointer. Synthetic only.
const SET: OrderSet = {
  id: 's1',
  name: 'Pre-procedure radiology',
  itemCount: 2,
  active: true,
  items: [
    { id: 'a', kind: 'laboratory', testId: 't1', display: 'Creatinine', defaultPriority: 'routine', selectedByDefault: true },
    { id: 'b', kind: 'laboratory', testId: 't2', display: 'INR', defaultPriority: 'routine', selectedByDefault: false },
  ],
}

describe('orderSets', () => {
  it('is off unless the flag is on', () => {
    expect(orderSetsOn({})).toBe(false)
    expect(orderSetsOn({ VITE_FEATURE_ORDER_SETS: 'on' })).toBe(true)
  })

  it('builds the body from the ticked items only', () => {
    const picks = defaultPicks(SET)
    expect(applyBody('p1', 'e1', SET, picks)).toEqual({ patientId: 'p1', encounterId: 'e1', items: [{ itemId: 'a' }] })
    picks.b = { on: true, priority: 'stat' }
    expect(applyBody('p1', 'e1', SET, picks, { b: '  after fluids ', a: '   ' }).items).toEqual([{ itemId: 'a' }, { itemId: 'b', priority: 'stat', duplicateOverrideReason: 'after fluids' }])
  })

  it('reads the repeated items from the 409 pointers', () => {
    const body = applyBody('p1', 'e1', SET, { a: { on: true, priority: 'routine' }, b: { on: true, priority: 'routine' } })
    const err = new ApiError({ type: 'about:blank', title: 'dup', status: 409, code: 'duplicate-order', errors: [{ in: 'body', pointer: '/items/1/itemId', code: 'duplicate' }] } as never, new Headers())
    expect(duplicateItemIds(err, body)).toEqual(['b'])
    expect(duplicateItemIds(new Error('x'), body)).toEqual([])
  })
})
