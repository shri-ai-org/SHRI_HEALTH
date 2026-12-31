import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { PatientOverview } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { PATIENTS } from '@/data/kit'
import { VisitSummary } from './VisitSummary'

const getPatientOverview = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/patients/patients', () => ({ getPatientOverview: (...a: unknown[]) => getPatientOverview(...a) }))
const listLabResults = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/orders/orders', () => ({ listLabResults: (...a: unknown[]) => listLabResults(...a), listImagingReports: vi.fn() }))
const labs = (items: unknown[]) => listLabResults.mockResolvedValue({ status: 200, data: { items } })
const ldl = (id: string, at: string, value: number, interpretation: string) => ({
  id, patientId: 'p1', status: 'final', code: { text: 'Lipid panel' }, collectedAt: at,
  observations: [{ id: `${id}-o`, code: { text: 'LDL' }, value: { value, unit: 'mg/dL' }, interpretation }],
})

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

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  labs([])
})
afterEach(() => {
  cleanup()
  forgetAll()
  getPatientOverview.mockReset()
  listLabResults.mockReset()
})

describe('VisitSummary (Vimal, 29 Dec)', () => {
  it('shows the four cards open, five lines each, and "+N more" opens the rest in place', async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ ...OVERVIEW.problems![0], id: `p${i}`, code: { text: `Problem ${i + 1}` } }))
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, problems: many } })
    show()
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    for (const name of ['Vitals and care gaps', 'Problems and allergies', 'Current medications', 'Test results and trends']) expect(screen.getByRole('region', { name })).toBeTruthy()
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

  it('keeps past visits behind their button, beside Past notes, without the open visit', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: { ...OVERVIEW, visits: [
      { id: 'open', startedAt: '2026-12-24T17:00:00Z', types: [{ text: 'Today check-up' }] },
      { id: 'old', startedAt: '2026-10-01T17:00:00Z', types: [{ text: 'October review' }], renderingProvider: { id: 'd1', displayName: 'Dev MD' } },
      { id: 'call', class: 'VR', startedAt: '2026-09-01T17:00:00Z' },
    ] } })
    show()
    const visits = await screen.findByRole('button', { name: 'Past visits' })
    expect(await screen.findByText('142/88 mmHg')).toBeTruthy()
    expect(screen.queryByText('October review')).toBeNull()
    fireEvent.click(visits)
    expect(await screen.findByText('October review')).toBeTruthy()
    expect(screen.getByText(/Dev MD/)).toBeTruthy()
    expect(screen.getByText('Video visit')).toBeTruthy()
    expect(screen.queryByText('Today check-up')).toBeNull()
    expect(await axeViolations()).toEqual([])
    fireEvent.click(visits)
    expect(screen.queryByText('October review')).toBeNull()
  })

  it('shows each test once with its latest value, flag and trend, the ones outside their range first', async () => {
    getPatientOverview.mockResolvedValue({ status: 200, data: OVERVIEW })
    const sodium = { ...ldl('s', '2026-12-20T17:00:00Z', 140, 'N'), observations: [{ id: 's-o', code: { text: 'Sodium' }, value: { value: 140, unit: 'mmol/L' }, interpretation: 'N' }] }
    labs([sodium, ldl('b', '2026-12-10T17:00:00Z', 162, 'H'), ldl('a', '2026-06-10T17:00:00Z', 131, 'H')])
    show()
    const card = await screen.findByRole('region', { name: 'Test results and trends' })
    expect(await within(card).findByText('162 mg/dL · High')).toBeTruthy()
    expect(within(card).queryByText(/131/)).toBeNull()
    expect(within(card).getByRole('img', { name: /LDL: 131, 162/ })).toBeTruthy()
    expect(within(card).getAllByRole('listitem').map((x) => x.textContent!.slice(0, 3))).toEqual(['LDL', 'Sod'])
    const all = within(card).getByRole('button', { name: 'See all test results' })
    fireEvent.click(all)
    expect(await screen.findByRole('region', { name: 'Trends' })).toBeTruthy()
    expect(all.getAttribute('aria-expanded')).toBe('true')
  })

  it('a results list that fails leaves the other cards, and Try again reads it', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    getPatientOverview.mockResolvedValue({ status: 200, data: OVERVIEW })
    listLabResults.mockRejectedValueOnce(new Error('network'))
    show()
    expect(await screen.findByText('The test results could not be loaded.')).toBeTruthy()
    expect(screen.getByText('142/88 mmHg')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Try again/ }))
    expect(await screen.findByText('No test results on file yet.')).toBeTruthy()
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
