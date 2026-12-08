import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import type { ChartAnswer, LabTrend, SuggestedAction } from '../../src/api/generated/model'
import { actionView, askAssistant, askCopilot, routeForAnswerLink, shownBlocks, citedStatements, copilotOutcome, copilotSuggestions, POLL_LIMIT, seriesFromLabTrend } from './copilot'

// The Copilot's data layer (#491): the intent goes with the question, each refusal is its own
// outcome, the answer is polled with a limit, and the lab trend is read from the stored values.

const api = vi.hoisted(() => ({ create: vi.fn(), answer: vi.fn(), suggested: vi.fn(), operation: vi.fn(), createA: vi.fn(), answerA: vi.fn() }))
vi.mock('../../src/api/generated/endpoints/ai/ai', () => ({
  createChartQuestion: api.create,
  getChartAnswer: api.answer,
  listSuggestedQuestions: api.suggested,
  createAssistantQuestion: api.createA,
  getAssistantAnswer: api.answerA,
}))
vi.mock('../../src/api/generated/endpoints/platform/platform', () => ({ getOperation: api.operation }))

const problem = (status: number, code: string, extra: object = {}) => new ApiError({ type: 'about:blank', title: code, status, code, ...extra } as never, new Headers())
const op = (status: string, result?: { id: string }) => ({ data: { id: 'op1', kind: 'ai.chart-question', status, ...(result ? { result: { type: 'chart-answer', ...result } } : {}) } })
const ANSWER = { id: 'a1', patientId: 'p1', statements: [], insufficientEvidence: true } as unknown as ChartAnswer
const Q = { question: 'How is the HbA1c trending?', intent: 'lab-trend' as const, pageType: 'chart' as const, patientId: 'p1' }

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset())
})

describe('askCopilot', () => {
  it('sends the intent in the body, waits for the operation and reads the answer', async () => {
    api.create.mockResolvedValue(op('running'))
    api.operation.mockResolvedValueOnce(op('succeeded', { id: 'a1' }))
    api.answer.mockResolvedValue({ data: ANSWER })
    const out = await askCopilot({ ...Q, encounterId: 'e1' }, async () => undefined)
    expect(out).toEqual({ kind: 'ok', answer: ANSWER })
    expect(api.create.mock.calls[0][0]).toEqual({ question: Q.question, pageType: 'chart', patientId: 'p1', encounterId: 'e1', intent: 'lab-trend' })
    expect(api.create.mock.calls[0][1]['Idempotency-Key']).toBeTruthy()
    expect(api.answer).toHaveBeenCalledWith('a1')
  })

  it('leaves out a free-text intent', async () => {
    api.create.mockResolvedValue(op('succeeded', { id: 'a1' }))
    api.answer.mockResolvedValue({ data: ANSWER })
    await askCopilot({ ...Q, intent: 'free-text' })
    expect(api.create.mock.calls[0][0]).not.toHaveProperty('intent')
  })

  it('stops waiting after the limit and says it timed out', async () => {
    api.create.mockResolvedValue(op('queued'))
    api.operation.mockResolvedValue(op('running'))
    const wait = vi.fn(async () => undefined)
    expect(await askCopilot(Q, wait)).toEqual({ kind: 'timeout' })
    expect(wait).toHaveBeenCalledTimes(POLL_LIMIT)
  })

  it('a failed operation is "unavailable"', async () => {
    api.create.mockResolvedValue(op('failed'))
    expect(await askCopilot(Q)).toEqual({ kind: 'unavailable' })
  })

  it('maps a refusal to its outcome', async () => {
    api.create.mockRejectedValue(problem(403, 'break-glass-required'))
    expect(await askCopilot(Q)).toEqual({ kind: 'restricted' })
  })
})

describe('copilotOutcome', () => {
  it('tells a role switched off from a restricted chart, and names the switch', () => {
    expect(copilotOutcome(problem(403, 'permission-denied'))).toEqual({ kind: 'switched-off' })
    expect(copilotOutcome(problem(403, 'break-glass-required'))).toEqual({ kind: 'restricted' })
    expect(copilotOutcome(problem(409, 'feature-disabled', { feature: 'order-suggestion' }))).toEqual({ kind: 'feature-disabled', feature: 'order-suggestion' })
    expect(copilotOutcome(problem(409, 'feature-disabled'))).toEqual({ kind: 'feature-disabled' })
    expect(copilotOutcome(problem(404, 'not-found'))).toEqual({ kind: 'not-found' })
    expect(copilotOutcome(problem(422, 'validation-failed'))).toEqual({ kind: 'invalid' })
    expect(copilotOutcome(problem(429, 'rate-limited'))).toEqual({ kind: 'rate-limited' })
    expect(copilotOutcome(problem(503, 'ai-unavailable'))).toEqual({ kind: 'unavailable' })
    expect(copilotOutcome(new Error('offline'))).toEqual({ kind: 'error' })
  })
})

describe('copilotSuggestions', () => {
  it('uses each suggestion’s intent, or free text from an older list', async () => {
    api.suggested.mockResolvedValueOnce({ data: { pageType: 'chart', questions: ['a'], suggestions: [{ question: 'a', intent: 'care-gaps' }] } })
    expect(await copilotSuggestions('chart')).toEqual([{ question: 'a', intent: 'care-gaps' }])
    api.suggested.mockResolvedValueOnce({ data: { pageType: 'chart', questions: ['b'] } })
    expect(await copilotSuggestions('chart')).toEqual([{ question: 'b', intent: 'free-text' }])
  })
})

