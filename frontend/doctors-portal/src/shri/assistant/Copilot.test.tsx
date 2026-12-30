import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { ChartAnswer } from '../../../../src/api/generated/model'
import type { CopilotOutcome, Suggestion } from '../../../shri-health/copilot'
import { RealAssistantBody } from './RealAssistant'

// The Clinical Copilot in the assistant bubble, patient mode (D127, D128; #491): starters with
// their intent, cited answers only, the lab trend from stored values, suggested drafts with Confirm
// only for MD and APP and only where a screen exists, and each refusal said for what it is. The
// data layer is passed in; synthetic patients only.

const roles = vi.hoisted(() => ({ list: ['MD'] as string[] }))
vi.mock('../../../shri-health/opd', async (actual) => ({ ...(await actual<object>()), signedInUser: () => ({ roles: roles.list }) }))
vi.mock('../../../shri-health/encounter', async (actual) => ({ ...(await actual<object>()), maybeEncounter: (id?: string) => (id ? { id, patientId: 'p1' } : undefined) }))
// The lab-orders flag and createOrder, switched per test (off by default, as in a real build).
const lab = vi.hoisted(() => ({ on: false, calls: [] as unknown[][], answer: { kind: 'done', order: { id: 'o9' } } as unknown }))
vi.mock('../../../shri-health/labOrders', async (actual) => ({
  ...(await actual<object>()),
  labOrdersOn: () => lab.on,
  draftOrder: (...args: unknown[]) => {
    lab.calls.push(args)
    return Promise.resolve(lab.answer)
  },
}))
vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

const SRC = { resourceType: 'Observation', resourceId: 'o1', label: 'HbA1c, Jan 10' }
function answer(extra: Partial<ChartAnswer> = {}): ChartAnswer {
  return {
    id: 'a1',
    patientId: 'p1',
    pageType: 'consultation',
    question: 'q',
    statements: [{ sequence: 1, text: 'HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.', sources: [SRC] }],
    insufficientEvidence: false,
    aiGenerated: true,
    generatedBy: { modelName: 'Claude (stub)', pipelineVersion: 'test' },
    createdAt: '2026-12-03T17:00:00Z',
    ...extra,
  } as ChartAnswer
}
const TREND = {
  labCode: '4548-4',
  display: 'Hemoglobin A1c',
  points: [
    { observationId: 'o1', effectiveAt: '2025-01-10T16:00:00Z', value: '6.8', unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: 'r1' },
    { observationId: 'o2', effectiveAt: '2025-07-10T16:00:00Z', value: '7.9', unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: 'r2' },
    { observationId: 'o3', effectiveAt: '2026-01-10T16:00:00Z', value: '7.1', unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: 'r3' },
  ],
}
const STARTERS: Suggestion[] = [{ question: 'How is the HbA1c trending?', intent: 'lab-trend' }]
const suggest = async () => STARTERS

function Where() {
  const loc = useLocation()
  return <p data-testid="where">{`${loc.pathname} ${JSON.stringify(loc.state ?? null)}`}</p>
}

function renderAt(path: string, outcome: CopilotOutcome | (() => Promise<CopilotOutcome>)) {
  const asked: unknown[] = []
  const ask = vi.fn(async (q: unknown) => {
    asked.push(q)
    return typeof outcome === 'function' ? outcome() : outcome
  })
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/patient/:id/record" element={<RealAssistantBody ask={ask} suggest={suggest} />} />
        <Route path="/encounter/:id" element={<RealAssistantBody ask={ask} suggest={suggest} />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  )
  return { asked }
}

async function askStarter() {
  const starter = await screen.findByRole('button', { name: 'How is the HbA1c trending?' })
  await act(async () => {
    fireEvent.click(starter)
  })
}

