import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../src/test/axe'
import type { FlowsheetDefinition } from '../../src/features/flowsheet/scoring'
import { FLOW_NAMES } from '../src/flows/flowParams'
import { FLOWS } from '../src/flows/registry'
import { StrokeFlowsheetFlow } from '../src/flows/strokeFlowsheet/StrokeFlowsheetFlow'
import { strokeFlowsheetOn } from './strokeFlowsheet'

// W8 part D1: the medical assistant's stroke flowsheet at rooming, with mocked endpoints; nothing is
// sent. MOCK items, not the NIHSS or GCS, except where the contract's lists are checked. Synthetic
// data only (D12).
const MOCK: FlowsheetDefinition[] = [
  {
    kind: 'nihss',
    title: 'NIHSS',
    items: [
      { code: 'mock-a', label: 'mock item A', options: [0, 1, 2].map((value) => ({ value, label: `Score ${value}` })) },
      { code: 'mock-b', label: 'mock item B', options: [0, 1, 2, 3].map((value) => ({ value, label: `Score ${value}` })), notTestable: true },
    ],
  },
  { kind: 'gcs', title: 'GCS', items: [{ code: 'mock-e', label: 'mock item E', options: [1, 2, 3, 4].map((value) => ({ value, label: `Score ${value}` })), notTestable: true }] },
]

const may = vi.hoisted(() => ({ record: true }))
vi.mock('./strokeFlowsheet', async (actual) => ({ ...(await actual<object>()), useMayRecordFlowsheet: () => may.record }))
const api = vi.hoisted(() => ({ getAppointment: vi.fn(), recordFlowsheetEntry: vi.fn(), getNeuroChecks: vi.fn() }))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', async (actual) => ({ ...(await actual<object>()), getAppointment: api.getAppointment }))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({ ...(await actual<object>()), recordFlowsheetEntry: api.recordFlowsheetEntry, getNeuroChecks: api.getNeuroChecks }))

