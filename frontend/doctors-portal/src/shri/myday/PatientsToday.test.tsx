import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { PatientListRow, RowMark } from '@/data/myday'
import { axeViolations } from '../../../../src/test/axe'
import { containmentProblems } from '../../../../src/test/overflow'
import { PatientRowItem, rowStatus } from './PatientsToday'

// Synthetic only (D12): one made-up patient for every row.
vi.mock('./useMyDay', async (actual) => ({
  ...(await actual<object>()),
  rowPatient: () => ({ id: 'p-test', name: 'Test Patient', age: 44, sex: 'F', uhid: 'TEST-0001' }),
}))

afterEach(cleanup)

const LONG_PLACE = 'Riverbend main office (synthetic), second floor east wing, exam room 3'
const NEW: RowMark = { label: 'New patient', icon: 'UserPlus', tone: 'normal' }
const FOLLOW_UP: RowMark = { label: 'Follow-up', icon: 'History', tone: 'neutral', iconOnly: true }

function row(status: RowMark | undefined, kind?: RowMark): PatientListRow {
  return { patientId: 'p-test', place: { icon: 'UserRound', label: 'OPD' }, ...(status ? { status } : {}), ...(kind ? { kind } : {}) }
}
function show(r: PatientListRow) {
  return render(
    <MemoryRouter>
      <PatientRowItem row={r} />
    </MemoryRouter>,
  )
}

describe('Patients Today rows (bugs 6 and 7)', () => {
  it('shows no chip for Booked, the default for every row', () => {
    show(row({ label: 'Booked', icon: 'CircleDashed', tone: 'neutral' }))
    expect(screen.queryByText('Booked')).toBeNull()
    expect(screen.getByText('Test Patient')).toBeTruthy()
  })

  it.each([
    ['Waiting', 'Clock', 'attention'],
    ['Roomed', 'DoorOpen', 'attention'],
    ['With doctor', 'DoorOpen', 'normal'],
    ['Seen', 'Check', 'neutral'],
    ['Video visit', 'Video', 'neutral'],
    ['Admission in progress', 'Hourglass', 'attention'],
  ] as const)('shows the %s chip', (label, icon, tone) => {
    show(row({ label, icon, tone }))
    expect(screen.getByText(label)).toBeTruthy()
  })

  it('shows no new-patient badge or follow-up icon', () => {
    show(row({ label: 'Waiting', icon: 'Clock', tone: 'attention' }, NEW))
    expect(screen.queryByText('New')).toBeNull()
    cleanup()
    show(row({ label: 'Waiting', icon: 'Clock', tone: 'attention' }, FOLLOW_UP))
    expect(screen.queryByRole('img', { name: 'Follow-up' })).toBeNull()
  })

  it('puts a long room or place on its own muted line that truncates, with the full text as its title', async () => {
    show(row({ label: `Roomed · ${LONG_PLACE}`, icon: 'DoorOpen', tone: 'attention' }))
    expect(screen.getByText('Roomed')).toBeTruthy()
    const detail = screen.getByText(LONG_PLACE)
    expect(containmentProblems(detail, LONG_PLACE)).toEqual([])
    expect(await axeViolations()).toEqual([])
  })

  it('splits only at the first " · "', () => {
    expect(rowStatus({ label: 'Roomed · A · B', icon: 'DoorOpen', tone: 'attention' })).toEqual({ word: 'Roomed', detail: 'A · B' })
    expect(rowStatus({ label: 'Booked', icon: 'CircleDashed', tone: 'neutral' })).toBeNull()
    expect(rowStatus(undefined)).toBeNull()
  })
})

describe('Patients Today rows with the API', () => {
  it('say when the visit is and why the patient comes', async () => {
    const visit = { ...row({ label: 'Roomed · Exam 1', icon: 'DoorOpen', tone: 'attention' }), live: 'Waiting', due: new Date(2026, 11, 29, 9, 30), providerId: 'dr1', reason: 'Stroke follow-up' } as PatientListRow
    const { container } = show(visit)
    expect(screen.getAllByText(/9:30 AM/).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Stroke follow-up').length).toBeGreaterThan(0)
    for (const el of screen.getAllByText('Stroke follow-up')) expect(containmentProblems(el, 'Stroke follow-up')).toEqual([])
    expect(await axeViolations(container)).toEqual([])
  })
})
