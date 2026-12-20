import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

// The doctor's My Day re-reads (Vimal's bug, #85 7615377927): on a live event and every 30 s, keeping
// the last value on screen while it re-reads. No network: the endpoints and the event stream are
// stand-ins. Synthetic IDs only (D12).
const live = vi.hoisted(() => ({ listeners: new Set<() => void>() }))
vi.mock('./opd', async (actual) => ({
  ...(await actual<object>()),
  userFacility: async () => ({ id: 'f1' }),
  signedInUser: () => ({ practitionerId: 'p1' }),
  onLiveChange: (listener: () => void) => {
    live.listeners.add(listener)
    return () => live.listeners.delete(listener)
  },
}))
const api = vi.hoisted(() => ({
  getStatusBoard: vi.fn(async () => ({ status: 200, data: { items: [] } })),
  listSlots: vi.fn(async () => ({ status: 200, data: { items: [] } })),
  listAppointments: vi.fn(async () => ({ status: 200, data: { items: [] } })),
}))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', async (actual) => ({ ...(await actual<object>()), ...api }))

const { LIVE_TYPES } = await import('./opd')
const { dayPatients, ownPatientsToday, useProviderDay } = await import('./myday')

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  live.listeners.clear()
  vi.clearAllMocks()
})

describe('My Day live sync', () => {
  it('listens for bookings, cancellations, reschedules, check-outs and patient changes', () => {
    for (const type of ['appointment.booked', 'appointment.cancelled', 'appointment.rescheduled', 'appointment.checked-out', 'patient.created', 'patient.updated'])
      expect(LIVE_TYPES).toContain(type)
  })

  it('re-reads the day on a live event, keeping the last value on screen meanwhile', async () => {
    const { result } = renderHook(() => useProviderDay('2026-12-01'))
    await waitFor(() => expect(result.current.status).toBe('done'))
    const before = api.getStatusBoard.mock.calls.length
    act(() => live.listeners.forEach((l) => l()))
    expect(result.current.status).toBe('done')
    await waitFor(() => expect(api.getStatusBoard.mock.calls.length).toBe(before + 1))
  })

  it('re-reads every 30 seconds and stops when the screen closes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { result, unmount } = renderHook(() => useProviderDay('2026-12-01'))
    await waitFor(() => expect(result.current.status).toBe('done'))
    const before = api.getStatusBoard.mock.calls.length
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(api.getStatusBoard.mock.calls.length).toBe(before + 1)
    unmount()
    await act(async () => vi.advanceTimersByTimeAsync(60_000))
    expect(api.getStatusBoard.mock.calls.length).toBe(before + 1)
    expect(live.listeners.size).toBe(0)
  })

  it('rests while the tab is hidden and re-reads once when it is shown again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let hidden = false
    const spy = vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    const { result, unmount } = renderHook(() => useProviderDay('2026-12-01'))
    await waitFor(() => expect(result.current.status).toBe('done'))
    const before = api.getStatusBoard.mock.calls.length
    hidden = true
    document.dispatchEvent(new Event('visibilitychange'))
    await act(async () => vi.advanceTimersByTimeAsync(90_000))
    act(() => live.listeners.forEach((l) => l()))
    expect(api.getStatusBoard.mock.calls.length).toBe(before)
    // Shown again with a live event at the same moment: one read, not two.
    hidden = false
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
      live.listeners.forEach((l) => l())
    })
    await waitFor(() => expect(api.getStatusBoard.mock.calls.length).toBe(before + 1))
    await act(async () => vi.advanceTimersByTimeAsync(1_000))
    expect(api.getStatusBoard.mock.calls.length).toBe(before + 1)
    expect(result.current.status).toBe('done')
    unmount()
    spy.mockRestore()
  })
})

describe('"Patients Today" and "Today\'s schedule" (#635 0.5b)', () => {
  const row = (id: string, code: string) => ({
    appointmentId: id, patient: { id: `pt-${id}`, display: 'Synthetic Patient' }, initials: 'SP', startAt: '2026-12-18T17:00:00Z',
    status: 'arrived', appointmentType: { code, display: code },
  })
  const day = (items: object[], appointments: object[] = []) => ({ items, slots: [], appointments }) as never

  it('counts the provider\'s own patients as the schedule lists them, with the clinic beside them', () => {
    const mine = day([row('a1', 'NEW'), row('a2', 'FU'), row('a3', 'FU')])
    expect(dayPatients(mine)).toHaveLength(3)
    expect(ownPatientsToday(mine, 10)).toEqual({ value: 3, sub: '1 new · 10 in the clinic' })
    expect(ownPatientsToday(mine, 3)).toEqual({ value: 3, sub: '1 new' })
  })

  it('falls back to the day\'s bookings when the board has no rows for the provider', () => {
    const booked = day([], [{ id: 'b1', patient: { id: 'pt-b1' }, startAt: '2026-12-21T17:00:00Z', status: 'booked', appointmentType: { code: 'NEW' } }])
    expect(dayPatients(booked).map((i) => i.appointmentId)).toEqual(['b1'])
    expect(ownPatientsToday(booked, 0).value).toBe(1)
  })
})
