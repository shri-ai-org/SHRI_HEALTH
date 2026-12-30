import { shortRoom } from '../../../shri-health/opd'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { PatientListRow, RowMark } from '@/data/myday'
import { axeViolations } from '../../../../src/test/axe'
import { containmentProblems } from '../../../../src/test/overflow'
import { NOW } from '../../../shri-health/format'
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
    show(row({ label: `Ready · ${LONG_PLACE}`, icon: 'DoorOpen', tone: 'attention' }))
    expect(screen.getByText('Ready')).toBeTruthy()
    const detail = screen.getByText(LONG_PLACE)
    expect(containmentProblems(detail, LONG_PLACE)).toEqual([])
    expect(await axeViolations()).toEqual([])
  })

  it('splits only at the first " · "', () => {
    expect(rowStatus({ label: 'Ready · A · B', icon: 'DoorOpen', tone: 'attention' })).toEqual({ word: 'Ready', detail: 'A · B' })
    expect(rowStatus({ label: 'Booked', icon: 'CircleDashed', tone: 'neutral' })).toBeNull()
    expect(rowStatus(undefined)).toBeNull()
  })
})

describe('Patients Today rows with the API', () => {
  const waitingRow = { ...row({ label: 'Waiting · Exam 1', icon: 'Clock', tone: 'attention' }), live: 'Waiting', due: new Date(2026, 11, 29, 9, 30), providerId: 'dr1', reason: 'Stroke follow-up' } as PatientListRow

  it('a waiting row shows its room and wait, and See patient acts without opening the chart', async () => {
    const onSee = vi.fn()
    const arrivedAt = new Date(NOW.getTime() - 12 * 60_000)
    const { container } = render(
      <MemoryRouter>
        <PatientRowItem row={{ ...waitingRow, clinic: { arrivedAt } } as PatientListRow} onSee={onSee} />
      </MemoryRouter>,
    )
    expect(screen.getByText('Waiting 12m')).toBeTruthy()
    expect(screen.getByText('Exam 1')).toBeTruthy()
    const button = screen.getByRole('button', { name: 'See patient Test Patient' })
    expect(button.closest('a')).toBeNull()
    button.click()
    expect(onSee).toHaveBeenCalledWith('p-test')
    expect(await axeViolations(container)).toEqual([])
  })

  it('shows no See patient button without the right to start, or once the visit has started', () => {
    show(waitingRow)
    expect(screen.queryByRole('button')).toBeNull()
    cleanup()
    render(
      <MemoryRouter>
        <PatientRowItem row={{ ...waitingRow, live: 'In room', status: { label: 'With doctor', icon: 'DoorOpen', tone: 'normal' } } as PatientListRow} onSee={vi.fn()} />
      </MemoryRouter>,
    )
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('say when the visit is and why the patient comes', async () => {
    const visit = { ...row({ label: 'Waiting · Exam 1', icon: 'Clock', tone: 'attention' }), live: 'Waiting', due: new Date(2026, 11, 29, 9, 30), providerId: 'dr1', reason: 'Stroke follow-up' } as PatientListRow
    const { container } = show(visit)
    expect(screen.getAllByText(/9:30 AM/).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Stroke follow-up').length).toBeGreaterThan(0)
    for (const el of screen.getAllByText('Stroke follow-up')) expect(containmentProblems(el, 'Stroke follow-up')).toEqual([])
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('the room on the lists', () => {
  it('is the room, without its office in front', () => {
    expect(shortRoom('Riverbend main office, exam 2')).toBe('Exam 2')
    expect(shortRoom('Exam 1')).toBe('Exam 1')
  })
})
