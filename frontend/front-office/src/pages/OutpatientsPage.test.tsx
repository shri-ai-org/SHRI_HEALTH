import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { OutpatientRow } from '../domain/outpatientSelectors'
import { setClinicTimeZone } from '../domain/time'
import { OutpatientsPage } from './OutpatientsPage'

// Synthetic data only: one row per status the page shows, so every status keeps its buttons.
const h = vi.hoisted(() => ({
  openFlow: vi.fn(),
  markNoShow: vi.fn(),
  checkIn: vi.fn(),
  rows: [] as unknown[],
}))

vi.mock('../hooks/useStore', () => ({
  useStoreValue: (fn: (...args: unknown[]) => unknown) =>
    fn.name === 'getOutpatients'
      ? { rows: h.rows, counts: { today: 8, 'check-in': 2, waiting: 2, 'with-doctor': 1, done: 2, upcoming: 1 }, teleconsults: 1 }
      : undefined,
}))
vi.mock('../hooks/useNow', () => ({ useNow: () => Date.UTC(2026, 11, 30, 18, 0) }))
vi.mock('../hooks/useToast', () => ({ useToast: () => ({ notify: vi.fn() }) }))
vi.mock('../hooks/useCareStatus', () => ({ usePatientCareStatus: () => ({}) }))
vi.mock('../flows/useFlow', () => ({ useFlow: () => ({ openFlow: h.openFlow }) }))
vi.mock('../domain/actions', () => ({ markNoShow: h.markNoShow }))
vi.mock('../components/patient/PatientsTabs', () => ({ PatientsTabs: () => null }))
vi.mock('../components/appointment/BookingDialog', () => ({ BookingDialog: () => <div>Reschedule or cancel dialog</div> }))
vi.mock('../components/appointment/CheckInToggle', () => ({
  CheckInToggle: ({ patientName }: { patientName?: string }) => (
    <button type="button" onClick={() => h.checkIn(patientName)}>
      Check in
    </button>
  ),
}))
vi.mock('../../shri-health/client', async (importOriginal) => ({ ...(await importOriginal<object>()), REAL_API: true }))
vi.mock('../../shri-health/scheduling', () => ({
  isServerAppointment: () => true,
  loadAppointments: () => Promise.resolve(),
  markNoShowOnServer: () => Promise.resolve(),
}))
vi.mock('../../shri-health/rooming', () => ({ useMayRoom: () => true }))
vi.mock('../../shri-health/strokeFlowsheet', () => ({ strokeFlowsheetOn: () => true }))
vi.mock('../../shri-health/indiaFeatures', () => ({ inpatientsOn: () => false }))

function row(id: string, name: string, over: Omit<Partial<OutpatientRow>, 'appointment'> & { appointment?: Record<string, unknown> | null }): OutpatientRow {
  return {
    id,
    kind: 'booking',
    stage: 'to-check-in',
    token: null,
    patient: { patientId: `p-${id}`, name, uhid: `MRN-${id}` },
    provider: { name: 'Dr. Test Provider', room: 'Room 2' },
    mode: 'In person',
    date: '2026-12-30',
    time: '09:30',
    at: 0,
    lateMinutes: null,
    canMarkNoShow: false,
    ...over,
    appointment: over.appointment === null ? null : { appointmentId: `a-${id}`, status: 'Confirmed', ...over.appointment },
  } as unknown as OutpatientRow
}

const ROWS = [
  row('1', 'Alex Late', { lateMinutes: 12, canMarkNoShow: true }),
  row('2', 'Blair Video', { mode: 'Teleconsult' }),
  row('3', 'Casey Waiting', { stage: 'waiting', appointment: { serverVisitStatus: 'checked-in' } }),
  row('4', 'Dana Ready', { stage: 'waiting', appointment: { serverVisitStatus: 'roomed' } }),
  row('5', 'Emery Room', { stage: 'in-room', appointment: { serverVisitStatus: 'in-progress' } }),
  row('6', 'Finley Done', { stage: 'done', appointment: { status: 'Completed' } }),
  row('7', 'Gray Noshow', { stage: 'done', appointment: { status: 'No-show' } }),
  row('8', 'Harper Upcoming', { stage: 'upcoming', date: '2027-01-04' }),
]

