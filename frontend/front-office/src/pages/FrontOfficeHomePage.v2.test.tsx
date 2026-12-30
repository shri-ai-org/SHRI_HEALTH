import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../src/test/axe'
import type { OutpatientRow } from '../domain/outpatientSelectors'
import type { NeedsAttentionItem } from '../domain/selectors'
import { laneOf } from '../components/frontoffice/queueLanes'
import { FrontOfficeHomePage } from './FrontOfficeHomePage'

// The redesigned dashboard (VITE_FEATURE_FO_REDESIGN on). Synthetic data only: one row per status,
// so every status keeps its words and every button keeps its handler.
const h = vi.hoisted(() => ({
  navigate: vi.fn(),
  checkIn: vi.fn(),
  returnGuestPass: vi.fn(),
  rows: [] as unknown[],
  appointments: [] as unknown[],
  attention: [] as unknown[],
}))

vi.mock('../../shri-health/foRedesign', () => ({ foRedesignOn: () => true }))
vi.mock('../hooks/useStore', () => ({
  useStoreValue: (fn: (...args: unknown[]) => unknown) => {
    switch (fn.name) {
      case 'getOutpatients':
        return { rows: h.rows, counts: { today: 8, 'check-in': 2, waiting: 3, 'with-doctor': 2, done: 2, upcoming: 0 }, teleconsults: 0 }
      case 'getAppointmentsForDate':
        return h.appointments
      case 'getNeedsAttention':
        return h.attention
      case 'getQueueView':
        return { waiting: [] }
      case 'getBillingOverview':
        return { dueAmount: 0 }
      case 'getInpatientRows':
        return []
      default:
        return {}
    }
  },
}))
vi.mock('react-router-dom', async (importOriginal) => ({ ...(await importOriginal<object>()), useNavigate: () => h.navigate }))
vi.mock('../hooks/useNow', () => ({ useNow: () => Date.UTC(2026, 11, 30, 18, 0) }))
vi.mock('../hooks/useToast', () => ({ useToast: () => ({ notify: vi.fn() }) }))
vi.mock('../flows/useFlow', () => ({ useFlow: () => ({ openFlow: vi.fn() }) }))
vi.mock('../domain/actions', () => ({ returnGuestPass: h.returnGuestPass }))
vi.mock('../components/todo/TodoCard', () => ({ TodoCard: () => <p>To-do card</p> }))
vi.mock('../components/appointment/CheckInToggle', () => ({
  CheckInToggle: ({ patientName }: { patientName?: string }) => (
    <button type="button" onClick={() => h.checkIn(patientName)}>
      Check in {patientName}
    </button>
  ),
}))
// The list itself is tested with its own page; here it shows each booking's status control.
vi.mock('../components/appointment/AppointmentsTable', () => ({
  AppointmentsTable: ({ appointments, renderStatus }: { appointments: { appointmentId: string }[]; renderStatus: (a: unknown) => unknown }) => (
    <ul aria-label="Booking statuses">
      {appointments.map((a) => (
        <li key={a.appointmentId}>{renderStatus(a) as never}</li>
      ))}
    </ul>
  ),
}))
vi.mock('../../shri-health/client', async (importOriginal) => ({ ...(await importOriginal<object>()), REAL_API: true }))
vi.mock('../../shri-health/scheduling', () => ({ loadAppointments: () => Promise.resolve() }))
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
    ...over,
    appointment: over.appointment === null ? null : { appointmentId: `a-${id}`, status: 'Confirmed', ...over.appointment },
  } as unknown as OutpatientRow
}

const ROWS = [
  row('1', 'Alex Late', { lateMinutes: 12 }),
  row('2', 'Blair Unpaid', { appointment: { status: 'Pending' } }),
  row('3', 'Casey Waiting', { stage: 'waiting', appointment: { serverVisitStatus: 'checked-in' } }),
  row('4', 'Dana Ready', { stage: 'waiting', appointment: { serverVisitStatus: 'roomed' } }),
  row('5', 'Emery Called', { stage: 'called', token: { status: 'Called' } as never }),
  row('6', 'Finley Room', { stage: 'in-room', token: { status: 'In consultation' } as never }),
  row('7', 'Gray Done', { stage: 'done', token: { status: 'Completed' } as never }),
  row('8', 'Harper Absent', { stage: 'done', token: { status: 'No-show' } as never }),
  row('9', 'Indy Later', { stage: 'upcoming' }),
]

const APPOINTMENTS = [
  { appointmentId: 'b1', status: 'Confirmed', token: null, patient: { name: 'Alex Late' } },
  { appointmentId: 'b2', status: 'Checked-in', token: { status: 'Waiting' }, patient: { name: 'Casey Waiting' } },
  { appointmentId: 'b3', status: 'Checked-in', token: { status: 'Called' }, patient: { name: 'Emery Called' } },
  { appointmentId: 'b4', status: 'Completed', token: { status: 'Completed' }, patient: { name: 'Gray Done' } },
  { appointmentId: 'b5', status: 'Checked-in', token: { status: 'No-show' }, patient: { name: 'Harper Absent' } },
]

