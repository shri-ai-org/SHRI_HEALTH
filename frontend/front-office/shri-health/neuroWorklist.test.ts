import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { NeuroCheckWorklistItem } from '../../src/api/generated/model'
import { axeViolations } from '../../src/test/axe'
import { NeuroChecksPage } from '../src/pages/NeuroChecksPage'
import { StrokeFlowsheetFlow } from '../src/flows/strokeFlowsheet/StrokeFlowsheetFlow'
import { dueCount, dueText, loadNeuroWorklist, resetNeuroWorklist, serverNowOf } from './neuroWorklist'

// The neuro checks worklist (#635 section B item 3, #758) with mocked endpoints; nothing is sent.
// Synthetic data only (D12): invented names, made-up IDs.
const who = vi.hoisted(() => ({ roles: ['MA'] as string[] }))
vi.mock('../../src/api/session', async (actual) => ({
  ...(await actual<object>()),
  useSession: () => ({ state: { status: 'signed-in', session: { user: { roles: who.roles } } } }),
}))
const api = vi.hoisted(() => ({ listNeuroCheckWorklist: vi.fn(), getNeuroChecks: vi.fn(), getAppointment: vi.fn() }))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  listNeuroCheckWorklist: api.listNeuroCheckWorklist,
  getNeuroChecks: api.getNeuroChecks,
}))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', async (actual) => ({ ...(await actual<object>()), getAppointment: api.getAppointment }))
const live = vi.hoisted(() => ({ listeners: new Map<string, () => void>(), removed: 0 }))
vi.mock('./scheduling', async (actual) => ({
  ...(await actual<object>()),
  loadAppointments: async () => undefined,
  loadRecentPatients: async () => undefined,
  onLiveEvents: (types: readonly string[], listener: () => void) => {
    for (const t of types) live.listeners.set(t, listener)
    return () => {
      live.removed += 1
      live.listeners.clear()
    }
  },
}))

const NOW = '2026-12-17T18:00:00Z'
function item(n: number, over: Partial<NeuroCheckWorklistItem> = {}): NeuroCheckWorklistItem {
  return {
    encounterId: `0e000000-0000-4000-8000-00000000000${n}`,
    patientId: `0a000000-0000-4000-8000-00000000000${n}`,
    patientName: `Test Patient${n}`,
    facilityId: '0f000000-0000-4000-8000-000000000001',
    visitStep: 'roomed',
    status: 'waiting',
    pendingVerification: 0,
    openWarnings: 0,
    ...over,
  }
}
const ROWS = [
  item(1, { status: 'overdue', intervalMinutes: 15, nextDueAt: '2026-12-17T17:50:00Z', visitStep: 'under-observation', roomName: 'Obs 1', openWarnings: 1, pendingVerification: 2, lastNihss: { entryId: 'e1', total: 4, effectiveAt: '2026-12-17T17:35:00Z', verification: 'pending' } }),
  item(2, { status: 'waiting', intervalMinutes: 30, nextDueAt: '2026-12-17T18:12:00Z', lastGcs: { entryId: 'e2', total: 15, effectiveAt: '2026-12-17T17:42:00Z', verification: 'verified' } }),
  item(3, { status: 'not-ordered', visitStep: 'checked-in' }),
]

function Where() {
  const loc = useLocation()
  return createElement('output', { 'data-testid': 'where' }, loc.search)
}
function page() {
  return render(
    createElement(MemoryRouter, { initialEntries: ['/patients/neuro-checks'] },
      createElement(Routes, null, createElement(Route, { path: '/patients/neuro-checks', element: createElement('div', null, createElement(NeuroChecksPage), createElement(Where)) }))),
  )
}