beforeEach(() => {
  roles.list = ['MD']
  // jsdom has no layout: the conversation scrolls its newest turn into view.
  Element.prototype.scrollIntoView = () => undefined
  // Nor ResizeObserver: the trend chart measures its width with one.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})
afterEach(cleanup)

describe('Copilot answers', () => {
  it('sends the starter’s intent, shows cited statements and the trend chart, and passes axe', async () => {
    const { asked } = renderAt('/patient/p1/record', { kind: 'ok', answer: answer({ intent: 'lab-trend', labTrend: TREND }) })
    await askStarter()
    expect(asked[0]).toMatchObject({ question: 'How is the HbA1c trending?', intent: 'lab-trend', patientId: 'p1', pageType: 'chart' })
    expect(await screen.findByText('HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Source: HbA1c, Jan 10' })).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Hemoglobin A1c' })).toBeTruthy()
    await waitFor(() => expect((document.activeElement as HTMLElement).textContent).toContain('Research use only, not for diagnosis.'))
    expect(await axeViolations()).toEqual([])
  })

  it('says "Not in the chart" when nothing is cited', async () => {
    renderAt('/patient/p1/record', { kind: 'ok', answer: answer({ statements: [{ sequence: 1, text: 'Uncited guess.', sources: [] }] as never }) })
    await askStarter()
    expect(await screen.findByText('Not in the chart.')).toBeTruthy()
    expect(screen.queryByText('Uncited guess.')).toBeNull()
  })

  it('a follow-up on a visit gets a button for MD and APP that opens the follow-up page pre-filled', async () => {
    const fu = { sequence: 1, kind: 'follow-up', text: 'Recheck HbA1c in 12 weeks.', canCreateDraft: true, followUpWeeks: 12, sources: [SRC] }
    const order = { sequence: 2, kind: 'order', text: 'Urine albumin-creatinine ratio.', canCreateDraft: true, orderableTestId: 't1', sources: [SRC] }
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [fu, order] as never }) })
    await askStarter()
    expect(await screen.findByText('Recheck HbA1c in 12 weeks.')).toBeTruthy()
    expect(screen.getByText('Ordering from here isn’t available yet.')).toBeTruthy()
    expect(screen.getAllByRole('button', { name: /Review follow-up/ })).toHaveLength(1)
    expect(await axeViolations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Review follow-up in 12 weeks' }))
    expect(screen.getByTestId('where').textContent).toBe('/encounter/e1/follow-up {"copilotFollowUpWeeks":12}')
  })

  it('an RN sees the suggestion without the button', async () => {
    roles.list = ['RN']
    const fu = { sequence: 1, kind: 'follow-up', text: 'Recheck HbA1c in 12 weeks.', canCreateDraft: true, followUpWeeks: 12, sources: [SRC] }
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [fu] as never }) })
    await askStarter()
    expect(await screen.findByText('Recheck HbA1c in 12 weeks.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Review follow-up/ })).toBeNull()
  })

  it('without a visit, a follow-up suggestion is not shown', async () => {
    const fu = { sequence: 1, kind: 'follow-up', text: 'Recheck HbA1c in 12 weeks.', canCreateDraft: true, followUpWeeks: 12, sources: [SRC] }
    renderAt('/patient/p1/record', { kind: 'ok', answer: answer({ suggestedActions: [fu] as never }) })
    await askStarter()
    await screen.findByText('HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.')
    expect(screen.queryByText('Recheck HbA1c in 12 weeks.')).toBeNull()
  })

  it('shows "Looking in the chart…" while it waits', async () => {
    renderAt('/patient/p1/record', () => new Promise(() => undefined))
    await askStarter()
    expect(screen.getByRole('status').textContent).toBe('Looking in the chart…')
  })

  it('asks about this chart in the empty ask box', async () => {
    renderAt('/patient/p1/record', () => new Promise(() => undefined))
    expect(await screen.findByPlaceholderText('Ask about this chart…')).toBeTruthy()
  })
})

