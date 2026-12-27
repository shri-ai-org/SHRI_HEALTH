import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { PatientNote } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { authorsOf, filterNotes, kindsOf, noteDay, previousNotesOn, statusWord } from '../../../shri-health/previousNotes'
import { forgetAll } from '../../../shri-health/resource'

import { SidePanel, SidePanelProvider } from './SidePanel'
import { VisitPreviousNotes } from './VisitPreviousNotes'

const api = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn() }))
vi.mock('../../../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  listPatientNotes: api.list,
  getNote: api.get,
}))

const lowe = { id: 'a1', displayName: 'Dr. Lowe58' }
const kim = { id: 'a2', displayName: 'RN Kim12' }
const note = (p: Partial<PatientNote>): PatientNote => ({
  id: 'n1',
  noteType: { codings: [] },
  title: 'Progress note',
  status: 'final',
  cosignStatus: 'not-required',
  author: lowe,
  aiAssisted: false,
  updatedAt: '2026-12-10T18:00:00Z',
  encounterId: 'e1',
  encounterDate: '2026-12-10',
  kind: 'progress',
  source: { type: 'internal' },
  ...p,
})
const NOTES = [
  note({}),
  note({ id: 'n2', title: 'Nurse note', kind: 'nursing', author: kim, encounterId: 'e2', encounterDate: '2026-11-02', status: 'preliminary' }),
  note({ id: 'n3', title: 'Discharge summary', kind: 'outside', author: undefined, encounterId: undefined, encounterDate: undefined, source: { type: 'outside', name: 'Valley Hospital' } }),
]

const show = () =>
  render(
    <SidePanelProvider>
      <VisitPreviousNotes patientId="p1" encounterId="e1" />
      <SidePanel />
    </SidePanelProvider>,
  )

beforeEach(() => {
  forgetAll()
  api.list.mockReset().mockResolvedValue({ status: 200, data: { items: NOTES } })
  api.get.mockReset()
})
afterEach(cleanup)

describe('previous notes rules', () => {
  it('is off unless the build turns it on', () => {
    expect(previousNotesOn({})).toBe(false)
    expect(previousNotesOn({ VITE_FEATURE_PREVIOUS_NOTES: 'on' })).toBe(true)
  })
  it('filters by kind, author and visit together', () => {
    expect(filterNotes(NOTES, { kind: 'nursing' }).map((n) => n.id)).toEqual(['n2'])
    expect(filterNotes(NOTES, { authorId: 'a1', encounterId: 'e1' }).map((n) => n.id)).toEqual(['n1'])
    expect(filterNotes(NOTES, { kind: 'nursing', encounterId: 'e1' })).toEqual([])
  })
  it('offers only the kinds and authors present', () => {
    expect(kindsOf(NOTES)).toEqual(['progress', 'nursing', 'outside'])
    expect(authorsOf(NOTES).map((a) => a.name)).toEqual(['Dr. Lowe58', 'RN Kim12'])
  })
  it('keeps the visit day without a zone shift, and words only non-final states', () => {
    const d = noteDay(NOTES[0]) as Date
    expect([d.getFullYear(), d.getMonth(), d.getDate()]).toEqual([2026, 11, 10])
    expect(statusWord(NOTES[1])).toBe('Draft')
    expect(statusWord(NOTES[0])).toBeUndefined()
  })
})

describe('VisitPreviousNotes', () => {
  it('lists the notes, filters in one tap and opens a note beside the visit', async () => {
    api.get.mockResolvedValue({
      status: 200,
      data: { ...NOTES[0], patientId: 'p1', author: lowe, sections: [{ id: 's1', code: 'a', title: 'Assessment', sequence: 1, required: false, text: 'Stable.', entrySource: 'typed' }], addenda: [], createdAt: '2026-12-10T18:00:00Z', signedAt: '2026-12-10T19:00:00Z' },
    })
    show()
    expect(await screen.findByText('3 notes')).toBeTruthy()
    expect(screen.getByText(/From Valley Hospital/)).toBeTruthy()
    expect(await axeViolations()).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: 'Nursing' }))
    expect(screen.getByText('1 of 3 notes')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Nursing' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'This visit' }))
    expect(screen.getByText('No notes match these filters.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(screen.getByText('3 notes')).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Author'), { target: { value: 'a1' } })
    fireEvent.click(screen.getByRole('button', { name: /Progress note/ }))
    expect(await screen.findByText('Stable.')).toBeTruthy()
    expect(api.list).toHaveBeenCalledTimes(1)
  })

  it('says so when there are no notes', async () => {
    api.list.mockResolvedValue({ status: 200, data: { items: [] } })
    show()
    expect(await screen.findByText('No previous notes on file yet.')).toBeTruthy()
  })

  it('tells a role without notes:read that it can’t read them', async () => {
    api.list.mockRejectedValue(new ApiError({ type: 'x', title: 'Forbidden', status: 403, code: 'permission-denied', requestId: 'r' }))
    show()
    expect(await screen.findByText('Your role can’t read notes.')).toBeTruthy()
  })

  it('offers Try again after a failed read', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    api.list.mockRejectedValueOnce(new Error('offline'))
    show()
    expect(await screen.findByText('The notes could not be loaded.')).toBeTruthy()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Try again' })))
    expect(await screen.findByText('3 notes')).toBeTruthy()
  })
})