const ATTENTION: NeedsAttentionItem[] = [
  { id: 'n1', tone: 'critical', title: 'Payment failed', detail: 'BIL-1 · Test', action: { kind: 'bill', patientId: 'p-2', paymentId: 'pay-1' } },
  { id: 'n2', tone: 'warning', title: 'Patient awaiting doctor', detail: 'Casey Waiting has waited 51 minutes', action: { kind: 'open', label: 'Outpatients', to: '/patients/outpatients?filter=waiting' } },
  { id: 'n3', tone: 'warning', title: 'Guest pass overdue', detail: 'Pass GP-1', action: { kind: 'return-pass', passId: 'GP-1' } },
]

function show() {
  return render(
    <MemoryRouter>
      <FrontOfficeHomePage />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  h.rows = ROWS
  h.appointments = APPOINTMENTS
  h.attention = ATTENTION
})
afterEach(cleanup)

describe('queue lanes', () => {
  it('puts each status in its lane, with main’s words, and leaves out later days, no-shows and cancellations', () => {
    expect(ROWS.map((r) => laneOf(r))).toEqual(['check-in', 'check-in', 'waiting', 'ready', 'in-room', 'in-room', 'done', null, null])
  })
})

describe('the redesigned front desk dashboard', () => {
  it('shows only the two figures the real API has, each opening its place', () => {
    show()
    const glance = screen.getByRole('region', { name: 'Today at a glance' })
    expect(within(glance).getByRole('link', { name: /8\s*Outpatients today/ }).getAttribute('href')).toBe('/patients/outpatients')
    expect(within(glance).getByRole('link', { name: /3\s*Waiting for consultation/ }).getAttribute('href')).toBe('/patients/outpatients?filter=waiting')
    expect(within(glance).getAllByRole('link')).toHaveLength(2)
    expect(screen.queryByText('Inpatients')).toBeNull()
    expect(screen.queryByText('Payment pending today')).toBeNull()
  })

  it('shows a lane per status with its count, late minutes, and the status word where it differs from the lane', () => {
    show()
    const lane = (name: string) => screen.getByRole('region', { name })
    expect(within(lane('To check in, 2')).getByText('12 min late')).toBeTruthy()
    expect(within(lane('To check in, 2')).getByText('Payment pending')).toBeTruthy()
    expect(within(lane('Waiting for consultation, 1')).getByText('Casey Waiting')).toBeTruthy()
    expect(within(lane('Ready for clinician, 1')).getByText('Dana Ready')).toBeTruthy()
    expect(within(lane('In room, 2')).getByText('Called')).toBeTruthy()
    expect(within(lane('Completed, 1')).getByText('Gray Done')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Harper Absent/ })).toBeNull()
  })

  it('opens the patient from a lane row', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Dana Ready/ }))
    expect(h.navigate).toHaveBeenCalledWith('/patients/p-4')
  })

  it('keeps every status control in today’s list', () => {
    show()
    const list = screen.getByRole('list', { name: 'Booking statuses' })
    fireEvent.click(within(list).getByRole('button', { name: 'Check in Alex Late' }))
    expect(h.checkIn).toHaveBeenCalledWith('Alex Late')
    expect(within(list).getByRole('button', { name: 'Check in Casey Waiting' })).toBeTruthy()
    expect(within(list).getByText('With doctor')).toBeTruthy()
    expect(within(list).getByText('Completed')).toBeTruthy()
    expect(within(list).getByText('No-show')).toBeTruthy()
  })

  it('keeps each attention item’s action', () => {
    show()
    const panel = screen.getByRole('region', { name: 'Needs attention' })
    fireEvent.click(within(panel).getByRole('button', { name: /View bill/ }))
    expect(h.navigate).toHaveBeenCalledWith('/payments/pay-1')
    fireEvent.click(within(panel).getByRole('button', { name: 'Outpatients' }))
    expect(h.navigate).toHaveBeenCalledWith('/patients/outpatients?filter=waiting')
    fireEvent.click(within(panel).getByRole('button', { name: /Return/ }))
    expect(h.returnGuestPass).toHaveBeenCalledWith('GP-1')
  })

  it('says so calmly when nothing needs attention', () => {
    h.attention = []
    show()
    expect(screen.getByText('Nothing needs attention right now.')).toBeTruthy()
  })

  it('keeps Register Patient and the quick actions, with no Collect payment on the real API', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Register Patient/ }))
    expect(h.navigate).toHaveBeenLastCalledWith('/register/new')
    const quick = screen.getByRole('group', { name: 'Quick actions' })
    fireEvent.click(within(quick).getByRole('button', { name: /Find patient/ }))
    expect(h.navigate).toHaveBeenLastCalledWith('/patients')
    fireEvent.click(within(quick).getByRole('button', { name: /Register patient/ }))
    expect(h.navigate).toHaveBeenLastCalledWith('/register/new')
    expect(within(quick).queryByRole('button', { name: /Collect payment/ })).toBeNull()
    expect(screen.getByText('To-do card')).toBeTruthy()
  })

  it('has no axe violations', async () => {
    const { container } = show()
    expect(await axeViolations(container)).toEqual([])
  })
})
