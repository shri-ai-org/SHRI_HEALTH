import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement, Suspense } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { axeViolations } from '../../src/test/axe'
import { StrokeFlowsheet } from '../src/shri/visit/StrokeFlowsheet'
import { FLOWSHEET_DEFINITIONS, nextCheck, refreshFlowsheet, watchFlowsheet, type FlowsheetAccess, totalLabel, totalOf, warningWording, type FlowsheetDefinition } from './strokeFlowsheet'

// W8 stroke flowsheet, part F1 (#85 7758807707, 7758984629), with mocked endpoints; nothing is
// sent. The item lists below are MOCK items, not the NIHSS or GCS: the real lists wait for a
// confirmed source (#85). Synthetic data only (D12).
const MOCK: FlowsheetDefinition[] = [
  {
    kind: 'nihss',
    title: 'NIHSS',
    items: [
      { code: 'mock-a', label: 'Mock item A', options: [0, 1, 2].map((value) => ({ value, label: `Mock score ${value}` })) },
      { code: 'mock-b', label: 'Mock item B', options: [0, 1, 2, 3].map((value) => ({ value, label: `Mock score ${value}` })), notTestable: true },
    ],
  },
  { kind: 'gcs', title: 'GCS', items: [] },
]
const MD = { enter: true, order: true }
const RN = { enter: true, order: false }

const api = vi.hoisted(() => ({
  checks: new Map<string, Record<string, unknown>>(),
  getNeuroChecks: vi.fn(),
  recordFlowsheetEntry: vi.fn(),
  setNeuroChecks: vi.fn(),
  stopNeuroChecks: vi.fn(),
  entries: [] as Record<string, unknown>[],
  listFlowsheetEntries: vi.fn(),
  verifyFlowsheetEntry: vi.fn(),
  acknowledgeFlowsheetWarning: vi.fn(),
  createFlowsheetSummary: vi.fn(),
  getFlowsheetSummary: vi.fn(),
}))
vi.mock('../../src/api/generated/endpoints/ai/ai', async (actual) => ({
  ...(await actual<object>()),
  createFlowsheetSummary: api.createFlowsheetSummary,
  getFlowsheetSummary: api.getFlowsheetSummary,
}))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  getNeuroChecks: api.getNeuroChecks,
  recordFlowsheetEntry: api.recordFlowsheetEntry,
  setNeuroChecks: api.setNeuroChecks,
  stopNeuroChecks: api.stopNeuroChecks,
  listFlowsheetEntries: api.listFlowsheetEntries,
  verifyFlowsheetEntry: api.verifyFlowsheetEntry,
  acknowledgeFlowsheetWarning: api.acknowledgeFlowsheetWarning,
}))

const T0 = Date.parse('2026-12-17T17:41:00Z')
const PATIENT = '0a000000-0000-4000-8000-0000000000b1'
let seq = 0
/** A fresh encounter per test, so the read cache never carries one test's checks into the next. */
function visit(fields: Record<string, unknown> = {}): string {
  const id = `0e000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`
  api.checks.set(id, {
    encounterId: id,
    status: 'waiting',
    intervalMinutes: 20,
    lastCheckAt: '2026-12-17T17:41:00Z',
    nextDueAt: '2026-12-17T18:01:00Z',
    overdueAt: '2026-12-17T18:11:00Z',
    serverTime: '2026-12-17T17:41:00Z',
    orders: [],
    warnings: [],
    ...fields,
  })
  return id
}

