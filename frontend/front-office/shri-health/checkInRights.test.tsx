import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { CheckInToggle } from '../src/components/appointment/CheckInToggle'
import type { Appointment } from '../src/types/appointment'
import { checkInRightsFor } from './checkInRights'

// D139 (#635 section B item 1): the medical assistant checks patients in like the desk, but only the
// desk and the administrator take a check-in back; the other clinicians see no button (D67).
// Synthetic data only (D12).
const session = vi.hoisted(() => ({ roles: ['FD'] as string[] }))
vi.mock('../../src/api/session', () => ({
  useSession: () => ({ state: { status: 'signed-in', session: { user: { id: 'u1', displayName: 'Test User', roles: session.roles, facilityIds: ['f1'] } } } }),
}))
vi.mock('../src/hooks/useToast', () => ({ useToast: () => ({ notify: () => undefined }) }))
// Main's look of the toggle (the redesign's is tested with the dashboard).
vi.mock('./foRedesign', () => ({ foRedesignOn: () => false }))
vi.mock('../src/hooks/useStore', () => ({ useStoreValue: () => null }))
vi.mock('../src/domain/actions', () => ({ checkInAppointment: () => ({ tokenNumber: 'MED-001' }), undoCheckIn: vi.fn() }))
const server = vi.hoisted(() => ({ checkInOnServer: vi.fn(async (..._args: unknown[]) => undefined) }))
vi.mock('./scheduling', () => ({
  checkInOnServer: server.checkInOnServer, undoCheckInOnServer: vi.fn(), loadAppointments: vi.fn(),
  needsSelfPayChoice: (e: unknown) => e instanceof Error && e.message === 'no insurance',
  isServerAppointment: () => true,
  serverQueueStatus: (a: Appointment) => (a.status === 'Checked-in' ? 'Waiting' : null),
}))

const booked = { appointmentId: 'a1', status: 'Confirmed', mode: 'In-person' } as unknown as Appointment
const arrived = { ...booked, status: 'Checked-in' } as unknown as Appointment
const show = (appointment: Appointment) => render(createElement(CheckInToggle, { appointment, patientName: 'Test Patient' }))

afterEach(cleanup)

describe('checkInRightsFor', () => {
  it('lets FD, MA and ADM check in, and only FD and ADM undo', () => {
    expect(checkInRightsFor(['FD'])).toEqual({ checkIn: true, undo: true })
    expect(checkInRightsFor(['ADM'])).toEqual({ checkIn: true, undo: true })
    expect(checkInRightsFor(['MA'])).toEqual({ checkIn: true, undo: false })
    for (const role of ['RN', 'MD', 'APP', 'BIL']) expect(checkInRightsFor([role])).toEqual({ checkIn: false, undo: false })
  })
})

describe('CheckInToggle', () => {
  it('gives the desk Check in, then a "Checked in" it can press to undo', () => {
    session.roles = ['FD']
    show(booked)
    expect(screen.getByRole('button', { name: /Check in/ })).toBeTruthy()
    cleanup()
    show(arrived)
    expect(screen.getByRole('button', { name: /Checked in/ }).getAttribute('aria-pressed')).toBe('true')
  })

  it('gives the medical assistant Check in, but no undo: the checked-in state is a plain status', () => {
    session.roles = ['MA']
    show(booked)
    expect(screen.getByRole('button', { name: /Check in/ })).toBeTruthy()
    cleanup()
    show(arrived)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText('Checked in')).toBeTruthy()
  })

  it('shows a nurse or a doctor no button at all', () => {
    for (const role of ['RN', 'MD']) {
      session.roles = [role]
      const { container } = show(booked)
      expect(container.textContent).toBe('')
      cleanup()
    }
  })
})

// Vimal 8146184451 (live test 28 Dec): check-in always sent selfPay: true, so no eligibility check ran.
describe('check-in and insurance (D15)', () => {
  it('checks in without selfPay, so the server uses the insurance and queues the eligibility check', async () => {
    session.roles = ['FD']
    server.checkInOnServer.mockClear()
    show(booked)
    fireEvent.click(screen.getByRole('button', { name: /Check in/ }))
    await waitFor(() => expect(server.checkInOnServer).toHaveBeenCalledTimes(1))
    expect(server.checkInOnServer.mock.calls[0]![2]).toEqual({ selfPay: false })
  })

  it('asks "Check in as self-pay?" when there is no insurance, and sends selfPay with its own key only then', async () => {
    session.roles = ['FD']
    server.checkInOnServer.mockClear()
    server.checkInOnServer.mockRejectedValueOnce(new Error('no insurance'))
    show(booked)
    fireEvent.click(screen.getByRole('button', { name: /Check in/ }))
    expect(await screen.findByText(/no active insurance on file/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Check in as self-pay' }))
    await waitFor(() => expect(server.checkInOnServer).toHaveBeenCalledTimes(2))
    const [first, second] = server.checkInOnServer.mock.calls
    expect(second![2]).toEqual({ selfPay: true })
    expect(second![1]).not.toBe(first![1])
  })

  // Vimal (review of c2a96ec9): the server replays a stored 422 for the same key, so Cancel, add insurance, Check in needs a new key.
  it('uses a new key for Check in after the desk cancels the self-pay question', async () => {
    session.roles = ['FD']
    server.checkInOnServer.mockClear()
    server.checkInOnServer.mockRejectedValueOnce(new Error('no insurance'))
    show(booked)
    fireEvent.click(screen.getByRole('button', { name: /Check in/ }))
    expect(await screen.findByText(/no active insurance on file/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByText(/no active insurance on file/)).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: /Check in/ }))
    await waitFor(() => expect(server.checkInOnServer).toHaveBeenCalledTimes(2))
    const [first, second] = server.checkInOnServer.mock.calls
    expect(second![2]).toEqual({ selfPay: false })
    expect(second![1]).not.toBe(first![1])
  })
})
