import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { setFacilityTimeZone } from '../../../shri-health/format'
import type { OrderRights, OrderView, VisitOrders } from '../../../shri-health/labOrders'
import { RealOrdersPage } from './RealOrders'

// S-09-03 with the API: a visit's lab orders, each answer, and the role's actions. The data
// layer is passed in; synthetic orders only.
const ALL: OrderRights = { draft: true, sign: true, cancel: true }
const READ_ONLY: OrderRights = { draft: false, sign: false, cancel: false }
const DRAFT: OrderView = { id: 'o1', display: 'Lipid panel', category: 'laboratory', priority: 'stat', status: 'draft', tracking: 'draft', orderedAt: '2026-12-03T17:05:00Z' }
const SENT: OrderView = { id: 'o2', display: 'Hemoglobin A1c', category: 'laboratory', priority: 'routine', status: 'active', tracking: 'sent', orderedBy: 'Dr. Example' }
const CANCELLED: OrderView = { id: 'o3', display: 'TSH', category: 'laboratory', priority: 'routine', status: 'revoked', tracking: 'cancelled', cancelReason: 'Ordered on the wrong visit' }

async function open(answer: VisitOrders, rights = ALL) {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={['/encounter/enc1/orders']}>
        <Routes>
          <Route path="/encounter/:id/orders" element={<RealOrdersPage loadOrders={() => Promise.resolve(answer)} rights={rights} />} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

beforeEach(() => setFacilityTimeZone('America/Los_Angeles'))
afterEach(cleanup)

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
