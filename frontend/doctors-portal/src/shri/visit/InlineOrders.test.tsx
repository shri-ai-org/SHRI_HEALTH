import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { OrdersCard } from './DraftCards'

const listOrders = vi.fn()
const createOrder = vi.fn()
const listOrderableTests = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/orders/orders', async (orig) => ({
  ...(await orig<object>()),
  listOrders: (...a: unknown[]) => listOrders(...a),
  createOrder: (...a: unknown[]) => createOrder(...a),
  listOrderableTests: (...a: unknown[]) => listOrderableTests(...a),
}))
const listAmbientSuggestions = vi.fn()
const decideAmbientSuggestion = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/ai/ai', () => ({
  listAmbientSuggestions: (...a: unknown[]) => listAmbientSuggestions(...a),
  decideAmbientSuggestion: (...a: unknown[]) => decideAmbientSuggestion(...a),
}))
vi.mock('../../../shri-health/visitSuggestions', async (orig) => ({ ...(await orig<object>()), inlineDraftsOn: () => true }))
let perms = ['orders:create', 'ai-suggestions:decision']
vi.mock('../../../shri-health/opd', async (orig) => ({ ...(await orig<object>()), signedInUser: () => ({ roles: ['MD'] }), hasPermission: (p: string) => perms.includes(p) }))

const draft = (id: string, display: string) => ({ id, status: 'draft', display, priority: 'routine' })

function at(readOnly = false) {
  render(
    <MemoryRouter initialEntries={['/visit']}>
      <Routes>
        <Route path="/visit" element={<OrdersCard patientId="pa1" encounterId="e1" readOnly={readOnly} />} />
        <Route path="/encounter/:id/orders" element={<p>Orders screen</p>} />
        <Route path="/encounter/:id/orders/new" element={<p>New order screen</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  perms = ['orders:create', 'ai-suggestions:decision']
  listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [] } })
  listOrderableTests.mockResolvedValue({ status: 200, data: { items: [{ id: 't1', name: 'Lipid panel', providerName: 'Synthetic Lab', requiresFasting: true }] } })
})
afterEach(() => { cleanup(); forgetAll(); vi.clearAllMocks() })

describe('Inline orders card (#635 Stage 2, Tue 29 cut)', () => {
  it('adds a lab test with the chosen priority and lists the new draft', async () => {
    listOrders.mockResolvedValueOnce({ status: 200, data: { items: [] } }).mockResolvedValue({ status: 200, data: { items: [draft('o1', 'Lipid panel')] } })
    createOrder.mockResolvedValue({ status: 201, data: { ...draft('o1', 'Lipid panel'), trackingStatus: 'draft' } })
    at()
    expect(await screen.findByText('No draft orders for this visit yet.')).toBeTruthy()
    fireEvent.change(screen.getByRole('combobox', { name: 'Priority' }), { target: { value: 'stat' } })
    fireEvent.change(screen.getByRole('searchbox', { name: 'Add a lab test' }), { target: { value: 'lipid' } })
    fireEvent.click(await screen.findByRole('button', { name: /Lipid panel/ }))
    await waitFor(() => expect(createOrder).toHaveBeenCalledWith({ patientId: 'pa1', encounterId: 'e1', testId: 't1', priority: 'stat' }, expect.objectContaining({ 'Idempotency-Key': expect.any(String) })))
    expect(await screen.findByText('Routine · draft')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Sign and send orders' }))
    expect(screen.getByText('Orders screen')).toBeTruthy()
  })

  it('says a duplicate needs the Orders screen, and reads the drafts again after coming back', async () => {
    listOrders.mockResolvedValue({ status: 200, data: { items: [] } })
    createOrder.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'x', status: 409, code: 'duplicate-order' } as never))
    at()
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Add a lab test' }), { target: { value: 'lipid' } })
    fireEvent.click(await screen.findByRole('button', { name: /Lipid panel/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('give a reason on the Orders screen')
    cleanup()
    listOrders.mockResolvedValue({ status: 200, data: { items: [draft('o2', 'Hemoglobin A1c')] } })
    at()
    expect(await screen.findByText('Hemoglobin A1c')).toBeTruthy()
  })

  it('accepts an AI order suggestion as a draft', async () => {
    listOrders.mockResolvedValue({ status: 200, data: { items: [] } })
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [{ id: 's2', kind: 'order', decision: 'pending', confidence: 'medium', rationale: 'Diabetes follow-up', proposal: { code: { system: 'loinc', code: '4548-4', display: 'Hemoglobin A1c' }, orderKind: 'lab' } }] } })
    decideAmbientSuggestion.mockResolvedValue({ status: 200, data: {} })
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Accept Hemoglobin A1c as a draft' }))
    await waitFor(() => expect(decideAmbientSuggestion).toHaveBeenCalledWith('s2', { decision: 'accepted' }, expect.anything()))
    await waitFor(() => expect(listOrders).toHaveBeenCalledTimes(2))
  })

  it('opens order sets, imaging and referrals on New order with order sets on; never for a signed visit', async () => {
    vi.stubEnv('VITE_FEATURE_ORDER_SETS', 'on')
    listOrders.mockResolvedValue({ status: 200, data: { items: [] } })
    at(true)
    expect(await screen.findByText('No draft orders for this visit yet.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Order sets, imaging and referrals' })).toBeNull()
    cleanup()
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Order sets, imaging and referrals' }))
    expect(screen.getByText('New order screen')).toBeTruthy()
    vi.unstubAllEnvs()
  })

  it('has no order sets button with order sets off', async () => {
    listOrders.mockResolvedValue({ status: 200, data: { items: [] } })
    at()
    expect(await screen.findByText('No draft orders for this visit yet.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Order sets, imaging and referrals' })).toBeNull()
  })

  it('shows the list read-only without orders:create', async () => {
    perms = []
    listOrders.mockResolvedValue({ status: 200, data: { items: [draft('o1', 'Lipid panel')] } })
    at()
    expect(await screen.findByText('Lipid panel')).toBeTruthy()
    expect(screen.queryByRole('searchbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Accept/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open orders' })).toBeTruthy()
  })

  it('lists a signed visit’s orders read only, even with orders:create', async () => {
    listOrders.mockResolvedValue({ status: 200, data: { items: [draft('o1', 'Lipid panel')] } })
    at(true)
    expect(await screen.findByText('Lipid panel')).toBeTruthy()
    expect(screen.queryByRole('searchbox')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sign and send orders' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open orders' })).toBeTruthy()
  })
})