describe('the answer’s parts', () => {
  it('shows only cited statements as facts', () => {
    const answer = { statements: [{ sequence: 1, text: 'cited', sources: [{ resourceType: 'Observation', resourceId: 'o1' }] }, { sequence: 2, text: 'uncited', sources: [] }] } as unknown as ChartAnswer
    expect(citedStatements(answer).map((s) => s.text)).toEqual(['cited'])
  })

  it('reads the lab trend from the stored values, flags and range', () => {
    const t: LabTrend = {
      labCode: '4548-4',
      display: 'Hemoglobin A1c',
      points: [
        { observationId: 'o1', effectiveAt: '2025-01-10T16:00:00Z', value: '6.8', unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: 'r1' },
        { observationId: 'o2', effectiveAt: '2025-07-10T16:00:00Z', value: 'pending', unit: '%', reportId: 'r2' },
        { observationId: 'o3', effectiveAt: '2026-01-10T16:00:00Z', value: '7.1', unit: '%', interpretation: 'N', referenceRange: '4.0-5.6', reportId: 'r3' },
      ],
    }
    expect(seriesFromLabTrend(t)).toEqual({
      key: '4548-4',
      name: 'Hemoglobin A1c',
      unit: '%',
      low: 4,
      high: 5.6,
      readings: [
        { at: '2025-01-10T16:00:00Z', value: 6.8, flag: 'high' },
        { at: '2026-01-10T16:00:00Z', value: 7.1 },
      ],
    })
  })

  it('offers Confirm only for a follow-up on a visit, to MD or APP, when the server allows it', () => {
    const fu = { sequence: 1, kind: 'follow-up', text: 'Recheck in 12 weeks', canCreateDraft: true, followUpWeeks: 12, sources: [] } as unknown as SuggestedAction
    expect(actionView(fu, { prescriber: true, encounterId: 'e1' })).toBe('confirm')
    expect(actionView(fu, { prescriber: false, encounterId: 'e1' })).toBe('read-only')
    expect(actionView({ ...fu, canCreateDraft: false }, { prescriber: true, encounterId: 'e1' })).toBe('read-only')
    expect(actionView(fu, { prescriber: true })).toBe('hidden')
    expect(actionView({ ...fu, kind: 'order' }, { prescriber: true, encounterId: 'e1' })).toBe('read-only')
    expect(actionView({ ...fu, kind: 'referral' }, { prescriber: true, encounterId: 'e1' })).toBe('read-only')
  })

  it('with VITE_FEATURE_LAB_ORDERS an order is a draft for MD and APP on a visit, and says so without one', () => {
    const order = { sequence: 2, kind: 'order', text: 'Urine albumin-creatinine ratio', canCreateDraft: true, orderableTestId: 't1', sources: [] } as unknown as SuggestedAction
    expect(actionView(order, { prescriber: true, encounterId: 'e1', labOrders: true })).toBe('confirm')
    expect(actionView(order, { prescriber: true, labOrders: true })).toBe('needs-visit')
    expect(actionView(order, { prescriber: false, encounterId: 'e1', labOrders: true })).toBe('read-only')
    expect(actionView({ ...order, canCreateDraft: false }, { prescriber: true, encounterId: 'e1', labOrders: true })).toBe('read-only')
    expect(actionView({ ...order, orderableTestId: undefined } as SuggestedAction, { prescriber: true, encounterId: 'e1', labOrders: true })).toBe('read-only')
    expect(actionView(order, { prescriber: true, encounterId: 'e1' })).toBe('read-only')
  })
})

describe('dashboard mode', () => {
  it('asks with no patient and reads the answer', async () => {
    api.createA.mockResolvedValue(op('succeeded', { id: 'd1' }))
    api.answerA.mockResolvedValue({ data: { id: 'd1', blocks: [] } })
    expect(await askAssistant({ question: 'Summarize my day', intent: 'summarize-my-day' })).toEqual({ kind: 'ok', answer: { id: 'd1', blocks: [] } })
    expect(api.createA.mock.calls[0][0]).toEqual({ question: 'Summarize my day', intent: 'summarize-my-day' })
  })
  it('a refusal is the same outcome as in patient mode', async () => {
    api.createA.mockRejectedValue(problem(403, 'permission-denied'))
    expect(await askAssistant({ question: 'Summarize my day' })).toEqual({ kind: 'switched-off' })
  })
  it('links open a patient or a visit by ID only; other records have no screen here', () => {
    expect(routeForAnswerLink({ resourceType: 'Patient', resourceId: 'p 1' })).toBe('/patient/p%201')
    expect(routeForAnswerLink({ resourceType: 'Encounter', resourceId: 'e1' })).toBe('/encounter/e1')
    expect(routeForAnswerLink({ resourceType: 'Appointment', resourceId: 'a1' })).toBeNull()
  })
  it('shows cited text and non-empty blocks of known kinds only', () => {
    const blocks = [
      { type: 'text', text: 'cited', sources: [{ resourceType: 'Encounter', resourceId: 'e1' }] },
      { type: 'text', text: 'uncited' },
      { type: 'table', columns: ['A'], rows: [] },
      { type: 'list', items: [{ text: 'x' }] },
      { type: 'criteria', filter: {} },
      { type: 'future-kind' },
    ]
    expect(shownBlocks({ blocks } as never).map((b) => b.type)).toEqual(['text', 'list', 'criteria'])
  })
})
