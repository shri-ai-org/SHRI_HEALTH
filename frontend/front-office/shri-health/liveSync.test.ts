import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

// The dashboards' live sync (Vimal's bug, #85 7615377927): every booking event re-reads today's
// bookings, and the clinic's day follows the clock while the tab stays open. No network: the
// generated endpoints are stand-ins and the event stream is a fake. Synthetic facility only (D12).
const api = vi.hoisted(() => ({
  listBookableFacilities: vi.fn(async () => ({ status: 200, data: { items: [{ id: 'f1', name: 'Test clinic', timeZone: 'America/Los_Angeles' }] } })),
  listBookableProviders: vi.fn(async () => ({ status: 200, data: { items: [] } })),
  listBookableAppointmentTypes: vi.fn(async () => ({ status: 200, data: { items: [] } })),
  listAppointments: vi.fn(async () => ({ status: 200, data: { items: [] } })),
}))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', async (actual) => ({ ...(await actual<object>()), ...api }))
vi.mock('./patients', async (actual) => ({ ...(await actual<object>()), loadCandidates: vi.fn(async () => undefined) }))

class FakeEventSource {
  static last: FakeEventSource | null = null
  listeners = new Map<string, () => void>()
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener(type: string, listener: () => void) {
    this.listeners.set(type, listener)
  }
  close() {}
}
const realEventSource = globalThis.EventSource
beforeAll(() => {
  globalThis.EventSource = FakeEventSource as unknown as typeof EventSource
})
afterAll(() => {
  globalThis.EventSource = realEventSource
})

const { LIVE_TYPES, loadAppointments } = await import('./scheduling')
const { getState, setState } = await import('../src/domain/store')
const { todayKey } = await import('../src/domain/time')

const NEW_TYPES = ['appointment.booked', 'appointment.cancelled', 'appointment.rescheduled', 'appointment.checked-out', 'patient.created', 'patient.updated']

describe('front office live sync', () => {
  it('listens for bookings, cancellations, reschedules, check-outs and patient changes', () => {
    for (const type of NEW_TYPES) expect(LIVE_TYPES).toContain(type)
  })

  it('re-reads today’s bookings on an event of each new type', async () => {
    await loadAppointments(todayKey(), 1)
    const source = FakeEventSource.last!
    for (const type of NEW_TYPES) {
      const before = api.listAppointments.mock.calls.length
      source.listeners.get(type)!()
      await vi.waitFor(() => expect(api.listAppointments.mock.calls.length).toBeGreaterThan(before))
    }
  })

  it('moves the dashboard to the clinic’s new day when the day turns over in an open tab', async () => {
    setState((state) => ({ ...state, today: '2000-01-01' }))
    await loadAppointments(todayKey(), 1)
    expect(getState().today).toBe(todayKey())
  })
})

describe('appointment mode from the server', () => {
  it('reads a video visit from the appointment’s own type, without the bookable list', async () => {
    const appt = (id: string, telehealth?: boolean) => ({
      id,
      status: 'booked',
      startAt: '2026-12-28T17:00:00Z',
      patient: { id: 'p1' },
      provider: { id: 'u1' },
      appointmentType: { id: `t-${id}`, ...(telehealth === undefined ? {} : { telehealth }) },
    })
    api.listAppointments.mockResolvedValueOnce({ status: 200, data: { items: [appt('a-video', true), appt('a-clinic', false)] } } as never)
    const mapped = await loadAppointments(todayKey(), 1)
    const mode = (id: string) => mapped.find((a) => a.appointmentId === id)?.mode
    expect(mode('a-video')).toBe('Teleconsult')
    expect(mode('a-clinic')).toBe('In person')
  })
})
