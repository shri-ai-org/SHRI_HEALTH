import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { PatientOverview } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { OverviewColumn } from './OverviewColumn'

const getPatientOverview = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/patients/patients', () => ({ getPatientOverview: (...a: unknown[]) => getPatientOverview(...a) }))

const point = { source: 'vital-sign', recordId: 'r1', unit: 'mmHg' }
const OVERVIEW = {
  patientId: 'p1',
  generatedAt: '2026-12-21T17:00:00Z',
  unavailable: ['results'],
  trends: [{ kind: 'vital-sign', code: '85354-9', display: 'BP', unit: 'mmHg', points: [
    { ...point, effectiveAt: '2026-06-01T17:00:00Z', value: '150', secondValue: '92' },
    { ...point, effectiveAt: '2026-12-01T17:00:00Z', value: '142', secondValue: '88' },
  ] }],
  problems: [{ id: 'a', patientId: 'p1', code: { text: 'Hypertension' }, verificationStatus: 'confirmed', entrySource: 'clinician', recordedAt: '2026-01-01T00:00:00Z' }],
  allergies: [],
  medications: { active: [], past: [], hasMorePast: false },
  visits: [],
  strokeFlowsheet: { relevant: false },
} as unknown as PatientOverview

const denied = () => new ApiError({ type: 'about:blank', title: 'permission-denied', status: 403, code: 'permission-denied' } as never, new Headers())

afterEach(() => {
  cleanup()
  forgetAll()
  getPatientOverview.mockReset()
})

describe('OverviewColumn (#635 Stage 2)', () => {
  it('shows vitals open and the other cards as one line, and opens a card on click', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: OVERVIEW })
    render(<OverviewColumn patientId="p1" />)
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    const problems = screen.getByRole('button', { name: /Problems/ })
    expect(problems.getAttribute('aria-expanded')).toBe('false')
    expect(screen.getByRole('button', { name: /Results and imaging/ }).textContent).toContain('Not available for your role')
    expect(screen.queryByRole('button', { name: /Stroke flowsheet/ })).toBeNull()
    fireEvent.click(problems)
    expect(problems.getAttribute('aria-expanded')).toBe('true')
    expect(await axeViolations()).toEqual([])
  })

  it('leaves the open visit out of past visits', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, visits: [
      { id: 'open', startedAt: '2026-12-24T17:00:00Z', types: [{ text: 'Today check-up' }] },
      { id: 'old', startedAt: '2026-10-01T17:00:00Z', types: [{ text: 'October review' }] },
    ] } })
    render(<OverviewColumn patientId="p1" openEncounterId="open" />)
    const card = await screen.findByRole('button', { name: /Past visits/ })
    fireEvent.click(card)
    expect(screen.getByText(/October review/)).toBeTruthy()
    expect(screen.queryByText(/Today check-up/)).toBeNull()
  })

  it('lists open care gaps with an overdue chip, and says when some checks were not run', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, careGapsPartial: true, careGaps: [
      { ruleId: 'r1', title: 'Diabetic eye exam', status: 'overdue', statusReason: 's', nextDueDate: '2026-10-01', evidence: [], populationEvidence: [], source: {}, reviewStatus: 'reviewed' },
    ] } })
    render(<OverviewColumn patientId="p1" />)
    const card = await screen.findByRole('button', { name: /Care gaps/ })
    expect(card.textContent).toContain('Overdue')
    expect(card.textContent).toContain('Diabetic eye exam (overdue since')
    fireEvent.click(card)
    expect(screen.getByText(/Some checks were not run/)).toBeTruthy()
  })

  it('says so on 403', async () => {
    getPatientOverview.mockRejectedValue(denied())
    render(<OverviewColumn patientId="p1" />)
    expect(await screen.findByText("You do not have access to this patient's overview.")).toBeTruthy()
  })

  it('shows the failure with Try again, which reads again', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    getPatientOverview.mockRejectedValueOnce(new Error('network')).mockResolvedValue({ status: 200, data: OVERVIEW })
    render(<OverviewColumn patientId="p1" />)
    fireEvent.click(await screen.findByRole('button', { name: /Try again/ }))
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    expect(getPatientOverview).toHaveBeenCalledTimes(2)
  })
})
