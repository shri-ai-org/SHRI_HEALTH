import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { OrdersCard, PrescriptionsCard } from './DraftCards'

const listEncounterPrescriptions = vi.fn()
const listOrders = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/medications/medications', () => ({ listEncounterPrescriptions: (...a: unknown[]) => listEncounterPrescriptions(...a) }))
vi.mock('../../../../src/api/generated/endpoints/orders/orders', () => ({ listOrders: (...a: unknown[]) => listOrders(...a) }))

function at(node: React.ReactNode) {
  render(
    <MemoryRouter initialEntries={['/visit']}>
      <Routes>
        <Route path="/visit" element={node} />
        <Route path="/encounter/:id/rx" element={<p>Prescription screen</p>} />
        <Route path="/encounter/:id/orders" element={<p>Orders screen</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

afterEach(() => { cleanup(); forgetAll(); listEncounterPrescriptions.mockReset(); listOrders.mockReset() })

describe('Prescriptions and Orders cards (#635 Stage 2 part 2)', () => {
  it('lists only the visit’s draft prescriptions and opens the prescription screen', async () => {
    listEncounterPrescriptions.mockResolvedValue({ status: 200, data: { items: [
      { id: 'p1', status: 'draft', medication: { text: 'Amlodipine 5 mg tablet' }, dosageText: '1 tablet daily' },
      { id: 'p2', status: 'active', medication: { text: 'Lisinopril 20 mg tablet' } },
    ] } })
    at(<PrescriptionsCard encounterId="e1" />)
    expect(await screen.findByText('Amlodipine 5 mg tablet · 1 tablet daily')).toBeTruthy()
    expect(screen.queryByText(/Lisinopril/)).toBeNull()
    expect(await axeViolations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Open prescriptions' }))
    expect(screen.getByText('Prescription screen')).toBeTruthy()
  })

  it('says when there are no draft orders, and opens the orders screen', async () => {
    listOrders.mockResolvedValue({ status: 200, data: { items: [{ id: 'o1', status: 'active', display: 'Lipid panel' }] } })
    at(<OrdersCard patientId="pa1" encounterId="e1" />)
    expect(await screen.findByText('No draft orders for this visit.')).toBeTruthy()
    expect(listOrders).toHaveBeenCalledWith({ patientId: 'pa1', encounterId: 'e1', limit: 100 })
    fireEvent.click(screen.getByRole('button', { name: 'Open orders' }))
    expect(screen.getByText('Orders screen')).toBeTruthy()
  })

  it('says “not available for your role” on 403, and offers Try again on a failure', async () => {
    listEncounterPrescriptions.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'x', status: 403, code: 'permission-denied' } as never))
    at(<PrescriptionsCard encounterId="e1" />)
    expect(await screen.findByText('Not available for your role.')).toBeTruthy()
    cleanup(); forgetAll()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    listOrders.mockRejectedValueOnce(new Error('network')).mockResolvedValue({ status: 200, data: { items: [{ id: 'o2', status: 'draft', display: 'Hemoglobin A1c' }] } })
    at(<OrdersCard patientId="pa1" encounterId="e1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Hemoglobin A1c')).toBeTruthy()
  })
  it('reads the lists again after the card unmounts, so drafts added on the other screens show', async () => {
    listEncounterPrescriptions.mockResolvedValue({ status: 200, data: { items: [] } })
    listOrders.mockResolvedValue({ status: 200, data: { items: [] } })
    at(<><PrescriptionsCard encounterId="e1" /><OrdersCard patientId="pt1" encounterId="e1" /></>)
    expect(await screen.findByText(/No draft prescriptions/)).toBeTruthy()
    expect(await screen.findByText(/No draft orders/)).toBeTruthy()
    cleanup()
    listEncounterPrescriptions.mockResolvedValue({ status: 200, data: { items: [{ id: 'p3', status: 'draft', medication: { text: 'Metformin 500 mg tablet' } }] } })
    listOrders.mockResolvedValue({ status: 200, data: { items: [{ id: 'o3', status: 'draft', display: 'Basic metabolic panel' }] } })
    at(<><PrescriptionsCard encounterId="e1" /><OrdersCard patientId="pt1" encounterId="e1" /></>)
    expect(await screen.findByText(/Metformin 500 mg tablet/)).toBeTruthy()
    expect(await screen.findByText('Basic metabolic panel')).toBeTruthy()
  })
})