beforeEach(() => {
  vi.stubEnv('VITE_FEATURE_VISIT_WORKSPACE', 'on')
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(T0)
  api.getNeuroChecks.mockImplementation(async (id: string) => ({ status: 200, data: api.checks.get(id) }))
  api.entries = []
  // Each test reads the patient's entries afresh.
  refreshFlowsheet(PATIENT)
  // The server's filter: the score, the window and entered-in-error; newest first.
  api.listFlowsheetEntries.mockImplementation(async (_patientId: string, q: { flowsheet: string; from?: string; includeEnteredInError?: boolean }) => ({
    status: 200,
    data: {
      items: api.entries
        .filter((e) => e.flowsheet === q.flowsheet && (!q.from || String(e.effectiveAt) >= q.from) && (q.includeEnteredInError || e.status === 'final'))
        .sort((a, b) => String(b.effectiveAt).localeCompare(String(a.effectiveAt))),
    },
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  vi.useRealTimers()
  vi.clearAllMocks()
})

async function show(id: string, access: FlowsheetAccess = MD) {
  await act(async () => {
    render(createElement(Suspense, { fallback: null }, createElement(StrokeFlowsheet, { patientId: PATIENT, encounterId: id, definitions: MOCK, access })))
  })
  await settle()
}
/** Let the panel's reads settle (Suspense): the checks, each trend line and the history, in turn. */
async function settle() {
  for (let i = 0; i < 6; i++) await act(async () => new Promise((r) => setTimeout(r, 0)))
}
const tap = async (name: string | RegExp) => act(async () => fireEvent.click(screen.getByRole('button', { name })))
const within = (legend: string) => screen.getByRole('group', { name: legend })

// The contract's own lists (#670, FlowsheetItem's description): code, highest score; GCS lowest to highest.
const CONTRACT_NIHSS: [string, number][] = [
  ['70184-7', 3], ['70185-4', 2], ['70186-2', 2], ['70187-0', 2], ['70188-8', 3], ['70189-6', 3], ['70190-4', 4], ['70967-5', 4],
  ['70191-2', 4], ['70968-3', 4], ['70192-0', 2], ['70193-8', 2], ['70194-6', 3], ['70195-3', 2], ['70196-1', 2],
]
const CONTRACT_GCS: [string, number, number][] = [['9267-6', 1, 4], ['9270-0', 1, 5], ['9268-4', 1, 6]]
const NOT_TESTABLE_NIHSS = ['70190-4', '70967-5', '70191-2', '70968-3', '70192-0', '70195-3']

describe('warning wording follows the numbers', () => {
  const reading = (total: number, effectiveAt: string) => ({ total, effectiveAt }) as never
  const t = (iso: string) => iso.slice(11, 16)
  it('NIHSS going up is worse', () => {
    const w = warningWording({ flowsheet: 'nihss', best: reading(5, '2026-12-23T09:00:00Z'), latest: reading(9, '2026-12-23T10:00:00Z') }, t)
    expect(w.headline).toBe('NIHSS worse: up 4 points from the visit’s best')
    expect(w.detail).toBe('Best so far 5 (lowest) at 09:00 · now 9 at 10:00')
  })
  it('NIHSS going down is better, never "up"', () => {
    const w = warningWording({ flowsheet: 'nihss', best: reading(14, '2026-12-23T09:00:00Z'), latest: reading(5, '2026-12-23T10:00:00Z') }, t)
    expect(w.headline).toBe('NIHSS better: down 9 points from the visit’s best')
  })
  it('GCS going down is worse, and equal totals say unchanged', () => {
    expect(warningWording({ flowsheet: 'gcs', best: reading(15, '2026-12-23T09:00:00Z'), latest: reading(13, '2026-12-23T10:00:00Z') }, t).headline).toBe('GCS worse: down 2 points from the visit’s best')
    expect(warningWording({ flowsheet: 'gcs', best: reading(14, '2026-12-23T09:00:00Z'), latest: reading(15, '2026-12-23T10:00:00Z') }, t).headline).toBe('GCS better: up 1 point from the visit’s best')
    expect(warningWording({ flowsheet: 'nihss', best: reading(6, '2026-12-23T09:00:00Z'), latest: reading(6, '2026-12-23T10:00:00Z') }, t).headline).toBe('NIHSS unchanged from the visit’s best')
  })
})

describe('the item lists, as the contract gives them', () => {
  const [nihss, gcs] = FLOWSHEET_DEFINITIONS
  const range = (i: { options: { value: number }[] }) => [i.options[0]!.value, i.options.at(-1)!.value]
  it('NIHSS: 15 items, each code with its highest score; only the motor items, limb ataxia and dysarthria can be not testable', () => {
    expect(nihss!.items).toHaveLength(15)
    expect(nihss!.items.map((i) => [i.code, range(i)[1]])).toEqual(CONTRACT_NIHSS)
    expect(nihss!.items.filter((i) => i.notTestable).map((i) => i.code)).toEqual(NOT_TESTABLE_NIHSS)
  })
  it('GCS: 3 items, each from its lowest to its highest score, all of which can be not testable', () => {
    expect(gcs!.items).toHaveLength(3)
    expect(gcs!.items.map((i) => [i.code, ...range(i)])).toEqual(CONTRACT_GCS)
    expect(gcs!.items.every((i) => i.notTestable)).toBe(true)
  })
})

describe('the live total', () => {
  it('adds the scores, and says how many items couldn’t be tested instead of a plain total', () => {
    const def = MOCK[0]!
    expect(totalLabel(totalOf(def, { 'mock-a': { value: 2 }, 'mock-b': { value: 3 } }))).toBe('5')
    const partial = totalOf(def, { 'mock-a': { value: 2 }, 'mock-b': { notTestable: 'intubated' } })
    expect(totalLabel(partial)).toBe('2, 1 not testable')
    expect(partial.complete).toBe(false)
    expect(partial.allAnswered).toBe(true)
    // At least one item needs a score.
    expect(totalOf(def, { 'mock-a': { notTestable: 'intubated' }, 'mock-b': { notTestable: 'intubated' } }).allAnswered).toBe(false)
  })
})

describe('the next-check timer', () => {
  const base = { encounterId: 'e', status: 'waiting' as const, warnings: [], nextDueAt: '2026-12-17T18:01:00Z', overdueAt: '2026-12-17T18:11:00Z', serverTime: '2026-12-17T17:41:00Z', orders: [], skewMs: 0 }
  it('counts down, turns amber at nextDueAt and red at overdueAt, on the server’s clock', () => {
    expect(nextCheck(base, T0)).toEqual({ tone: 'norm', text: 'Next check due in 20 min' })
    expect(nextCheck(base, Date.parse('2026-12-17T18:03:00Z'))).toEqual({ tone: 'warn', text: 'Check due 2 min ago' })
    expect(nextCheck(base, Date.parse('2026-12-17T18:12:00Z'))).toEqual({ tone: 'crit', text: 'Check overdue by 11 min' })
    // This device's clock is 5 minutes slow: the server's time counts.
    expect(nextCheck({ ...base, skewMs: 5 * 60_000 }, T0).text).toBe('Next check due in 15 min')
  })
})

describe('the stroke flowsheet panel', () => {
  it('shows the timer, reviews every item and the total, and saves all at once on Confirm and save', async () => {
    api.recordFlowsheetEntry.mockResolvedValue({ status: 201, data: {} })
    const id = visit()
    await show(id)
    expect(screen.getByRole('status').textContent).toContain('Next check due in 20 min')
    const review = () => screen.getByRole('button', { name: 'Review NIHSS' }) as HTMLButtonElement
    expect(review().disabled).toBe(true)
    await act(async () => fireEvent.click(within('Mock item A').querySelectorAll('button')[2]!))
    expect(screen.getByText(/1 to score/)).toBeTruthy()
    await tap('Mock item B: not testable')
    // Not an answer until its reason is chosen.
    expect(screen.getByText(/1 to score/)).toBeTruthy()
    await act(async () => fireEvent.change(screen.getByRole('combobox', { name: 'Mock item B: reason not testable' }), { target: { value: 'intubated' } }))
    expect(screen.getByText('2, 1 not testable')).toBeTruthy()
    await tap('Review NIHSS')
    // Nothing is saved until the review is confirmed.
    expect(api.recordFlowsheetEntry).not.toHaveBeenCalled()
    const summary = screen.getByRole('region', { name: 'Review NIHSS' }).textContent
    expect(summary).toContain('Mock item A2')
    expect(summary).toContain('Not testable (intubated)')
    expect(summary).toContain('Total2, 1 not testable')
    await tap('Confirm and save')
    expect(api.recordFlowsheetEntry).toHaveBeenCalledWith(
      id,
      {
        flowsheet: 'nihss',
        effectiveAt: new Date(T0).toISOString(),
        total: 2,
        items: [
          { code: 'mock-a', display: 'Mock item A', value: 2 },
          { code: 'mock-b', display: 'Mock item B', notTestable: 'intubated' },
        ],
      },
      { 'Idempotency-Key': expect.any(String) },
    )
    expect(screen.getByText('NIHSS saved: 2, 1 not testable.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('MD and APP set the interval and stop the checks with a reason', async () => {
    api.setNeuroChecks.mockResolvedValue({ status: 200, data: {} })
    api.stopNeuroChecks.mockResolvedValue({ status: 200, data: {} })
    const id = visit()
    await show(id)
    await act(async () => fireEvent.change(screen.getByRole('combobox', { name: 'Check every' }), { target: { value: '30' } }))
    await tap('Change interval')
    expect(api.setNeuroChecks).toHaveBeenCalledWith(id, { intervalMinutes: 30 }, { 'Idempotency-Key': expect.any(String) })
    await tap('Stop checks')
    expect((screen.getByRole('button', { name: 'Stop' }) as HTMLButtonElement).disabled).toBe(true)
    await act(async () => fireEvent.change(screen.getByRole('textbox', { name: 'Reason for stopping' }), { target: { value: 'Patient transferred' } }))
    await tap('Stop')
    expect(api.stopNeuroChecks).toHaveBeenCalledWith(id, { reason: 'Patient transferred' }, { 'Idempotency-Key': expect.any(String) })
  })

  it('others see the timer and may record, but can’t set or stop the checks', async () => {
    await show(visit({ status: 'overdue' }), RN)
    expect(screen.queryByRole('button', { name: 'Change interval' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Stop checks' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Review NIHSS' })).toBeTruthy()
  })

  it('says plainly when the role may not act (403)', async () => {
    api.setNeuroChecks.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'x', status: 403, code: 'permission-denied' } as never, new Headers()))
    await show(visit({ status: 'not-ordered', intervalMinutes: undefined }))
    expect(screen.getByRole('status').textContent).toContain('No neuro checks ordered')
    await tap('Start checks')
    expect(screen.getByRole('alert').textContent).toBe('Your role can’t do this for this visit.')
  })

  it('a score whose item list isn’t confirmed yet says so instead of offering made-up items', async () => {
    await show(visit())
    await tap('GCS')
    expect(screen.getByText(/GCS item list is waiting for clinical confirmation/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Review GCS' })).toBeNull()
  })

  it('shows nothing with the flag off', async () => {
    vi.stubEnv('VITE_FEATURE_VISIT_WORKSPACE', '')
    await show(visit())
    expect(screen.queryByText('Stroke flowsheet')).toBeNull()
  })

  it('Go back returns to the scores as they were, and nothing is saved', async () => {
    await show(visit())
    await act(async () => fireEvent.click(within('Mock item A').querySelectorAll('button')[1]!))
    await act(async () => fireEvent.click(within('Mock item B').querySelectorAll('button[title]')[3]!))
    await tap('Review NIHSS')
    await tap('Go back')
    expect(screen.queryByRole('region', { name: 'Review NIHSS' })).toBeNull()
    expect(within('Mock item A').querySelectorAll('button')[1]!.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText('4')).toBeTruthy()
    expect(api.recordFlowsheetEntry).not.toHaveBeenCalled()
  })

  // Vimal's review of #674 (7761095710).
  it('the interval defaults to 30 minutes when none is set', async () => {
    await show(visit({ status: 'not-ordered', intervalMinutes: undefined }))
    expect((screen.getByRole('combobox', { name: 'Check every' }) as HTMLSelectElement).value).toBe('30')
  })

  it('a retry after a lost answer sends the same Idempotency-Key, and effectiveAt is on the server’s clock', async () => {
    api.recordFlowsheetEntry.mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ status: 201, data: {} })
    // The server's clock is 5 minutes ahead of this device's.
    const id = visit({ serverTime: new Date(T0 + 5 * 60_000).toISOString() })
    await show(id)
    await act(async () => fireEvent.click(within('Mock item A').querySelectorAll('button[title]')[1]!))
    await act(async () => fireEvent.click(within('Mock item B').querySelectorAll('button[title]')[0]!))
    await tap('Review NIHSS')
    await tap('Confirm and save')
    // A minute passes before the retry: the request must still be exactly the same (#674, 7766173189).
    vi.setSystemTime(T0 + 60_000)
    await tap('Confirm and save')
    const [first, second] = api.recordFlowsheetEntry.mock.calls as [string, { effectiveAt: string }, { 'Idempotency-Key': string }][]
    expect(second![2]['Idempotency-Key']).toBe(first![2]['Idempotency-Key'])
    expect(second![1]).toEqual(first![1])
    expect(first![1].effectiveAt).toBe(new Date(T0 + 5 * 60_000).toISOString())
  })
})

// Part B-a: the trend with pending entries, the history with verifications, one-tap Verify, and red warnings.
let eseq = 0
/** A synthetic entry; minutes before T0. */
function entry(minutesAgo: number, total: number, fields: Record<string, unknown> = {}) {
  const id = `fe-${++eseq}`
  api.entries.push({
    id,
    patientId: PATIENT,
    encounterId: 'e',
    flowsheet: 'nihss',
    effectiveAt: new Date(T0 - minutesAgo * 60_000).toISOString(),
    total,
    totalComplete: true,
    items: [],
    recordedBy: { id: 's-ma', displayName: 'Test Assistant' },
    status: 'final',
    version: `W/"${id}"`,
    verification: 'verified',
    ...fields,
  })
  return id
}
const VERIFIER = { enter: true, order: false, verify: true }

describe('the trend, the history and the warnings (part B-a)', () => {
  it('pending entries are hollow and labelled, the window is on the server’s clock, and a change the server can’t compare says so', async () => {
    entry(120, 8)
    entry(60, 6, { comparable: false })
    entry(10, 7, { verification: 'pending' })
    entry(60 * 10, 12)
    // The server's clock is 5 minutes ahead of this device's.
    await show(visit({ serverTime: new Date(T0 + 5 * 60_000).toISOString() }))
    expect(api.listFlowsheetEntries).toHaveBeenCalledWith(PATIENT, expect.objectContaining({ flowsheet: 'nihss', from: new Date(T0 + 5 * 60_000 - 6 * 3_600_000).toISOString() }))
    const trend = screen.getByRole('img', { name: 'NIHSS trend: 3 checks, from 8 to 7, 1 pending' })
    expect(trend.querySelectorAll('circle[data-pending]')).toHaveLength(1)
    expect(screen.getByRole('region', { name: 'Trend' }).textContent).toContain('Latest 7 · pending')
    expect(screen.getByText('+1 since the last check')).toBeTruthy()
    cleanup()
    api.entries = []
    refreshFlowsheet(PATIENT)
    entry(120, 8)
    entry(10, 6, { comparable: false })
    await show(visit())
    expect(screen.getByText('not comparable (different items tested)')).toBeTruthy()
  })

  it('the history shows pending, verified, corrected and entered-in-error entries; RN, MD and APP verify in one tap', async () => {
    api.verifyFlowsheetEntry.mockResolvedValue({ status: 200, data: {} })
    const pending = entry(10, 7, { verification: 'pending' })
    entry(30, 5, { verifiedBy: { id: 's-rn', displayName: 'Test Nurse' }, verifiedAt: new Date(T0 - 20 * 60_000).toISOString() })
    entry(50, 9, { correctedByEntryId: 'x', status: 'entered-in-error', statusReason: 'Scored the wrong side' })
    entry(70, 4, { status: 'entered-in-error', statusReason: 'Wrong chart' })
    await show(visit(), VERIFIER)
    const rows = screen.getByRole('region', { name: 'NIHSS history' }).querySelectorAll('li')
    expect(rows).toHaveLength(4)
    expect(rows[0]!.textContent).toContain('Pending verification')
    expect(rows[1]!.textContent).toContain('Verified by Test Nurse')
    expect(rows[2]!.textContent).toContain('Corrected · Reason: Scored the wrong side')
    expect(rows[3]!.textContent).toContain('Entered in error · Reason: Wrong chart')
    await act(async () => fireEvent.click(rows[0]!.querySelector('button')!))
    expect(api.verifyFlowsheetEntry).toHaveBeenCalledWith(pending, { 'If-Match': `W/"${pending}"`, 'Idempotency-Key': expect.any(String) })
    expect(await axeViolations()).toEqual([])
  })

  it('no Verify for a role that may not verify', async () => {
    entry(10, 7, { verification: 'pending' })
    await show(visit(), { enter: true, order: false, verify: false })
    expect(screen.getByRole('region', { name: 'NIHSS history' }).querySelector('button')).toBeNull()
  })

  it('a warning stays red until the server sends acknowledgedAt or withdrawnAt', async () => {
    const reading = (total: number, minutesAgo: number, verification = 'verified') => ({ entryId: 'r', total, effectiveAt: new Date(T0 - minutesAgo * 60_000).toISOString(), verification })
    const raised = { id: 'w1', flowsheet: 'nihss', rule: 'nihss-rise', best: reading(3, 60), latest: reading(7, 5, 'pending'), change: 4, threshold: 4, raisedAt: new Date(T0).toISOString() }
    await show(visit({ warnings: [raised, { ...raised, id: 'w2', acknowledgedAt: new Date(T0).toISOString() }, { ...raised, id: 'w3', withdrawnAt: new Date(T0).toISOString() }] }))
    const list = screen.getByRole('list', { name: 'Warnings' })
    expect(list.querySelectorAll('li')).toHaveLength(1)
    expect(list.textContent).toContain('NIHSS worse: up 4 points from the visit’s best')
    expect(list.textContent).toContain('(pending)')
  })

  it('a retried Verify sends the same Idempotency-Key', async () => {
    api.verifyFlowsheetEntry.mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ status: 200, data: {} })
    entry(10, 7, { verification: 'pending' })
    await show(visit(), VERIFIER)
    const button = () => screen.getByRole('region', { name: 'NIHSS history' }).querySelector('button')!
    await act(async () => fireEvent.click(button()))
    await settle()
    await act(async () => fireEvent.click(button()))
    const [first, second] = api.verifyFlowsheetEntry.mock.calls as [string, Record<string, string>][]
    expect(second).toEqual(first)
  })
})