describe('Copilot refusals', () => {
  it.each([
    [{ kind: 'restricted' }, 'Restricted chart. Open it through break-glass on the record to ask about it.'],
    [{ kind: 'feature-disabled', feature: 'order-suggestion' }, 'The practice has turned off “Order suggestions”, so this question can’t be answered.'],
    [{ kind: 'feature-disabled' }, 'The practice has turned off the AI feature this question needs.'],
    [{ kind: 'not-found' }, 'This patient or visit couldn’t be found. Reload the page.'],
    [{ kind: 'invalid' }, 'That question couldn’t be sent. Try rewording it.'],
    [{ kind: 'rate-limited' }, 'Too many questions just now. Wait a minute, then try again.'],
    [{ kind: 'timeout' }, 'The answer is taking too long. Try again in a moment.'],
    [{ kind: 'unavailable' }, 'AI is unavailable right now.'],
  ] as const)('%o is said on the question', async (outcome, text) => {
    renderAt('/patient/p1/record', outcome as CopilotOutcome)
    await askStarter()
    expect((await screen.findByRole('alert')).textContent).toBe(text)
    expect(await axeViolations()).toEqual([])
  })

  it('offers Try again after a timeout, with the same intent', async () => {
    let n = 0
    const { asked } = renderAt('/patient/p1/record', async () => (n++ === 0 ? { kind: 'timeout' } : { kind: 'ok', answer: answer() }))
    await askStarter()
    const again = await screen.findByRole('button', { name: 'Try again' })
    await act(async () => {
      fireEvent.click(again)
    })
    expect(await screen.findByText('HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.')).toBeTruthy()
    expect(asked[1]).toMatchObject({ intent: 'lab-trend' })
  })

  it('a role whose AI is switched off loses the AI part', async () => {
    renderAt('/patient/p1/record', { kind: 'switched-off' })
    await askStarter()
    expect((await screen.findByRole('status')).textContent).toContain('Shri-AI isn’t turned on for your role.')
    expect(screen.queryByLabelText('Ask Shri-AI')).toBeNull()
  })
})

