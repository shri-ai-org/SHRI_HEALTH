import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { setFacilityTimeZone } from '../../../shri-health/format'
import type { ChangeOutcome, OrderRead, OrderRights, OrderView, VisitOrders } from '../../../shri-health/labOrders'
import { RealOrdersPage, type OrdersData } from './RealOrders'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// S-09-03 with the API: a visit's lab orders, each answer, and the role's actions. The data
// layer is passed in; synthetic orders only.
const ALL: OrderRights = { draft: true, sign: true, cancel: true }
const READ_ONLY: OrderRights = { draft: false, sign: false, cancel: false }
const DRAFT: OrderView = { id: 'o1', display: 'Lipid panel', category: 'laboratory', priority: 'stat', status: 'draft', tracking: 'draft', orderedAt: '2026-12-03T17:05:00Z' }
const SENT: OrderView = { id: 'o2', display: 'Hemoglobin A1c', category: 'laboratory', priority: 'routine', status: 'active', tracking: 'sent', orderedBy: 'Dr. Example' }
const CANCELLED: OrderView = { id: 'o3', display: 'TSH', category: 'laboratory', priority: 'routine', status: 'revoked', tracking: 'cancelled', cancelReason: 'Ordered on the wrong visit' }

interface Calls {
  loads: number
  reads: string[]
  signs: Array<[string, string, string]>
  cancels: Array<[string, string, string, string]>
}
function data(answer: VisitOrders | (() => VisitOrders), o: { reads?: OrderRead[]; signs?: ChangeOutcome[]; cancels?: ChangeOutcome[] } = {}) {
  const calls: Calls = { loads: 0, reads: [], signs: [], cancels: [] }
  const d: OrdersData = {
    loadOrders: () => {
      calls.loads++
      return Promise.resolve(typeof answer === 'function' ? answer() : answer)
    },
    read: (orderId) => {
      calls.reads.push(orderId)
      return Promise.resolve(o.reads?.shift() ?? { kind: 'ok', order: DRAFT, etag: '"1"' })
    },
    sign: (orderId, etag, key) => {
      calls.signs.push([orderId, etag, key])
      return Promise.resolve(o.signs?.shift() ?? { kind: 'done', order: { ...DRAFT, status: 'active', tracking: 'ordered' } })
    },
    cancel: (orderId, etag, reason, key) => {
      calls.cancels.push([orderId, etag, reason, key])
      return Promise.resolve(o.cancels?.shift() ?? { kind: 'done', order: { ...SENT, status: 'revoked', tracking: 'cancelled' } })
    },
  }
  return { d, calls }
}

async function open(answer: VisitOrders | OrdersData, rights = ALL) {
  const d = 'kind' in answer ? data(answer).d : answer
  await act(async () => {
    render(
      <MemoryRouter initialEntries={['/encounter/enc1/orders']}>
        <Routes>
          <Route path="/encounter/:id/orders" element={<RealOrdersPage data={d} rights={rights} />} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

beforeEach(() => {
  setFacilityTimeZone('America/Los_Angeles')
  // jsdom has no ResizeObserver or matchMedia, which the dialog reads.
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

async function press(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }))
  })
}

describe('RealOrdersPage', () => {
  it("lists the visit's orders with their status, priority and Pacific time", async () => {
    await open({ kind: 'ok', patientId: 'p1', orders: [DRAFT, SENT, CANCELLED] })
    const list = screen.getByRole('list', { name: 'Orders on this visit' })
    expect(list.textContent).toContain('Lipid panel')
    expect(list.textContent).toContain('STAT')
    expect(list.textContent).toContain('Draft, not signed')
    expect(list.textContent).toContain('Sent to the lab')
    expect(list.textContent).toMatch(/9:05\sAM/)
    expect(list.textContent).not.toContain('TSH')
    expect(screen.getByText('2 open · 1 not signed · 1 cancelled')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'New order' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })
  it('hides New order from a role that cannot draft', async () => {
    await open({ kind: 'ok', patientId: 'p1', orders: [SENT] }, READ_ONLY)
    expect(screen.queryByRole('button', { name: 'New order' })).toBeNull()
  })
  it('says when the visit has no orders', async () => {
    await open({ kind: 'ok', patientId: 'p1', orders: [] })
    expect(screen.getByText('No orders on this visit yet.')).toBeTruthy()
  })
  it('shows Restricted chart for break-glass', async () => {
    await open({ kind: 'problem', problem: { kind: 'restricted' } })
    expect(screen.getByText('Restricted chart')).toBeTruthy()
    expect(screen.queryByRole('list')).toBeNull()
  })
  it('shows no orders to a role without permission', async () => {
    await open({ kind: 'problem', problem: { kind: 'forbidden' } })
    expect(screen.getByText("Orders aren't available for your role.")).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'New order' })).toBeNull()
  })
  it('explains other refusals with a retry and no sample data', async () => {
    await open({ kind: 'problem', problem: { kind: 'merged' } })
    expect(screen.getByRole('alert').textContent).toMatch(/merged into another one/)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByRole('list')).toBeNull()
  })
})

