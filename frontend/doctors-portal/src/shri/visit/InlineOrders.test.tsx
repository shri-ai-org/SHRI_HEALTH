import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { InlineOrders } from './InlineOrders'

// Ordering on the visit page (Vimal, 29 Dec): search, add, sign & send, take back, refer and use an
// order set without leaving it. Plain stand-ins for the generated client; synthetic only.
const api = vi.hoisted(() => ({
  listOrders: vi.fn(), getOrder: vi.fn(), createOrder: vi.fn(), signAndSendOrder: vi.fn(), cancelOrder: vi.fn(),
  markOrderEnteredInError: vi.fn(), searchOrderables: vi.fn(), listReferrals: vi.fn(), createReferral: vi.fn(),
}))
vi.mock('../../../../src/api/generated/endpoints/orders/orders', async (orig) => ({
  ...(await orig<object>()),
  ...Object.fromEntries(Object.keys(api).map((k) => [k, (...a: unknown[]) => api[k as keyof typeof api](...a)])),
}))
const listAmbientSuggestions = vi.fn()
const decideAmbientSuggestion = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/ai/ai', () => ({
  listAmbientSuggestions: (...a: unknown[]) => listAmbientSuggestions(...a),
  decideAmbientSuggestion: (...a: unknown[]) => decideAmbientSuggestion(...a),
}))
const ALL = ['orders:create', 'orders:sign-and-send', 'orders:cancel', 'orders:entered-in-error', 'orders:read', 'ai-suggestions:decision']
let perms = ALL
vi.mock('../../../shri-health/opd', async (orig) => ({ ...(await orig<object>()), signedInUser: () => ({ roles: ['MD'] }), hasPermission: (p: string) => perms.includes(p) }))
vi.mock('@/store/session', async (orig) => ({ ...(await orig<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Dr. Avery Chen', identifier: '' }) }))
vi.mock('../orders/OrderSetPanel', () => ({
  OrderSetPanel: ({ openSetId, onDone }: { openSetId: string | null; onDone: (signed: boolean) => void }) => (
    <section aria-label="Order sets">{openSetId}<button type="button" onClick={() => onDone(true)}>Sign the set</button></section>
  ),
}))

const order = (id: string, display: string, over: object = {}) => ({ id, patientId: 'pa1', encounterId: 'e1', category: 'laboratory', code: { text: display }, display, priority: 'routine', status: 'draft', trackingStatus: 'draft', ...over })
const signed = { status: 'active', trackingStatus: 'sent' }
const listed = (...items: object[]) => ({ status: 200, data: { items } })
const refused = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const headers = expect.objectContaining({ 'Idempotency-Key': expect.any(String) })

const onChanged = vi.fn()
const show = (readOnly = false) => render(<InlineOrders patientId="pa1" encounterId="e1" readOnly={readOnly} onChanged={onChanged} />)
const type = async (q: string) => fireEvent.change(await screen.findByRole('searchbox'), { target: { value: q } })

beforeEach(() => {
  perms = ALL
  vi.stubEnv('VITE_FEATURE_ORDER_SETS', 'on')
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
  listAmbientSuggestions.mockResolvedValue(listed())
  api.listOrders.mockResolvedValue(listed())
  api.listReferrals.mockResolvedValue(listed())
  api.searchOrderables.mockResolvedValue(listed(
    { kind: 'laboratory', id: 't1', display: 'Lipid panel' },
    { kind: 'imaging', id: 't2', display: 'CT head without contrast' },
    { kind: 'referral', code: 'neurology', display: 'Neurology' },
    { kind: 'order-set', id: 's1', display: 'Stroke admission' },
  ))
})
afterEach(() => { cleanup(); forgetAll(); vi.resetAllMocks(); vi.unstubAllGlobals(); vi.unstubAllEnvs() })

describe('Ordering on the visit page', () => {
  it('adds a lab test with its priority and reason, and lists it as a draft', async () => {
    api.createOrder.mockResolvedValue({ status: 201, data: order('o1', 'Lipid panel') })
    show()
    expect(await screen.findByText('No orders for this visit yet.')).toBeTruthy()
    await type('li')
    fireEvent.click(await screen.findByRole('button', { name: /Lipid panel/ }))
    fireEvent.change(screen.getByRole('combobox', { name: 'Priority' }), { target: { value: 'stat' } })
    fireEvent.change(screen.getByRole('textbox', { name: /^Reason/ }), { target: { value: 'Statin follow-up' } })
    api.listOrders.mockResolvedValue(listed(order('o1', 'Lipid panel', { priority: 'stat' })))
    fireEvent.click(screen.getByRole('button', { name: 'Add to this visit' }))
    expect(await screen.findByText('Lipid panel added as a draft.')).toBeTruthy()
    expect(api.createOrder).toHaveBeenCalledWith(expect.objectContaining({ patientId: 'pa1', encounterId: 'e1', testId: 't1', priority: 'stat', reason: 'Statin follow-up' }), headers)
    expect(within(screen.getByRole('list', { name: 'Orders on this visit' })).getByText('Lipid panel')).toBeTruthy()
    expect(onChanged).toHaveBeenCalled()
    expect(await axeViolations()).toEqual([])
  }, 20_000) // the first test also loads the page's code and runs the accessibility check

  it('asks why a repeated test is ordered again, right here', async () => {
    api.createOrder.mockRejectedValueOnce(refused(409, 'duplicate-order')).mockResolvedValue({ status: 201, data: order('o1', 'Lipid panel') })
    show()
    await type('li')
    fireEvent.click(await screen.findByRole('button', { name: /Lipid panel/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Add to this visit' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Order it again' }))
    expect(await screen.findByText(/Say why it is ordered again/)).toBeTruthy()
    fireEvent.change(screen.getByRole('textbox', { name: /Why order it again/ }), { target: { value: 'The first sample clotted' } })
    fireEvent.click(screen.getByRole('button', { name: 'Order it again' }))
    await waitFor(() => expect(api.createOrder).toHaveBeenLastCalledWith(expect.objectContaining({ duplicateOverrideReason: 'The first sample clotted' }), headers))
  })

  it('signs and sends every draft after listing the versions it read, and says which one was not sent', async () => {
    const [a, b] = [order('o1', 'Lipid panel'), order('o2', 'CT head without contrast', { category: 'imaging' })]
    api.listOrders.mockResolvedValue(listed(a, b, order('o3', 'Hemoglobin A1c', signed)))
    api.getOrder.mockImplementation(async (id: string) => ({ status: 200, data: id === 'o1' ? a : b, headers: new Headers({ ETag: `"${id}-v1"` }) }))
    api.signAndSendOrder.mockImplementation(async (id: string) => {
      if (id === 'o2') throw refused(412, 'precondition-failed')
      return { status: 200, data: order(id, 'Lipid panel', signed) }
    })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign & send 2 orders' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Sign and send 2 orders?' })
    expect(ask.textContent).toContain('Lipid panel')
    expect(ask.textContent).toContain('CT head without contrast')
    expect(ask.textContent).not.toContain('Hemoglobin A1c')
    expect(api.signAndSendOrder).not.toHaveBeenCalled()
    fireEvent.click(within(ask).getByRole('button', { name: 'Sign & send' }))
    expect(await screen.findByText(/1 signed and sent\. Not sent: CT head without contrast/)).toBeTruthy()
    expect(api.signAndSendOrder).toHaveBeenCalledWith('o1', expect.objectContaining({ 'If-Match': '"o1-v1"' }))
  })

  it('removes a draft and cancels a signed order, each with a reason', async () => {
    api.listOrders.mockResolvedValue(listed(order('o1', 'Lipid panel'), order('o3', 'Hemoglobin A1c', signed)))
    api.getOrder.mockResolvedValue({ status: 200, data: order('o1', 'Lipid panel'), headers: new Headers({ ETag: '"v1"' }) })
    api.markOrderEnteredInError.mockResolvedValue({ status: 200, data: order('o1', 'Lipid panel', { status: 'entered-in-error' }) })
    api.cancelOrder.mockResolvedValue({ status: 200, data: order('o3', 'Hemoglobin A1c', { status: 'revoked', trackingStatus: 'cancelled' }) })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Lipid panel' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Remove the draft' }))
    expect(await screen.findByText('Lipid panel removed.')).toBeTruthy()
    expect(api.markOrderEnteredInError).toHaveBeenCalledWith('o1', { reason: 'Ordered in error' }, expect.objectContaining({ 'If-Match': '"v1"' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Hemoglobin A1c' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel this order' }))
    expect(await screen.findByText('Hemoglobin A1c cancelled.')).toBeTruthy()
    expect(api.cancelOrder).toHaveBeenCalledTimes(1)
  })

  it('refers to a specialist here, only with a reason, and lists the visit’s referrals', async () => {
    const referral = (encounterId: string, reason: string) => ({ id: reason, encounterId, specialty: { text: 'Neurology' }, urgency: 'urgent', status: 'sent', referredAt: '2026-12-28T20:00:00Z', reason })
    api.createReferral.mockResolvedValue({ status: 201, data: referral('e1', 'New weakness') })
    show()
    await type('neu')
    fireEvent.click(await screen.findByRole('button', { name: /Neurology/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sign & send the referral' }))
    expect(screen.getByRole('alert').textContent).toContain('Write the reason')
    expect(api.createReferral).not.toHaveBeenCalled()
    fireEvent.change(screen.getByRole('textbox', { name: /Reason for the referral/ }), { target: { value: 'New weakness' } })
    api.listReferrals.mockResolvedValue(listed(referral('e1', 'New weakness'), referral('other', 'Another visit')))
    fireEvent.click(screen.getByRole('button', { name: 'Sign & send the referral' }))
    expect(await screen.findByText('Referral to Neurology')).toBeTruthy()
    expect(api.createReferral).toHaveBeenCalledWith({ patientId: 'pa1', encounterId: 'e1', specialty: 'neurology', reason: 'New weakness', urgency: 'routine' }, headers)
    expect(screen.queryByText(/Another visit/)).toBeNull()
  })

  it('opens an order set in place from the search', async () => {
    show()
    await type('stroke')
    fireEvent.click(await screen.findByRole('button', { name: /Stroke admission/ }))
    expect(screen.getByRole('region', { name: 'Order sets' }).textContent).toContain('s1')
    fireEvent.click(screen.getByRole('button', { name: 'Sign the set' }))
    expect(await screen.findByText('The order set is signed and sent.')).toBeTruthy()
  })

  it('accepts an AI suggestion only as a draft', async () => {
    listAmbientSuggestions.mockResolvedValue(listed({ id: 'x1', kind: 'order', decision: 'pending', confidence: 'medium', rationale: 'Diabetes follow-up', proposal: { code: { system: 'loinc', code: '4548-4', display: 'Hemoglobin A1c' } } }))
    decideAmbientSuggestion.mockResolvedValue({ status: 200, data: {} })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Accept Hemoglobin A1c as a draft' }))
    await waitFor(() => expect(decideAmbientSuggestion).toHaveBeenCalledWith('x1', { decision: 'accepted' }, expect.anything()))
    expect(await screen.findByText('Added as a draft.')).toBeTruthy()
    expect(api.signAndSendOrder).not.toHaveBeenCalled()
  })

  it('only lists on a signed visit, says “not available” for a role without orders, and says when referrals could not be read', async () => {
    api.listOrders.mockResolvedValue(listed(order('o1', 'Lipid panel')))
    api.listReferrals.mockRejectedValue(new Error('network'))
    show(true)
    expect(await screen.findByText('Lipid panel')).toBeTruthy()
    expect(screen.getByRole('alert').textContent).toContain('referrals of this visit could not be read')
    expect(screen.queryByRole('searchbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /Sign|Remove/ })).toBeNull()
    cleanup()
    api.listOrders.mockRejectedValue(refused(403, 'permission-denied'))
    show()
    expect(await screen.findByText('Not available for your role.')).toBeTruthy()
  })

  it('offers no referral, no signing and no order sets to a role that may only draft, with order sets off', async () => {
    perms = ['orders:read', 'orders:create']
    vi.stubEnv('VITE_FEATURE_ORDER_SETS', 'off')
    api.listOrders.mockResolvedValue(listed(order('o1', 'Lipid panel')))
    show()
    await type('stroke')
    expect(await screen.findByRole('button', { name: /CT head/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Neurology|Stroke admission|Order sets|Sign & send/ })).toBeNull()
  })
})
