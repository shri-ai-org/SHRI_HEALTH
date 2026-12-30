import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../src/test/axe'
import type { OutpatientRow } from '../domain/outpatientSelectors'
import type { NeedsAttentionItem } from '../domain/selectors'
import { laneOf } from '../components/frontoffice/queueLanes'
import { FrontOfficeHomePage } from './FrontOfficeHomePage'

// The redesigned dashboard (VITE_FEATURE_FO_REDESIGN on). Synthetic data only: one row per status,
// so every status keeps its words and every control keeps its handler and condition.
const NOW = Date.UTC(2026, 11, 30, 18, 0)
const h = vi.hoisted(() => ({
  navigate: vi.fn(),
  checkIn: vi.fn(),
  markNoShow: vi.fn(),
  returnGuestPass: vi.fn(),
  rows: [] as unknown[],
  attention: [] as unknown[],
}))

vi.mock('../../shri-health/foRedesign', () => ({ foRedesignOn: () => true }))
vi.mock('../../shri-health/user', () => ({ useCurrentUser: () => ({ name: 'Test Desk', role: 'Front desk' }) }))
vi.mock('../hooks/useStore', () => ({
  useStoreValue: (fn: (...args: unknown[]) => unknown) => {
    switch (fn.name) {
      case 'getOutpatients':
        return { rows: h.rows, counts: { today: 10, 'check-in': 3, waiting: 2, 'with-doctor': 1, done: 3, upcoming: 0 }, teleconsults: 0 }
      case 'getAppointmentsForDate':
        return []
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
vi.mock('../hooks/useNow', () => ({ useNow: () => NOW }))
vi.mock('../hooks/useToast', () => ({ useToast: () => ({ notify: vi.fn() }) }))
vi.mock('../hooks/useCareStatus', () => ({ usePatientCareStatus: () => ({}) }))
vi.mock('../flows/useFlow', () => ({ useFlow: () => ({ openFlow: vi.fn() }) }))
vi.mock('../domain/actions', () => ({ returnGuestPass: h.returnGuestPass, markNoShow: h.markNoShow }))
vi.mock('../components/todo/TodoCard', () => ({ TodoCard: () => <p>To-do card</p> }))
vi.mock('../components/appointment/CheckInToggle', () => ({
  CheckInToggle: ({ patientName, variant }: { patientName?: string; variant?: string }) => (
    <button type="button" data-variant={variant} onClick={() => h.checkIn(patientName)}>
      Check in {patientName}
    </button>
  ),
}))
vi.mock('../../shri-health/client', async (importOriginal) => ({ ...(await importOriginal<object>()), REAL_API: true }))
vi.mock('../../shri-health/scheduling', () => ({ loadAppointments: () => Promise.resolve(), isServerAppointment: () => false, markNoShowOnServer: vi.fn() }))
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
    time: '10:00',
    at: NOW + 15 * 60000,
    lateMinutes: null,
    canMarkNoShow: false,
    ...over,
    appointment: over.appointment === null ? null : { appointmentId: `a-${id}`, status: 'Confirmed', ...over.appointment },
  } as unknown as OutpatientRow
}

const ROWS = [
  row('1', 'Alex Late', { lateMinutes: 12, at: NOW - 12 * 60000, canMarkNoShow: true }),
  row('2', 'Blair Soon', {}),
  row('3', 'Cory Unpaid', { appointment: { status: 'Pending' } }),
  row('4', 'Casey Waiting', { stage: 'waiting', token: { status: 'Waiting', waitingMinutes: 24, position: 1 } as never, appointment: { status: 'Checked-in', serverVisitStatus: 'checked-in' } }),
  row('5', 'Dana Ready', { stage: 'waiting', appointment: { status: 'Checked-in', serverVisitStatus: 'roomed' } }),
  row('6', 'Emery Called', { stage: 'called', token: { status: 'Called' } as never, appointment: { status: 'Checked-in' } }),
  row('7', 'Gray Done', { stage: 'done', token: { status: 'Completed' } as never, appointment: { status: 'Completed' } }),
  row('8', 'Harper Absent', { stage: 'done', token: { status: 'No-show' } as never, appointment: { status: 'Checked-in' } }),
  row('9', 'Indy Cancelled', { stage: 'done', token: null, appointment: { status: 'Cancelled' } }),
  row('10', 'Jo Later', { stage: 'upcoming', date: '2027-01-02' }),
]

const ATTENTION: NeedsAttentionItem[] = [
  { id: 'n1', tone: 'critical', title: 'Payment failed', detail: 'BIL-1 · Test · $8,500.00 still due.', action: { kind: 'bill', patientId: 'p-3', paymentId: 'pay-1' } },
  { id: 'n2', tone: 'warning', title: 'Patient awaiting doctor', detail: 'Casey Waiting has waited 24 minutes', action: { kind: 'open', label: 'Outpatients', to: '/patients/outpatients?filter=waiting' } },
]

function show() {
  return render(
    <MemoryRouter>
      <FrontOfficeHomePage />
    </MemoryRouter>,
  )
}
const tab = (name: RegExp) => within(screen.getByRole('group', { name: 'Show by status' })).getByRole('button', { name })
const rowOf = (name: string) => within(screen.getByRole('region', { name: /Today's appointments/ })).getByRole('button', { name }).closest('[data-testid=outpatient-row]') as HTMLElement

beforeEach(() => {
  vi.clearAllMocks()
  h.rows = ROWS
  h.attention = ATTENTION
})
afterEach(cleanup)

describe('queue lanes', () => {
  it('puts each status in its lane with main’s words, and leaves out no-shows, cancellations and later days', () => {
    expect(ROWS.map((r) => laneOf(r))).toEqual(['check-in', 'check-in', 'check-in', 'waiting', 'ready', 'in-room', 'done', null, null, null])
  })
})

describe('the redesigned front desk dashboard', () => {
  it('shows three figure cards in one pattern from the real counts, each opening its place, and the day under the welcome', () => {
    show()
    const glance = screen.getByRole('region', { name: 'Today at a glance' })
    const links = within(glance).getAllByRole('link')
    expect(links.map((l) => l.getAttribute('href'))).toEqual(['/patients/outpatients', '/patients/outpatients?filter=waiting', '/patients/outpatients?filter=check-in'])
    // Checked in (waiting, ready, called, seen), waiting, to check in: each "of N today".
    expect(links.map((l) => l.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
      expect.stringMatching(/^Checked in\s?4\s?of 10 today$/),
      expect.stringMatching(/^Waiting for consultation\s?\d+\s?of 10 today$/),
      expect.stringMatching(/^To check in\s?\d+\s?of 10 today$/),
    ])
    expect(screen.getByText(/booked for today · 1 no-show · 1 cancelled/)).toBeTruthy()
    // The list's count is the sum of its tabs (the active rows), not the day's total.
    expect(within(screen.getByRole('region', { name: /Today's appointments/ })).getAllByRole('heading')[0].textContent).toContain('7')
  })

  it('names the next patient in its own card with the one large Check in', () => {
    show()
    const card = screen.getByRole('region', { name: 'Next patient' })
    expect(within(card).getByRole('button', { name: 'Alex Late' })).toBeTruthy()
    expect(within(card).getByText(/12 min late/)).toBeTruthy()
    expect(within(card).getByText(/Dr\. Test Provider · Room 2/)).toBeTruthy()
    const checkIn = within(card).getByRole('button', { name: 'Check in Alex Late' })
    expect(checkIn.getAttribute('data-variant')).toBe('primary')
    fireEvent.click(checkIn)
    expect(h.checkIn).toHaveBeenCalledWith('Alex Late')
  })

  it('times every row still to arrive, says Next in the timing column, and keeps No-show one click away', () => {
    show()
    expect(within(rowOf('Alex Late')).getByText('Next · 12 min late')).toBeTruthy()
    expect(within(rowOf('Blair Soon')).getByText('in 15 min')).toBeTruthy()
    // A row with a real status keeps its pill instead of a time.
    expect(within(rowOf('Cory Unpaid')).getByText('Payment pending')).toBeTruthy()
    const late = rowOf('Alex Late')
    // Every row's Check in is the quiet one; the Next patient card holds the solid button.
    expect(within(late).getByRole('button', { name: 'Check in Alex Late' }).getAttribute('data-variant')).toBe('ghost')
    fireEvent.click(within(late).getByRole('button', { name: 'No-show' }))
    expect(h.markNoShow).toHaveBeenCalledWith('a-1')
    fireEvent.click(within(rowOf('Blair Soon')).getByRole('button', { name: 'Check in Blair Soon' }))
    expect(h.checkIn).toHaveBeenCalledWith('Blair Soon')
  })

  it('draws a Now line between the bookings already due and those still to come', () => {
    show()
    const items = within(screen.getByRole('region', { name: /Today's appointments/ })).getAllByRole('listitem')
    const nowAt = items.findIndex((li) => li.getAttribute('data-testid') === 'now-line')
    expect(items[nowAt].textContent).toMatch(/^Now, .*(AM|PM)/)
    expect(items[nowAt - 1].textContent).toContain('Alex Late')
    expect(items[nowAt + 1].textContent).toContain('Blair Soon')
  })

  it('tints a late row by how late: words only under 5 min, amber to 15, coral with a rail past 15', () => {
    h.rows = [row('a', 'Ann Three', { lateMinutes: 3, at: NOW - 3 * 60000 }), row('b', 'Ben Ten', { lateMinutes: 10, at: NOW - 10 * 60000 }), row('c', 'Cal Twenty', { lateMinutes: 20, at: NOW - 20 * 60000 })]
    show()
    expect(rowOf('Ann Three').className).not.toMatch(/outpatient-row-late/)
    expect(rowOf('Ben Ten').className).toContain('outpatient-row-late-amber')
    expect(rowOf('Cal Twenty').className).toContain('outpatient-row-late-coral')
  })

  it('bolds the minutes a patient has waited, in coral past an hour', () => {
    h.attention = [{ ...ATTENTION[1], id: 'n3', detail: 'Pat Long has waited 75 minutes' }, ATTENTION[1]]
    show()
    const card = screen.getByRole('region', { name: /Needs attention/ })
    const long = within(card).getByText('75 minutes')
    expect(long.tagName).toBe('STRONG')
    expect(long.className).toContain('--fo-critical-fg')
    expect(within(card).getByText('24 minutes').className).not.toContain('--fo-critical-fg')
  })

  it('shows how long and the place in the queue on the Waiting tab, without a repeated pill', () => {
    show()
    fireEvent.click(tab(/Waiting for consultation/))
    const waiting = rowOf('Casey Waiting')
    expect(within(waiting).getByText('24 min waiting')).toBeTruthy()
    expect(within(waiting).getByText('1st in queue')).toBeTruthy()
    expect(within(waiting).queryByText('Waiting for consultation')).toBeNull()
  })

  it('keeps the other statuses on their tabs', () => {
    show()
    fireEvent.click(tab(/Ready for clinician/))
    expect(rowOf('Dana Ready')).toBeTruthy()
    fireEvent.click(tab(/In room/))
    expect(within(rowOf('Emery Called')).getByText('Called')).toBeTruthy()
    fireEvent.click(tab(/Completed/))
    expect(rowOf('Gray Done')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Harper Absent' })).toBeNull()
  })

  it('opens a patient from the row menu', () => {
    show()
    fireEvent.click(within(rowOf('Blair Soon')).getByRole('button', { name: 'More for Blair Soon' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Open patient' }))
    expect(h.navigate).toHaveBeenCalledWith('/patients/p-2')
  })

  it('keeps each attention action and links to the card from the welcome', () => {
    show()
    const panel = screen.getByRole('region', { name: /Needs attention/ })
    fireEvent.click(within(panel).getByRole('button', { name: /View bill/ }))
    expect(h.navigate).toHaveBeenCalledWith('/payments/pay-1')
    fireEvent.click(within(panel).getByRole('button', { name: 'Outpatients' }))
    expect(h.navigate).toHaveBeenCalledWith('/patients/outpatients?filter=waiting')
    expect(screen.getByRole('button', { name: '2 need attention · View' })).toBeTruthy()
  })

  it('keeps Register Patient, and has no Quick actions on the real API (Collect payment is sample-only)', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Register Patient/ }))
    expect(h.navigate).toHaveBeenLastCalledWith('/register/new')
    expect(screen.queryByRole('region', { name: /Quick actions/ })).toBeNull()
    expect(screen.getByText('To-do card')).toBeTruthy()
  })

  it('says so calmly when nothing needs attention', () => {
    h.attention = []
    show()
    expect(screen.getByText('Nothing needs attention right now.')).toBeTruthy()
  })

  it('has no axe violations', async () => {
    const { container } = show()
    expect(await axeViolations(container)).toEqual([])
  })
})