const ENC = '0e000000-0000-4000-8000-0000000000d1'
beforeEach(() => {
  may.record = true
  api.getAppointment.mockResolvedValue({ status: 200, data: { id: 'a1', encounterId: ENC } })
  api.recordFlowsheetEntry.mockResolvedValue({ status: 201, data: { id: 'f1', verification: 'pending' } })
  // The server's clock, by default the same as this device's.
  api.getNeuroChecks.mockImplementation(async () => ({ status: 200, data: { serverTime: new Date().toISOString(), warnings: [] } }))
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

/** null shows the contract's own lists (the flow's default). */
async function show(definitions: FlowsheetDefinition[] | null = MOCK) {
  await act(async () => {
    render(createElement(StrokeFlowsheetFlow, { params: { appointment: 'a1' }, onClose: () => {}, ...(definitions ? { definitions } : {}) } as never))
  })
  await act(async () => new Promise((r) => setTimeout(r, 0)))
}
const tap = async (name: string | RegExp) => act(async () => fireEvent.click(screen.getByRole('button', { name })))
const item = (name: string) => screen.getByRole('group', { name })
const score = (name: string, value: number) => act(async () => fireEvent.click(item(name).querySelectorAll('button[title]')[value]!))

describe('the stroke flowsheet at rooming', () => {
  it('scores each item, reviews every score and the total, and saves as pending verification', async () => {
    await show()
    const review = () => screen.getByRole('button', { name: 'Review NIHSS' }) as HTMLButtonElement
    expect(review().disabled).toBe(true)
    await score('Mock item A', 2)
    expect(screen.getByText('1 to score')).toBeTruthy()
    await tap('Mock item B: not testable')
    await act(async () => fireEvent.change(screen.getByRole('combobox', { name: 'Mock item B: reason not testable' }), { target: { value: 'intubated' } }))
    expect(screen.getByText('2, 1 not testable')).toBeTruthy()
    await tap('Review NIHSS')
    const summary = screen.getByRole('region', { name: 'Review NIHSS' }).textContent
    expect(summary).toContain('Mock item A2')
    expect(summary).toContain('Not testable (intubated)')
    expect(api.recordFlowsheetEntry).not.toHaveBeenCalled()
    await tap('Confirm and save')
    expect(api.recordFlowsheetEntry).toHaveBeenCalledWith(
      ENC,
      { flowsheet: 'nihss', effectiveAt: expect.any(String), total: 2, items: [{ code: 'mock-a', value: 2 }, { code: 'mock-b', notTestable: 'intubated' }] },
      { 'Idempotency-Key': expect.any(String) },
    )
    expect(screen.getByText('NIHSS saved · Pending verification')).toBeTruthy()
  })

  it('Go back returns to the scores as they were; nothing is saved', async () => {
    await show()
    await score('Mock item A', 1)
    await score('Mock item B', 3)
    await tap('Review NIHSS')
    await tap('Go back')
    expect(item('Mock item A').querySelectorAll('button[title]')[1]!.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText('4')).toBeTruthy()
    expect(api.recordFlowsheetEntry).not.toHaveBeenCalled()
  })

  it('needs at least one scored item: all not testable keeps Review off', async () => {
    await show()
    await tap('GCS')
    await tap('Mock item E: not testable')
    await act(async () => fireEvent.change(screen.getByRole('combobox', { name: 'Mock item E: reason not testable' }), { target: { value: 'intubated' } }))
    expect((screen.getByRole('button', { name: 'Review GCS' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows the contract’s lists by default: 15 NIHSS items, names with a capital first letter', async () => {
    await show(null)
    expect(screen.getByRole('region', { name: 'NIHSS items' }).querySelectorAll('fieldset')).toHaveLength(15)
    expect(item('Level of consciousness')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('a visit that isn’t checked in says so, and a role that doesn’t room patients can’t record', async () => {
    api.getAppointment.mockResolvedValue({ status: 200, data: { id: 'a1' } })
    await show()
    expect(screen.getByText(/not checked in yet/)).toBeTruthy()
    cleanup()
    may.record = false
    await show()
    expect(screen.getByText(/Only a medical assistant or a nurse/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Review NIHSS' })).toBeNull()
  })

  it('a retry after a lost answer sends exactly the same request, timed on the server’s clock', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    const T0 = Date.parse('2026-12-17T10:00:00Z')
    vi.setSystemTime(T0)
    // The server's clock is 5 minutes ahead of this device's.
    api.getNeuroChecks.mockResolvedValue({ status: 200, data: { serverTime: new Date(T0 + 5 * 60_000).toISOString(), warnings: [] } })
    api.recordFlowsheetEntry.mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ status: 201, data: { id: 'f1', verification: 'pending' } })
    await show()
    await score('Mock item A', 1)
    await score('Mock item B', 0)
    await tap('Review NIHSS')
    await tap('Confirm and save')
    // A minute passes before the retry.
    vi.setSystemTime(T0 + 60_000)
    await tap('Confirm and save')
    vi.useRealTimers()
    const [first, second] = api.recordFlowsheetEntry.mock.calls as [string, { effectiveAt: string }, { 'Idempotency-Key': string }][]
    expect(second).toEqual(first)
    expect(first![1].effectiveAt).toBe(new Date(T0 + 5 * 60_000).toISOString())
  })
})

// Part D2: the "Stroke flowsheet" action next to Room patient, behind its own flag.
describe('the Stroke flowsheet action', () => {
  it('is off by default and on only when VITE_FEATURE_STROKE_FLOWSHEET is "on"', () => {
    expect(strokeFlowsheetOn({})).toBe(false)
    expect(strokeFlowsheetOn({ VITE_FEATURE_STROKE_FLOWSHEET: 'true' })).toBe(false)
    expect(strokeFlowsheetOn({ VITE_FEATURE_STROKE_FLOWSHEET: 'on' })).toBe(true)
  })

  it('opens its own flow by name, as rooming does', () => {
    expect(FLOW_NAMES).toContain('stroke-flowsheet')
    expect(FLOWS['stroke-flowsheet']).toBe(StrokeFlowsheetFlow)
  })
})