describe('sign and send', () => {
  it('signs exactly the version read, with a key, and reads the list again', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [DRAFT, SENT] })
    await open(d)
    expect(screen.queryByRole('button', { name: 'Sign and send Hemoglobin A1c' })).toBeNull()
    await press('Sign and send Lipid panel')
    expect(calls.reads).toEqual(['o1'])
    const dialog = screen.getByRole('alertdialog')
    expect(dialog.textContent).toContain('Priority: STAT')
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Sign and send' }).at(-1) as HTMLElement)
    })
    expect(calls.signs).toHaveLength(1)
    expect(calls.signs[0]?.slice(0, 2)).toEqual(['o1', '"1"'])
    expect(calls.signs[0]?.[2]).toMatch(/^[0-9a-f-]{36}$/)
    expect(screen.getByRole('status').textContent).toBe('Signed and sent: Lipid panel.')
    expect(calls.loads).toBe(2)
  })

  it('reads a changed draft again and asks to check it before signing', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [DRAFT] }, {
      reads: [{ kind: 'ok', order: DRAFT, etag: '"1"' }, { kind: 'ok', order: { ...DRAFT, priority: 'urgent' }, etag: '"2"' }],
      signs: [{ kind: 'problem', problem: { kind: 'stale' } }],
    })
    await open(d)
    await press('Sign and send Lipid panel')
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Sign and send' }).at(-1) as HTMLElement)
    })
    expect(screen.getByRole('alertdialog').textContent).toContain('Priority: Urgent')
    expect(screen.getByRole('alert').textContent).toMatch(/changed since you opened it/)
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Sign and send' }).at(-1) as HTMLElement)
    })
    expect(calls.signs[1]?.[1]).toBe('"2"')
    expect(calls.signs[1]?.[2]).not.toBe(calls.signs[0]?.[2])
  })

  it('keeps the same key when the same version is retried after a rate limit', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [DRAFT] }, { signs: [{ kind: 'problem', problem: { kind: 'rate-limited' } }] })
    await open(d)
    await press('Sign and send Lipid panel')
    for (let i = 0; i < 2; i++) {
      await act(async () => {
        fireEvent.click(screen.getAllByRole('button', { name: 'Sign and send' }).at(-1) as HTMLElement)
      })
    }
    expect(calls.signs[1]?.[2]).toBe(calls.signs[0]?.[2])
  })

  it('closes the dialog when the order is no longer a draft', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [DRAFT] }, { signs: [{ kind: 'problem', problem: { kind: 'not-a-draft', currentState: 'active' } }] })
    await open(d)
    await press('Sign and send Lipid panel')
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Sign and send' }).at(-1) as HTMLElement)
    })
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(screen.getByRole('status').textContent).toMatch(/already changed status/)
    expect(calls.loads).toBe(2)
  })

  it('shows no Sign and send to a role that only drafts', async () => {
    await open({ kind: 'ok', patientId: 'p1', orders: [DRAFT] }, { draft: true, sign: false, cancel: false })
    expect(screen.queryByRole('button', { name: /Sign and send/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'New order' })).toBeTruthy()
  })
})

