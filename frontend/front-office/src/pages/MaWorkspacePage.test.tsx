import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../src/test/axe'
import type { OutpatientRow } from '../domain/outpatientSelectors'
import type { Patient } from '../types/patient'
import { GroupedVitals, RoomingWorkspace } from '../flows/rooming/RoomingWorkspace'
import { NavRail } from '../components/layout/NavRail'
import { MaWorkspacePage } from './MaWorkspacePage'

// The medical assistant's workspace (VITE_FEATURE_FO_REDESIGN on). Synthetic data only.
const h = vi.hoisted(() => ({ navigate: vi.fn(), rows: [] as unknown[] }))

vi.mock('../../shri-health/foRedesign', () => ({ foRedesignOn: () => true }))
vi.mock('../hooks/useStore', () => ({ useStoreValue: (fn: { name: string }) => (fn.name === 'getOutpatients' ? { rows: h.rows, counts: {}, teleconsults: 0 } : undefined) }))
vi.mock('../hooks/useNow', () => ({ useNow: () => Date.UTC(2026, 11, 30, 18, 0) }))
vi.mock('react-router-dom', async (importOriginal) => ({ ...(await importOriginal<object>()), useNavigate: () => h.navigate }))
vi.mock('../../shri-health/scheduling', () => ({ loadAppointments: () => Promise.resolve() }))
// The flow itself is tested on main; here, which visit the workspace hands it and in which layout.
vi.mock('../flows/rooming/RoomingFlow', () => ({
  RoomingFlow: ({ params, layout }: { params: { appointment?: string }; layout?: string }) => <p>{`Rooming ${params.appointment} in the ${layout}`}</p>,
}))
vi.mock('../hooks/useNavBadges', () => ({ useNavBadges: () => ({ '/patients': { count: 7, tone: 'info', label: '7 waiting for consultation' } }) }))
vi.mock('../../shri-health/admin/access', () => ({ useAdminAccess: () => ({ isAdmin: false }) }))
vi.mock('../../shri-health/rooming', () => ({ useMayRoom: () => true }))

function row(id: string, name: string, over: Omit<Partial<OutpatientRow>, 'appointment'> & { appointment?: Record<string, unknown> }): OutpatientRow {
  return {
    id,
    kind: 'booking',
    stage: 'waiting',
    token: null,
    patient: { patientId: `p-${id}`, name, uhid: `MRN-${id}`, age: 40, sex: 'Female' },
    provider: { name: 'Dr. Test Provider', room: 'Room 2' },
    mode: 'In person',
    date: '2026-12-30',
    time: '10:00',
    at: 0,
    lateMinutes: null,
    ...over,
    appointment: { appointmentId: `a-${id}`, status: 'Checked-in', reason: 'Follow-up', serverVisitStatus: 'checked-in', ...over.appointment },
  } as unknown as OutpatientRow
}

beforeEach(() => {
  vi.clearAllMocks()
  h.rows = [
    row('1', 'Alex Waiting', {}),
    row('2', 'Blair Ready', { appointment: { serverVisitStatus: 'roomed' } }),
    row('3', 'Casey Called', { stage: 'called', token: { status: 'Called' } as never }),
    row('4', 'Dana Arriving', { stage: 'to-check-in', appointment: { status: 'Confirmed' } }),
  ]
})
afterEach(cleanup)

function show() {
  return render(
    <MemoryRouter>
      <MaWorkspacePage />
    </MemoryRouter>,
  )
}

describe('the medical assistant workspace', () => {
  it('queues the checked-in patients only, with a pill where the status is not waiting', () => {
    show()
    const queue = screen.getByRole('navigation', { name: /Queue/ })
    expect(within(queue).getAllByRole('button').map((b) => b.textContent)).toEqual([
      expect.stringContaining('Alex Waiting'),
      expect.stringContaining('Blair Ready'),
      expect.stringContaining('Casey Called'),
    ])
    expect(within(queue).queryByText('Waiting for consultation')).toBeNull()
    expect(within(queue).getByText('Ready for clinician')).toBeTruthy()
  })

  it('opens the existing rooming flow in the workspace for a waiting patient', () => {
    show()
    expect(screen.getByText('Rooming a-1 in the workspace')).toBeTruthy()
    expect(within(screen.getByRole('navigation', { name: /Queue/ })).getByRole('button', { name: /Alex Waiting/ }).getAttribute('aria-current')).toBe('true')
  })

  it('shows a roomed patient without rooming again, and opens their record', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Blair Ready/ }))
    expect(screen.queryByText(/^Rooming /)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open patient' }))
    expect(h.navigate).toHaveBeenCalledWith('/patients/p-2')
  })

  it('has no axe violations', async () => {
    const { container } = show()
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('the rooming workspace frame', () => {
  const patient = { patientId: 'p-1', name: 'Alex Waiting', uhid: 'MRN-1', age: 40, sex: 'Female' } as unknown as Patient

  it('shows the allergy chips and "This visit" from loaded data only, and hides it when there is none', () => {
    const { rerender } = render(
      <RoomingWorkspace patient={patient} reason="Follow-up" allergies={['Penicillin']} medications={[{ name: 'Lisinopril', dose: '10 mg daily' }]}>
        <p>Step panel</p>
      </RoomingWorkspace>,
    )
    expect(screen.getAllByText('Penicillin')).toHaveLength(2)
    const visit = screen.getByRole('complementary', { name: 'This visit' })
    expect(within(visit).getByText('Follow-up')).toBeTruthy()
    expect(within(visit).getByText('Lisinopril')).toBeTruthy()
    rerender(
      <RoomingWorkspace patient={patient} reason="" allergies={[]} medications={[]}>
        <p>Step panel</p>
      </RoomingWorkspace>,
    )
    expect(screen.queryByRole('complementary', { name: 'This visit' })).toBeNull()
  })

  it('groups the vitals with units in the fields and shows the flow’s own messages', async () => {
    const onChange = vi.fn()
    const vitals = { systolic: '', diastolic: '', heartRate: '', temperature: '', oxygenSaturation: '', weight: '', height: '' }
    const { container } = render(<GroupedVitals vitals={vitals} errors={{ heartRate: 'Enter a heart rate between 20 and 250.' }} disabled={false} onChange={onChange} />)
    expect(screen.getAllByRole('group').map((g) => g.querySelector('legend')?.textContent ?? '')).toEqual(['Blood pressure', 'Heart and oxygen', '', 'Body'])
    const heart = screen.getByLabelText('Heart rate')
    expect(heart.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText('Enter a heart rate between 20 and 250.')).toBeTruthy()
    await userEvent.type(screen.getByLabelText('Systolic'), '1')
    expect(onChange).toHaveBeenCalledWith('systolic', '1')
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('the navigation rail', () => {
  it('names every destination with its count, and expands to show the names', async () => {
    render(
      <MemoryRouter>
        <NavRail />
      </MemoryRouter>,
    )
    expect(screen.getByRole('link', { name: 'Patients, 7 waiting for consultation' })).toBeTruthy()
    const toggle = screen.getByRole('button', { name: 'Expand navigation' })
    await userEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByText('Patients')).toBeTruthy()
  })
})