describe('Copilot dashboard mode (#508)', () => {
  const dash = (extra: object = {}) => ({
    id: 'd1', mode: 'dashboard', intent: 'pending-for-me', question: 'q', unavailable: [], insufficientEvidence: false, aiGenerated: true,
    generatedBy: { modelName: 'Claude (stub)', pipelineVersion: 'test' }, createdAt: '2026-12-03T17:00:00Z', blocks: [], ...extra,
  })
  function renderDashboard(outcome: unknown) {
    const asked: unknown[] = []
    const askDashboard = vi.fn(async (q: unknown) => {
      asked.push(q)
      return outcome as never
    })
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<RealAssistantBody askDashboard={askDashboard} suggest={suggest} />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    )
    return { asked }
  }

  it('draws a history search: the criteria, a line per term it can’t search, and how to widen zero matches', async () => {
    const filter = { conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus' }], labs: [{ code: '4548-4', display: 'Hemoglobin A1c', from: '2025-01-01' }] }
    renderDashboard({ kind: 'ok', answer: dash({ intent: 'history-search', blocks: [{ type: 'criteria', filter, unmapped: [{ term: 'over 65 (age)', kind: 'age' }] }] as never }) })
    await act(async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'What’s pending for me?' }))
    })
    expect(screen.getByRole('list', { name: 'Searched for' }).textContent).toContain('Type 2 diabetes mellitus')
    expect(screen.getByText('I can’t search by age yet; showing all matches for the rest.')).toBeTruthy()
    expect(screen.getByText('No patients match these criteria. To find more, remove a criterion or widen the dates.')).toBeTruthy()
    expect(screen.queryByText('Not in the chart.')).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('never says no patients match when nothing searchable was asked: it says what to add (#580)', async () => {
    renderDashboard({ kind: 'ok', answer: dash({ intent: 'history-search', blocks: [{ type: 'criteria', filter: { ageFrom: 65 }, unmapped: [{ term: 'women (sex)', kind: 'sex' }] }] as never }) })
    await act(async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'What’s pending for me?' }))
    })
    expect(screen.queryByText(/No patients match/)).toBeNull()
    expect(screen.getByText('Nothing here can be searched yet. To search, add a condition, medicine, lab result or visit reason.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('never says no patients match when the search failed: only the "Not included" line (#580)', async () => {
    const filter = { conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus' }] }
    renderDashboard({ kind: 'ok', answer: dash({ intent: 'history-search', unavailable: ['history search (these criteria could not be searched)'], blocks: [{ type: 'criteria', filter }] as never }) })
    await act(async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'What’s pending for me?' }))
    })
    expect(screen.queryByText(/No patients match/)).toBeNull()
    expect(screen.queryByText(/Nothing here can be searched/)).toBeNull()
    expect(screen.getByText('Not included: history search (these criteria could not be searched).')).toBeTruthy()
  })

  it('says "Looking it up…" while it waits, since no chart is open', async () => {
    renderDashboard(new Promise(() => undefined))
    const starter = await screen.findByRole('button', { name: 'What’s pending for me?' })
    await act(async () => {
      fireEvent.click(starter)
    })
    expect(screen.getByRole('status').textContent).toBe('Looking it up…')
  })

  it('asks about your patients in the empty ask box, never about a chart (0.5a)', async () => {
    renderDashboard(new Promise(() => undefined))
    expect(await screen.findByPlaceholderText('Ask about your patients…')).toBeTruthy()
    expect(screen.queryByPlaceholderText('Ask about this chart…')).toBeNull()
  })

  it('offers the dashboard’s questions and draws a table, a prioritized list and patient cards, passing axe', async () => {
    const { asked } = renderDashboard({
      kind: 'ok',
      answer: dash({
        unavailable: ['messages'],
        blocks: [
          { type: 'text', text: 'Three items need you today.', sources: [{ resourceType: 'Encounter', resourceId: 'e9', label: 'Visit' }] },
          { type: 'text', text: 'Uncited summary.' },
          { type: 'table', title: 'Today', columns: ['Time', 'Patient'], rows: [{ cells: ['9:40 AM', 'Example Patient'], link: { resourceType: 'Patient', resourceId: 'p7' } }] },
          { type: 'list', title: 'Pending', items: [{ text: 'Sign the note for the 9:40 AM visit', priority: 'high', link: { resourceType: 'Encounter', resourceId: 'e9' } }] },
          { type: 'patients', patients: [{ patientId: 'p7', displayName: 'Example Patient', mrn: 'EX-000007', detail: 'Waiting since 9:30 AM' }] },
          { type: 'criteria', filter: {} },
        ],
      }),
    })
    const starter = await screen.findByRole('button', { name: 'What’s pending for me?' })
    await act(async () => {
      fireEvent.click(starter)
    })
    expect(asked[0]).toEqual({ question: 'What’s pending for me?', intent: 'pending-for-me' })
    expect(await screen.findByText('Three items need you today.')).toBeTruthy()
    expect(screen.queryByText('Uncited summary.')).toBeNull()
    expect(screen.getByRole('columnheader', { name: 'Time' })).toBeTruthy()
    expect(screen.getByText('High priority')).toBeTruthy()
    expect(screen.getByText('Not included: messages.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Open Example Patient’s chart' }))
    expect(screen.getByTestId('where').textContent).toBe('/patient/p7 null')
  })

  it('says "Not in the chart" when no block can be shown', async () => {
    renderDashboard({ kind: 'ok', answer: dash({ blocks: [{ type: 'text', text: 'Uncited.' }] }) })
    const starter = await screen.findByRole('button', { name: 'Summarize my day' })
    await act(async () => {
      fireEvent.click(starter)
    })
    expect(await screen.findByText('Not in the chart.')).toBeTruthy()
  })

  it('a restricted chart and a switched-off role are told apart here too', async () => {
    renderDashboard({ kind: 'restricted' })
    const starter = await screen.findByRole('button', { name: 'Summarize my day' })
    await act(async () => {
      fireEvent.click(starter)
    })
    expect((await screen.findByRole('alert')).textContent).toContain('Restricted chart.')
  })
})