describe('cancel', () => {
  const sentRead: OrderRead = { kind: 'ok', order: SENT, etag: '"4"' }
  const confirm = async () => {
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Void this order' }))
    })
  }

  it('cancels a signed order with the chosen reason and the words added', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [DRAFT, SENT] }, { reads: [sentRead] })
    await open(d)
    expect(screen.queryByRole('button', { name: 'Cancel Lipid panel' })).toBeNull()
    await press('Cancel Hemoglobin A1c')
    fireEvent.change(screen.getByLabelText('Cancellation reason'), { target: { value: 'Ordered in error' } })
    fireEvent.change(screen.getByLabelText(/Anything to add/), { target: { value: 'Wrong visit' } })
    expect(await axeViolations()).toEqual([])
    await confirm()
    expect(calls.cancels[0]?.slice(0, 3)).toEqual(['o2', '"4"', 'Ordered in error. Wrong visit'])
    expect(calls.cancels[0]?.[3]).toMatch(/^[0-9a-f-]{36}$/)
    expect(screen.getByRole('status').textContent).toBe('Cancelled: Hemoglobin A1c. The lab is told.')
    expect(calls.loads).toBe(2)
  })

  it('reuses the key on a retry and makes a new one when the reason changes', async () => {
    const { d, calls } = data({ kind: 'ok', patientId: 'p1', orders: [SENT] }, {
      reads: [sentRead],
      cancels: [{ kind: 'problem', problem: { kind: 'rate-limited' } }, { kind: 'problem', problem: { kind: 'rate-limited' } }],
    })
    await open(d)
    await press('Cancel Hemoglobin A1c')
    await confirm()
    expect(screen.getByRole('alert').textContent).toMatch(/Too many requests/)
    await confirm()
    fireEvent.change(screen.getByLabelText('Cancellation reason'), { target: { value: 'Patient declined' } })
    await confirm()
    expect(calls.cancels[1]?.[3]).toBe(calls.cancels[0]?.[3])
    expect(calls.cancels[2]?.[3]).not.toBe(calls.cancels[0]?.[3])
  })

  it('closes when the lab already resulted the order', async () => {
    const { d } = data({ kind: 'ok', patientId: 'p1', orders: [SENT] }, {
      reads: [sentRead],
      cancels: [{ kind: 'problem', problem: { kind: 'not-a-draft', currentState: 'completed' } }],
    })
    await open(d)
    await press('Cancel Hemoglobin A1c')
    await confirm()
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(screen.getByRole('status').textContent).toMatch(/already changed status/)
  })

  it('shows no Cancel order to roles without orders:cancel', async () => {
    await open({ kind: 'ok', patientId: 'p1', orders: [SENT] }, { draft: true, sign: false, cancel: false })
    expect(screen.queryByRole('button', { name: /Cancel Hemoglobin/ })).toBeNull()
  })
})

describe('drafts from the assistant', () => {
  it('marks a draft this tab made from a suggestion, and only that one', async () => {
    sessionStorage.setItem('shri.orders.suggested-drafts', JSON.stringify(['o1']))
    await open({ kind: 'ok', patientId: 'p1', orders: [DRAFT, { ...DRAFT, id: 'o4', display: 'TSH' }] })
    const rows = screen.getAllByRole('listitem')
    expect(rows[0]?.textContent).toContain('Suggested by the assistant')
    expect(rows[1]?.textContent).not.toContain('Suggested by the assistant')
    sessionStorage.clear()
  })
})
