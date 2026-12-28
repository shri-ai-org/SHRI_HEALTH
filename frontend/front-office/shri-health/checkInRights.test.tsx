import { cleanup, render, screen } from '@testing-library/react'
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
vi.mock('../src/hooks/useStore', () => ({ useStoreValue: () => null }))
vi.mock('./scheduling', () => ({
  checkInOnServer: vi.fn(), undoCheckInOnServer: vi.fn(), loadAppointments: vi.fn(),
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
