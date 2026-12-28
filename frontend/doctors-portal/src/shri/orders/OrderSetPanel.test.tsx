import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { OrderSet, OrderSetApply } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import type { OrderRights } from '../../../shri-health/labOrders'
import type { SetList, BatchOutcome } from '../../../shri-health/orderSets'
import type { OrderSetData } from './OrderSetPanel'
import { RealNewOrderPage, type NewOrderData } from './RealNewOrder'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// #635 W2 on S-09-01: pick a set, untick, one press signs the batch once; a draft-only role saves
// drafts; a repeat of the last 7 days asks why; every state reads in plain words. Synthetic only.
const MD: OrderRights = { draft: true, sign: true, cancel: true }
const RN: OrderRights = { draft: true, sign: false, cancel: false }

const STROKE: OrderSet = {
  id: 's1',
  name: 'Stroke admission',
  description: 'First orders for a suspected acute stroke.',
  itemCount: 3,
  active: true,
  items: [
    { id: 'i1', kind: 'imaging', testId: 't1', display: 'CT head without contrast', defaultPriority: 'stat', selectedByDefault: true },
    { id: 'i2', kind: 'laboratory', testId: 't2', display: 'Basic metabolic panel', defaultPriority: 'stat', selectedByDefault: true },
    { id: 'i3', kind: 'nurse-communication', instruction: 'Neuro checks every 15 minutes.', display: 'Neuro checks', defaultPriority: 'routine', selectedByDefault: false },
  ],
}

const done = { kind: 'done' as const, batch: { id: 'b1', status: 'draft' as const, orders: [] }, etag: '"1"' }

function setup(opts: { list?: SetList; apply?: BatchOutcome[]; sign?: BatchOutcome[] } = {}) {
  const applied: Array<[OrderSetApply, string]> = []
  const signed: Array<[string, string, string]> = []
  const d: OrderSetData = {
    list: () => Promise.resolve(opts.list ?? { kind: 'ok', sets: [{ id: 's1', name: 'Stroke admission', itemCount: 3 }] }),
    read: () => Promise.resolve({ kind: 'ok', set: STROKE }),
    apply: (_id, body, key) => {
      applied.push([body, key])
      return Promise.resolve(opts.apply?.shift() ?? done)
    },
    sign: (id, etag, key) => {
      signed.push([id, etag, key])
      return Promise.resolve(opts.sign?.shift() ?? { ...done, batch: { ...done.batch, status: 'signed' } })
    },
  }
  const orders: NewOrderData = {
    readVisit: () => Promise.resolve({ kind: 'ok', patientId: 'p1' }),
    search: () => Promise.resolve({ kind: 'ok', tests: [] }),
    draft: () => Promise.resolve({ kind: 'problem', problem: { kind: 'error' } }),
    searchAll: () =>
      Promise.resolve({ kind: 'ok', tests: [], sets: [{ id: 's1', name: 'Stroke admission' }], other: [{ key: 'referral:x', name: 'Neurology', kind: 'Referral' }] }),
  }
  return { d, orders, applied, signed }
}

async function open(s: ReturnType<typeof setup>, rights = MD) {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={['/encounter/enc1/orders/new']}>
        <Routes>
          <Route path="/encounter/:id/orders/new" element={<RealNewOrderPage data={s.orders} rights={rights} sets setData={s.d} />} />
          <Route path="/encounter/:id/orders" element={<p>Orders list</p>} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

async function openStroke() {
  await act(async () => {
    fireEvent.click(await screen.findByRole('button', { name: /Stroke admission/ }))
  })
  await screen.findByRole('list', { name: 'Items of Stroke admission' })
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('Order sets on the New order screen', () => {
  it('opens a set with its default items ticked and signs the batch once', async () => {
    const s = setup()
    await open(s)
    await openStroke()
    expect(screen.getByRole('checkbox', { name: /CT head/ }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByRole('checkbox', { name: /Neuro checks/ }).getAttribute('aria-checked')).toBe('false')
    fireEvent.click(screen.getByRole('checkbox', { name: /Basic metabolic panel/ }))
    fireEvent.change(screen.getByLabelText('Priority for CT head without contrast'), { target: { value: 'routine' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign and send 1 order' }))
    })
    await screen.findByText('Orders list')
    expect(s.applied[0]![0]).toEqual({ patientId: 'p1', encounterId: 'enc1', items: [{ itemId: 'i1', priority: 'routine' }] })
    expect(s.signed).toEqual([['b1', '"1"', expect.any(String)]])
  })

  it('saves drafts only for a role that may not sign', async () => {
    const s = setup()
    await open(s, RN)
    await openStroke()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save 2 orders as drafts' }))
    })
    await screen.findByText('Orders list')
    expect(s.signed).toEqual([])
  })

  it('asks why for a repeat of the last 7 days, then sends the reason with a new key', async () => {
    const s = setup({ apply: [{ kind: 'duplicate', itemIds: ['i2'] }] })
    await open(s)
    await openStroke()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign and send 2 orders' }))
    })
    expect((await screen.findByRole('alert')).textContent).toContain('Basic metabolic panel was ordered for this patient in the last 7 days')
    expect((screen.getByRole('button', { name: 'Sign and send 2 orders' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(/Why order Basic metabolic panel again/), { target: { value: 'Repeat after fluids' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign and send 2 orders' }))
    })
    await screen.findByText('Orders list')
    expect(s.applied[1]![0].items[1]).toEqual({ itemId: 'i2', duplicateOverrideReason: 'Repeat after fluids' })
    expect(s.applied[1]![1]).not.toBe(s.applied[0]![1])
  })

  it('keeps the batch when signing fails, and a retry signs the same batch with the same key', async () => {
    const s = setup({ sign: [{ kind: 'problem', problem: { kind: 'offline' } }] })
    await open(s)
    await openStroke()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign and send 2 orders' }))
    })
    expect((await screen.findByRole('alert')).textContent).toContain("Couldn't reach the server")
    expect(screen.getByRole('status').textContent).toContain('saved as drafts on this visit but not signed yet')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Try signing again' }))
    })
    await screen.findByText('Orders list')
    expect(s.applied).toHaveLength(1)
    expect(s.signed[1]![2]).toBe(s.signed[0]![2])
  })

  it('opens a set from the search, and lists referrals as not ordered here', async () => {
    const s = setup()
    await open(s)
    fireEvent.change(screen.getByLabelText('Search tests, imaging, referrals and order sets'), { target: { value: 'neuro' } })
    expect(await screen.findByText('Referral · not ordered from this screen yet', {}, { timeout: 2000 })).toBeTruthy()
    const results = screen.getByRole('list', { name: 'Search results' })
    await act(async () => {
      fireEvent.click(results.querySelector('button')!)
    })
    await screen.findByRole('list', { name: 'Items of Stroke admission' })
  })

  it('says plainly when the role may not use order sets, and when there are none', async () => {
    await open(setup({ list: { kind: 'problem', problem: { kind: 'forbidden' } } }))
    expect(await screen.findByText("Your role can't use order sets.")).toBeTruthy()
    cleanup()
    await open(setup({ list: { kind: 'ok', sets: [] } }))
    expect(await screen.findByText(/no order sets yet/)).toBeTruthy()
  })

  it('has no axe violations with a set open', async () => {
    const s = setup()
    await open(s)
    await openStroke()
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
