import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { forgetAll, read } from '../../../shri-health/resource'
import { OrdersCard, PrescriptionsCard } from './DraftCards'

let fail = true
vi.mock('./InlineRx', () => ({
  InlinePrescriptions: ({ encounterId }: { encounterId: string }) => <p>{read(`rx:${encounterId}`, () => (fail ? Promise.reject(new Error('network')) : Promise.resolve('Metformin 500 mg tablet')))}</p>,
}))
vi.mock('./InlineOrders', () => ({ InlineOrders: ({ readOnly }: { readOnly: boolean }) => <p>{readOnly ? 'Orders, read only' : 'Orders here'}</p> }))

afterEach(() => { cleanup(); forgetAll() })

describe('Prescriptions and Orders cards (Vimal, 29 Dec): everything in place', () => {
  it('shows both editors on the page, with no way off it', () => {
    fail = false
    render(<MemoryRouter><PrescriptionsCard encounterId="e1" /><OrdersCard patientId="p1" encounterId="e1" /><OrdersCard patientId="p1" encounterId="e1" readOnly /></MemoryRouter>)
    expect(screen.getByRole('heading', { name: 'Prescriptions' })).toBeTruthy()
    expect(screen.getByText('Orders here')).toBeTruthy()
    expect(screen.getByText('Orders, read only')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Open/ })).toBeNull()
  })

  it('says when the prescriptions could not be read, and tries again', async () => {
    fail = true
    vi.spyOn(console, 'error').mockImplementation(() => {})
    render(<MemoryRouter><PrescriptionsCard encounterId="e1" /></MemoryRouter>)
    const again = await screen.findByRole('button', { name: 'Try again' })
    fail = false
    fireEvent.click(again)
    expect(await screen.findByText('Metformin 500 mg tablet')).toBeTruthy()
  })
})
