import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { DraftInput, DraftOutcome, OrderRights } from '../../../shri-health/labOrders'
import { RealNewOrderPage, type NewOrderData } from './RealNewOrder'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// S-09-01 with the API: one lab test from the compendium becomes a draft on the visit; a duplicate
// needs a reason; every refusal reads in plain words. The data layer is passed in; synthetic only.
const ALL: OrderRights = { draft: true, sign: true, cancel: true }
const LIPID = { id: 't1', name: 'Lipid panel', providerName: 'Example Lab', specimenType: 'Serum', requiresFasting: true }

function data(answers: DraftOutcome[], visit: Awaited<ReturnType<NewOrderData['readVisit']>> = { kind: 'ok', patientId: 'p1' }) {
  const drafts: Array<[DraftInput, string]> = []
  const d: NewOrderData = {
    readVisit: () => Promise.resolve(visit),
    search: () => Promise.resolve({ kind: 'ok', tests: [LIPID] }),
    draft: (input, key) => {
      drafts.push([input, key])
      return Promise.resolve(answers.shift() ?? { kind: 'done', order: { id: 'o9', display: 'Lipid panel', category: 'laboratory', priority: 'routine', status: 'draft', tracking: 'draft' } })
    },
  }
  return { d, drafts }
}

async function open(d: NewOrderData, rights = ALL) {
  await act(async () => {
    render(
      <MemoryRouter initialEntries={['/encounter/enc1/orders/new']}>
        <Routes>
          <Route path="/encounter/:id/orders/new" element={<RealNewOrderPage data={d} rights={rights} />} />
          <Route path="/encounter/:id/orders" element={<p>Orders list</p>} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

async function pickLipid() {
  fireEvent.change(screen.getByLabelText('Search lab tests'), { target: { value: 'lipid' } })
  const button = await screen.findByRole('button', { name: /Lipid panel/ }, { timeout: 2000 })
  await act(async () => {
    fireEvent.click(button)
  })
}

beforeEach(() => {
  // jsdom has no ResizeObserver or matchMedia, which the screen frame and the fields read.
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

describe('RealNewOrderPage', () => {
  it('saves one lab test as a draft on the visit and goes back to the list', async () => {
    const { d, drafts } = data([])
    await open(d)
    expect(screen.getByRole('button', { name: 'Save as draft' }).hasAttribute('disabled')).toBe(true)
    await pickLipid()
    expect(screen.getByText('Example Lab · Serum · Fasting')).toBeTruthy()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'stat' } })
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    })
    expect(drafts[0]?.[0]).toMatchObject({ patientId: 'p1', encounterId: 'enc1', testId: 't1', priority: 'stat' })
    expect(drafts[0]?.[1]).toMatch(/^[0-9a-f-]{36}$/)
    expect(screen.getByText('Orders list')).toBeTruthy()
  })

  it('asks why a duplicate is ordered again, then sends it with a new key', async () => {
    const { d, drafts } = data([{ kind: 'problem', problem: { kind: 'duplicate' } }])
    await open(d)
    await pickLipid()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    })
    expect(screen.getByRole('alert').textContent).toMatch(/last 7 days/)
    const again = screen.getByRole('button', { name: 'Order again anyway' })
    expect(again.hasAttribute('disabled')).toBe(true)
    fireEvent.change(screen.getByLabelText(/Why order it again/), { target: { value: 'Repeat after the new dose' } })
    await act(async () => {
      fireEvent.click(again)
    })
    expect(drafts[1]?.[0].duplicateOverrideReason).toBe('Repeat after the new dose')
    expect(drafts[1]?.[1]).not.toBe(drafts[0]?.[1])
  })

  it('reuses the same key when the same draft is retried', async () => {
    const { d, drafts } = data([{ kind: 'problem', problem: { kind: 'rate-limited' } }])
    await open(d)
    await pickLipid()
    for (let i = 0; i < 2; i++) {
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
      })
    }
    await waitFor(() => expect(drafts).toHaveLength(2))
    expect(drafts[1]?.[1]).toBe(drafts[0]?.[1])
  })

  it('refuses short free text before sending', async () => {
    const { d } = data([])
    await open(d)
    await pickLipid()
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: 'no' } })
    expect(screen.getByText('At least 3 characters.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save as draft' }).hasAttribute('disabled')).toBe(true)
  })

  it('says a closed visit takes no orders', async () => {
    const { d } = data([{ kind: 'problem', problem: { kind: 'visit-closed' } }])
    await open(d)
    await pickLipid()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    })
    expect(screen.getByRole('alert').textContent).toMatch(/visit is closed/)
  })

  it('shows nothing to order for a role that cannot draft', async () => {
    const { d } = data([])
    await open(d, { draft: false, sign: false, cancel: false })
    expect(screen.getByText("Your role can't place orders.")).toBeTruthy()
    expect(screen.queryByLabelText('Search lab tests')).toBeNull()
  })

  it('shows Restricted chart for break-glass', async () => {
    const { d } = data([], { kind: 'problem', problem: { kind: 'restricted' } })
    await open(d)
    expect(screen.getByText('Restricted chart')).toBeTruthy()
  })

  it('offers no search or Save as draft on a signed visit, only the way back', async () => {
    const { d } = data([], { kind: 'ok', patientId: 'p1', finished: true })
    await open(d)
    expect(screen.getByText('This visit is signed, so no orders can be added to it.')).toBeTruthy()
    expect(screen.queryByLabelText('Search lab tests')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Save as draft' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Back to orders' }))
    expect(screen.getByText('Orders list')).toBeTruthy()
  })
})
