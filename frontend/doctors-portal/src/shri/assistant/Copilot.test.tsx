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
    await waitFor(() => expect((document.activeElement as HTMLElement).textContent).toContain('AI-generated'))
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
    expect((await screen.findByRole('status')).textContent).toContain('The assistant isn’t turned on for your role.')
    expect(screen.queryByLabelText('Ask the assistant')).toBeNull()
  })
})