function rowOf(name: string): HTMLElement {
  return screen.getByRole('button', { name }).closest('li') as HTMLElement
}

function buttonsIn(name: string): string[] {
  return within(rowOf(name))
    .getAllByRole('button')
    .map((b) => b.getAttribute('aria-label') ?? b.textContent?.trim() ?? '')
    .filter((label) => label !== name)
}

describe('OutpatientsPage rows', () => {
  setClinicTimeZone('America/Los_Angeles')
  beforeEach(() => {
    h.rows = ROWS
    vi.clearAllMocks()
  })

  it('keeps every status, with its note under the badge, in the four row columns', () => {
    render(<MemoryRouter><OutpatientsPage /></MemoryRouter>)
    const late = rowOf('Alex Late')
    for (const col of ['time', 'patient', 'status', 'actions']) expect(late.querySelector(`[data-col="${col}"]`)).toBeTruthy()
    const status = within(late.querySelector('[data-col="status"]') as HTMLElement)
    expect(status.getByText('To check in')).toBeTruthy()
    expect(status.getByText('12 min late')).toBeTruthy()
    expect(within(rowOf('Dana Ready')).getByText('Ready for clinician')).toBeTruthy()
    expect(within(rowOf('Emery Room')).getByText('In room')).toBeTruthy()
    expect(within(rowOf('Blair Video')).getByText(/Video visit/)).toBeTruthy()
  })

  it('shows the same buttons for each status as before', () => {
    render(<MemoryRouter><OutpatientsPage /></MemoryRouter>)
    expect(buttonsIn('Alex Late')).toEqual(['No-show', 'Check in', 'Reschedule or cancel Alex Late'])
    expect(buttonsIn('Blair Video')).toEqual(['Check in', 'Reschedule or cancel Blair Video'])
    expect(buttonsIn('Casey Waiting')).toEqual(['Check in', 'Room patient', 'Stroke flowsheet'])
    expect(buttonsIn('Dana Ready')).toEqual(['Stroke flowsheet', 'Check out'])
    expect(buttonsIn('Emery Room')).toEqual(['Stroke flowsheet', 'Check out'])
    expect(buttonsIn('Finley Done')).toEqual([])
    expect(buttonsIn('Gray Noshow')).toEqual([])
    expect(buttonsIn('Harper Upcoming')).toEqual(['Reschedule', 'Cancel'])
  })

  it('still calls each button\'s handler', async () => {
    render(<MemoryRouter><OutpatientsPage /></MemoryRouter>)
    const late = within(rowOf('Alex Late'))
    fireEvent.click(late.getByRole('button', { name: 'No-show' }))
    await waitFor(() => expect(h.markNoShow).toHaveBeenCalledWith('a-1'))
    fireEvent.click(late.getByRole('button', { name: 'Check in' }))
    expect(h.checkIn).toHaveBeenCalledWith('Alex Late')
    fireEvent.click(late.getByRole('button', { name: 'Reschedule or cancel Alex Late' }))
    expect(screen.getByText('Reschedule or cancel dialog')).toBeTruthy()

    fireEvent.click(within(rowOf('Casey Waiting')).getByRole('button', { name: 'Room patient' }))
    expect(h.openFlow).toHaveBeenLastCalledWith('rooming', { appointment: 'a-3' })
    fireEvent.click(within(rowOf('Dana Ready')).getByRole('button', { name: 'Stroke flowsheet' }))
    expect(h.openFlow).toHaveBeenLastCalledWith('stroke-flowsheet', { appointment: 'a-4' })
    fireEvent.click(within(rowOf('Emery Room')).getByRole('button', { name: 'Check out' }))
    expect(h.openFlow).toHaveBeenLastCalledWith('checkout', { appointment: 'a-5' })
    fireEvent.click(within(rowOf('Harper Upcoming')).getByRole('button', { name: 'Reschedule' }))
    expect(h.openFlow).toHaveBeenLastCalledWith('reschedule', { appointment: 'a-8' })
  })
})