// The data table measures itself (ResponsiveTable); jsdom has no ResizeObserver.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', NoResize)
  who.roles = ['MA']
  resetNeuroWorklist()
  vi.stubEnv('VITE_FEATURE_STROKE_FLOWSHEET', 'on')
  api.listNeuroCheckWorklist.mockResolvedValue({ status: 200, data: { items: ROWS, serverTime: NOW } })
  api.getNeuroChecks.mockResolvedValue({ status: 200, data: { serverTime: new Date().toISOString(), warnings: [] } })
})
afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('the neuro checks worklist (#758)', () => {
  it('reads every page of the list', async () => {
    api.listNeuroCheckWorklist
      .mockResolvedValueOnce({ status: 200, data: { items: [ROWS[0]], serverTime: NOW, nextCursor: 'b2s' } })
      .mockResolvedValueOnce({ status: 200, data: { items: [ROWS[1], ROWS[2]], serverTime: NOW } })
    const list = await loadNeuroWorklist()
    expect(list.items.map((i) => i.patientName)).toEqual(['Test Patient1', 'Test Patient2', 'Test Patient3'])
    expect(api.listNeuroCheckWorklist.mock.calls).toEqual([[{ limit: 100 }], [{ limit: 100, cursor: 'b2s' }]])
  })

  it('says when the next check is due against the server clock, and counts those due', () => {
    const server = Date.parse(NOW)
    expect(dueText('2026-12-17T18:08:00Z', server)).toBe('in 8 min')
    expect(dueText(NOW, server)).toBe('due now')
    expect(dueText('2026-12-17T17:48:00Z', server)).toBe('12 min late')
    // Live test 28 Dec: a 4-day-old check read "5500 min late".
    expect(dueText(new Date(server - 5500 * 60000).toISOString(), server)).toBe('3 days 19 hr late')
    expect(dueText(new Date(server - 125 * 60000).toISOString(), server)).toBe('2 hr 5 min late')
    expect(dueText(new Date(server - 60 * 60000).toISOString(), server)).toBe('1 hr late')
    expect(dueText(new Date(server - 1440 * 60000).toISOString(), server)).toBe('1 day late')
    expect(dueText(new Date(server + 90 * 60000).toISOString(), server)).toBe('in 1 hr 30 min')
    expect(dueText(undefined, server)).toBeUndefined()
    expect(serverNowOf({ items: [], serverTime: NOW }, 1000, 61000)).toBe(server + 60000)
    expect(dueCount({ items: [ROWS[0], item(4, { status: 'late' }), ROWS[1]], serverTime: NOW })).toBe(2)
  })

  it('lists the visits in the server order with their step, room, check and what needs attention', async () => {
    page()
    const rows = await screen.findAllByRole('row')
    const text = rows.map((r) => r.textContent ?? '')
    expect(text[1]).toContain('Test Patient1')
    expect(text[1]).toContain('Under observation · Obs 1')
    expect(text[1]).toContain('Overdue')
    expect(text[1]).toContain('Every 15 min')
    expect(text[1]).toContain('10 min late')
    expect(text[1]).toContain('NIHSS 4')
    expect(text[1]).toContain('1 warning')
    expect(text[1]).toContain('2 to verify')
    expect(text[2]).toContain('GCS 15')
    expect(text[3]).toContain('No checks ordered')
    expect(screen.getByRole('link', { name: /Neuro checks/ })).toHaveTextContent('1')
    expect(await axeViolations(document.body)).toEqual([])
  })

  it('opens the flowsheet straight from the visit for an MA, and never for a doctor', async () => {
    page()
    const buttons = await screen.findAllByRole('button', { name: 'Flowsheet' })
    fireEvent.click(buttons[0]!)
    expect(screen.getByTestId('where').textContent).toBe(`?flow=stroke-flowsheet&encounter=${ROWS[0]!.encounterId}`)
    cleanup()
    resetNeuroWorklist()
    who.roles = ['MD']
    page()
    await screen.findAllByRole('row')
    expect(screen.queryByRole('button', { name: 'Flowsheet' })).toBeNull()
  })

  it('reads again on a flowsheet or visit event while on screen, and stops listening when it leaves', async () => {
    page()
    await screen.findAllByRole('row')
    expect(api.listNeuroCheckWorklist).toHaveBeenCalledTimes(1)
    expect([...live.listeners.keys()]).toEqual(expect.arrayContaining(['flowsheet.entry-saved', 'flowsheet.entry-verified', 'appointment.checked-out', 'encounter.closed']))
    await act(async () => live.listeners.get('flowsheet.entry-saved')!())
    expect(api.listNeuroCheckWorklist).toHaveBeenCalledTimes(2)
    cleanup()
    expect(live.listeners.size).toBe(0)
  })

  it('says so when the list could not be read, and reads again on Try again', async () => {
    api.listNeuroCheckWorklist.mockResolvedValueOnce({ status: 500, data: {} })
    page()
    expect(await screen.findByRole('alert')).toHaveTextContent('Try again')
    expect(screen.queryByText('No neuro checks to do')).toBeNull()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Try again' })))
    expect((await screen.findAllByText('Test Patient1')).length).toBeGreaterThan(0)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows an empty state, and nothing at all with the switch off or for the front desk', async () => {
    api.listNeuroCheckWorklist.mockResolvedValue({ status: 200, data: { items: [], serverTime: NOW } })
    page()
    expect(await screen.findByText('No neuro checks to do')).toBeInTheDocument()
    cleanup()
    resetNeuroWorklist()
    vi.clearAllMocks()
    who.roles = ['FD']
    page()
    expect(screen.queryByRole('link', { name: /Neuro checks/ })).toBeNull()
    expect(api.listNeuroCheckWorklist).not.toHaveBeenCalled()
    cleanup()
    who.roles = ['MA']
    vi.stubEnv('VITE_FEATURE_STROKE_FLOWSHEET', '')
    page()
    expect(api.listNeuroCheckWorklist).not.toHaveBeenCalled()
  })

  it('the flowsheet opened from the worklist reads the visit, not an appointment', async () => {
    await act(async () => {
      render(createElement(StrokeFlowsheetFlow, { params: { encounter: ROWS[0]!.encounterId }, onClose: () => {} } as never))
    })
    await act(async () => new Promise((r) => setTimeout(r, 0)))
    expect(screen.getByRole('button', { name: 'Review NIHSS' })).toBeInTheDocument()
    expect(api.getNeuroChecks).toHaveBeenCalledWith(ROWS[0]!.encounterId)
    expect(api.getAppointment).not.toHaveBeenCalled()
  })
})