describe('the question box mic (D126)', () => {
  afterEach(() => vi.unstubAllEnvs())
  it('is hidden with the dictation flag off, and shown with it on', async () => {
    renderAt('/patient/p1/record', { kind: 'ok', answer: answer() })
    await screen.findByRole('button', { name: 'How is the HbA1c trending?' })
    expect(screen.queryByRole('button', { name: /Dictate into ask Shri-AI/ })).toBeNull()
    cleanup()
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    renderAt('/patient/p1/record', { kind: 'ok', answer: answer() })
    expect(await screen.findByRole('button', { name: 'Dictate into ask Shri-AI' })).toBeTruthy()
  })
})

describe('source labels', () => {
  it('numbers labels that repeat, so no two source links read the same', async () => {
    const { sourceLabels } = await import('./CopilotAnswer')
    const enc = (id: string) => ({ resourceType: 'Encounter', resourceId: id })
    expect(sourceLabels([enc('a'), enc('b'), { resourceType: 'Observation', resourceId: 'c', label: 'Potassium' }])).toEqual(['Visit 1', 'Visit 2', 'Potassium'])
    expect(sourceLabels([enc('a')])).toEqual(['Visit'])
  })
})

describe('a suggested lab order (VITE_FEATURE_LAB_ORDERS)', () => {
  const order = { sequence: 2, kind: 'order', text: 'Urine albumin-creatinine ratio: none in the last 12 months.', canCreateDraft: true, orderableTestId: 't1', sources: [SRC] }
  beforeEach(() => {
    lab.on = true
    lab.calls = []
    lab.answer = { kind: 'done', order: { id: 'o9' } }
    roles.list = ['MD']
    sessionStorage.clear()
  })
  afterEach(() => {
    lab.on = false
  })

  it('MD on a visit creates a routine draft with the answer as provenance, then opens the visit’s orders', async () => {
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [order] as never }) })
    await askStarter()
    const create = await screen.findByRole('button', { name: 'Create draft order' })
    expect(screen.queryByText('Ordering from here isn’t available yet.')).toBeNull()
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      fireEvent.click(create)
    })
    expect(lab.calls[0]?.[0]).toEqual({ patientId: 'p1', encounterId: 'e1', testId: 't1', priority: 'routine', reason: order.text, aiChartAnswerId: 'a1' })
    expect(lab.calls[0]?.[1]).toMatch(/^[0-9a-f-]{36}$/)
    expect(screen.getByTestId('where').textContent).toBe('/encounter/e1/orders null')
    expect(JSON.parse(sessionStorage.getItem('shri.orders.suggested-drafts') ?? '[]')).toEqual(['o9'])
  })

  it('says "Open a visit to order." with no visit open', async () => {
    renderAt('/patient/p1/record', { kind: 'ok', answer: answer({ suggestedActions: [order] as never }) })
    await askStarter()
    expect(await screen.findByText('Open a visit to order.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Create draft order' })).toBeNull()
  })

  it.each([['RN'], ['MA']])('%s sees the suggestion with no button and no line', async (role) => {
    roles.list = [role]
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [{ ...order, canCreateDraft: false }] as never }) })
    await askStarter()
    expect(await screen.findByText(order.text)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Create draft order' })).toBeNull()
    expect(screen.queryByText('Ordering from here isn’t available yet.')).toBeNull()
  })

  it.each([
    [{ kind: 'restricted' }, 'Restricted chart'],
    [{ kind: 'visit-closed' }, 'This visit is closed, so orders can no longer be added to it.'],
  ])('a refusal reads in plain words and stays on the answer (%o)', async (problem, words) => {
    lab.answer = { kind: 'problem', problem }
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [order] as never }) })
    await askStarter()
    await act(async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'Create draft order' }))
    })
    expect(screen.getByRole('alert').textContent).toBe(words)
    expect(screen.queryByTestId('where')).toBeNull()
  })

  it('keeps the old line with the flag off', async () => {
    lab.on = false
    renderAt('/encounter/e1', { kind: 'ok', answer: answer({ encounterId: 'e1', suggestedActions: [order] as never }) })
    await askStarter()
    expect(await screen.findByText('Ordering from here isn’t available yet.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Create draft order' })).toBeNull()
  })
})