// Part C: Acknowledge, the live fallback and the AI summary.
const DOCTOR = { enter: true, order: true, verify: true, summary: true, acknowledge: true }
describe('acknowledging warnings, the live fallback and the AI summary (part C)', () => {
  const reading = (total: number, minutesAgo: number) => ({ entryId: 'r', total, effectiveAt: new Date(T0 - minutesAgo * 60_000).toISOString(), verification: 'verified' })
  const raised = { id: 'w1', flowsheet: 'nihss', rule: 'nihss-rise', best: reading(3, 60), latest: reading(7, 5), change: 4, threshold: 4, raisedAt: new Date(T0).toISOString() }

  it('MD and APP acknowledge a red warning; a nurse sees it without the button', async () => {
    api.acknowledgeFlowsheetWarning.mockResolvedValue({ status: 200, data: {} })
    await show(visit({ warnings: [raised] }), DOCTOR)
    await tap('Acknowledge')
    expect(api.acknowledgeFlowsheetWarning).toHaveBeenCalledWith('w1', { 'Idempotency-Key': expect.any(String) })
    cleanup()
    await show(visit({ warnings: [raised] }), VERIFIER)
    expect(screen.getByRole('list', { name: 'Warnings' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Acknowledge' })).toBeNull()
  })

  it('while the live stream is down, the checks are read every 15 seconds and the panel refreshes only when entriesChangedAt moves', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    const changedAt = ['t1', 't1', 't2']
    api.getNeuroChecks.mockImplementation(async () => ({ status: 200, data: { entriesChangedAt: changedAt.shift() ?? 't2' } }))
    const onChange = vi.fn()
    // No EventSource in the test: the stream counts as down from the start.
    const stop = watchFlowsheet('e-live', PATIENT, onChange)
    await act(async () => {})
    await act(async () => vi.advanceTimersByTime(15_000))
    expect(onChange).not.toHaveBeenCalled()
    await act(async () => vi.advanceTimersByTime(15_000))
    expect(onChange).toHaveBeenCalledTimes(1)
    stop()
  })

  it('while the stream is up, the three flowsheet events for this visit refresh the panel; another visit’s are ignored', async () => {
    const listeners: Record<string, (e: Event) => void> = {}
    class FakeSource { onopen: (() => void) | null = null; onerror: (() => void) | null = null; addEventListener(n: string, f: (e: Event) => void) { listeners[n] = f } close() {} }
    vi.stubGlobal('EventSource', FakeSource)
    const onChange = vi.fn()
    const stop = watchFlowsheet('e-live', PATIENT, onChange)
    const send = (name: string, encounterId: string) => listeners[name]!({ data: JSON.stringify({ encounterId }) } as unknown as Event)
    send('flowsheet.entry-saved', 'e-live')
    send('flowsheet.entry-verified', 'e-live')
    send('flowsheet.updated', 'e-live')
    send('flowsheet.updated', 'e-other')
    expect(onChange).toHaveBeenCalledTimes(3)
    expect(listeners['encounter.flowsheet-updated']).toBeUndefined()
    stop()
    vi.unstubAllGlobals()
  })

  it('the AI summary is the backend’s, for MD and APP only, and hidden where AI is off', async () => {
    api.createFlowsheetSummary.mockResolvedValueOnce({ status: 202, data: { id: 'op1', status: 'succeeded', result: { type: 'FlowsheetSummary', id: 's1' } } })
    api.getFlowsheetSummary.mockResolvedValue({ status: 200, data: { id: 's1', statements: [{ text: 'NIHSS 7 at 17:36, up from 3 at 16:41.', readings: [{ entryId: 'fe1', total: 3, effectiveAt: '2026-12-21T00:41:00Z', verification: 'verified' }, { entryId: 'fe2', total: 7, effectiveAt: '2026-12-21T01:36:00Z', verification: 'verified' }] }], insufficientEvidence: false, aiGenerated: true, label: 'AI summary — research use only' } })
    await show(visit(), DOCTOR)
    await tap('Summarize the trend')
    await settle()
    const card = screen.getByRole('region', { name: 'AI summary' })
    expect(card.textContent).toContain('Research use only, not for diagnosis.')
    expect(card.textContent).toContain('NIHSS 7 at 17:36, up from 3 at 16:41.')
    expect(card.textContent).toMatch(/Based on 3 at .+, 7 at /)
    cleanup()
    api.createFlowsheetSummary.mockRejectedValueOnce(new ApiError({ type: 'about:blank', title: 'x', status: 409, code: 'feature-disabled' } as never, new Headers()))
    await show(visit(), DOCTOR)
    await tap('Summarize the trend')
    await settle()
    expect(screen.queryByRole('region', { name: 'AI summary' })).toBeNull()
    cleanup()
    await show(visit(), VERIFIER)
    expect(screen.queryByRole('region', { name: 'AI summary' })).toBeNull()
  })
})

