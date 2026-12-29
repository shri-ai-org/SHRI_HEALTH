import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { PatientOverview } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { PATIENTS } from '@/data/kit'
import { VisitSummary } from './VisitSummary'

const getPatientOverview = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/patients/patients', () => ({ getPatientOverview: (...a: unknown[]) => getPatientOverview(...a) }))

vi.mock('./VisitPreviousNotes', () => ({ VisitPreviousNotes: () => <p>Signed notes</p> }))
vi.mock('../../../shri-health/previousNotes', async (orig) => ({ ...(await orig<object>()), previousNotesOn: () => true }))

const PATIENT = { ...PATIENTS[0]!, id: 'p1' }
const show = (openVisit = 'open') => render(<MemoryRouter><VisitSummary patient={PATIENT} encounterId={openVisit} /></MemoryRouter>)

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

describe('VisitSummary (Vimal, 29 Dec)', () => {
  it('shows the four cards open, five lines each, and "+N more" opens the rest in place', async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ ...OVERVIEW.problems![0], id: `p${i}`, code: { text: `Problem ${i + 1}` } }))
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, problems: many } })
    show()
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    for (const name of ['Vitals and key labs', 'Problems and allergies', 'Current medications', 'Past visits and care gaps']) expect(screen.getByRole('region', { name })).toBeTruthy()
    expect(screen.getByText('Problem 5')).toBeTruthy()
    expect(screen.queryByText('Problem 6')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '2 more problems' }))
    expect(screen.getByText('Problem 7')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('says no known allergies in plain text, not as a warning', async () => {
    const none = { id: 'n', patientId: 'p1', verificationStatus: 'confirmed', code: { text: 'No known allergies', codings: [{ system: 'http://snomed.info/sct', code: '716186003' }] } }
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, allergies: [none] } })
    show()
    expect((await screen.findByText('No known allergies')).className).not.toContain('crit')
    cleanup()
    forgetAll()
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, allergies: [{ ...none, verificationStatus: 'refuted' }] } })
    show()
    expect(await screen.findByText('Allergies not recorded.')).toBeTruthy()
  })

  it('leaves the open visit out of past visits', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, visits: [
      { id: 'open', startedAt: '2026-12-24T17:00:00Z', types: [{ text: 'Today check-up' }] },
      { id: 'old', startedAt: '2026-10-01T17:00:00Z', types: [{ text: 'October review' }] },
    ] } })
    show()
    expect(await screen.findByText(/October review/)).toBeTruthy()
    expect(screen.queryByText(/Today check-up/)).toBeNull()
  })

  it('lists open care gaps with an overdue chip, and says when some checks were not run', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, careGapsPartial: true, careGaps: [
      { ruleId: 'r1', title: 'Diabetic eye exam', status: 'overdue', statusReason: 's', nextDueDate: '2026-10-01', evidence: [], populationEvidence: [], source: {}, reviewStatus: 'reviewed' },
    ] } })
    show()
    expect(await screen.findByText(/Diabetic eye exam/)).toBeTruthy()
    expect(screen.getByText('Overdue')).toBeTruthy()
    expect(screen.getByText(/Some checks were not run/)).toBeTruthy()
  })

  it('says "not available" for medications the role may not read, never "none"', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, medications: undefined, unavailable: ['medications'] } })
    show()
    const card = await screen.findByRole('region', { name: 'Current medications' })
    expect(card.textContent).toContain('Not available for your role.')
    expect(card.textContent).not.toContain('No active medications')
  })

  it('opens past notes under the cards, in the page, and closes them again', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: OVERVIEW })
    show()
    const notes = await screen.findByRole('button', { name: 'Past notes' })
    fireEvent.click(notes)
    expect(await screen.findByText('Signed notes')).toBeTruthy()
    expect(notes.getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(notes)
    expect(screen.queryByText('Signed notes')).toBeNull()
  })

  it('says so on 403', async () => {
    getPatientOverview.mockRejectedValue(denied())
    show()
    expect(await screen.findByText("You do not have access to this patient's overview.")).toBeTruthy()
  })

  it('shows the failure with Try again, which reads again', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    getPatientOverview.mockRejectedValueOnce(new Error('network')).mockResolvedValue({ status: 200, data: OVERVIEW })
    show()
    fireEvent.click(await screen.findByRole('button', { name: /Try again/ }))
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    expect(getPatientOverview).toHaveBeenCalledTimes(2)
  })
})
