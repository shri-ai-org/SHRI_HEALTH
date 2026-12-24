import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { PreRegistration } from '../../../src/api/generated/model'
import { axeViolations } from '../../../src/test/axe'
import { setClinicTimeZone } from '../domain/time'
import { PreRegistrationsPanel, type PreRegistrationHandlers } from './PreRegistrationsPage'

// Synthetic data only.
const PENDING = {
  id: '6f1c2b0e-0000-4000-8000-000000000001',
  status: 'pending',
  restricted: false,
  entrySource: 'patient-portal',
  submittedAt: '2026-12-21T18:30:00Z',
  details: { name: { family: 'Testpatient', given: ['Alex'] }, birthDate: '1990-02-03', reasonForVisit: 'Headache' },
} as unknown as PreRegistration

function handlers(over: Partial<PreRegistrationHandlers> = {}): PreRegistrationHandlers {
  return {
    load: vi.fn().mockResolvedValue({ kind: 'ok', items: [PENDING] }),
    accept: vi.fn().mockResolvedValue({ kind: 'done', patientId: 'p-1' }),
    facilities: vi.fn().mockResolvedValue([]),
    reject: vi.fn().mockResolvedValue({ kind: 'done' }),
    ...over,
  }
}

afterEach(() => { vi.unstubAllEnvs(); Reflect.deleteProperty(window, 'SpeechRecognition'); Reflect.deleteProperty(window, 'isSecureContext') })

describe('PreRegistrationsPanel', () => {
  setClinicTimeZone('America/Los_Angeles')

  it('lists a pending pre-registration in U.S. date and 12-hour Pacific time, without axe violations', async () => {
    render(<PreRegistrationsPanel handlers={handlers()} />)
    expect(await screen.findByText('Alex Testpatient')).toBeTruthy()
    expect(screen.getByText(/Born 02\/03\/1990 · Sent Dec 21, 2026, 10:30 AM · Headache/)).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('accepts after the ID is chosen, then says the patient is registered', async () => {
    const h = handlers()
    render(<PreRegistrationsPanel handlers={h} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Review Alex Testpatient' }))
    fireEvent.click(screen.getByRole('button', { name: 'Accept and register' }))
    expect(await screen.findByText('Select the photo ID you checked')).toBeTruthy()
    expect(h.accept).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText(/Photo ID checked/), { target: { value: 'drivers-license' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept and register' }))
    await waitFor(() => expect(h.accept).toHaveBeenCalledWith(PENDING.id, expect.objectContaining({ idDocumentType: 'drivers-license' }), false))
    expect(await screen.findByText('Alex Testpatient is registered.')).toBeTruthy()
    expect(h.load).toHaveBeenCalledTimes(2)
  })

  it('rejects with a reason, needs detail for Other, and says nothing is sent', async () => {
    const h = handlers()
    render(<PreRegistrationsPanel handlers={h} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Review Alex Testpatient' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reject pre-registration' }))
    expect(await screen.findByText('Choose why you are rejecting it')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Reason for rejecting/), { target: { value: 'other' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reject pre-registration' }))
    expect(await screen.findByText('Say why')).toBeTruthy()
    expect(h.reject).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText(/More detail/), { target: { value: 'Test sign-up by staff' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reject pre-registration' }))
    await waitFor(() => expect(h.reject).toHaveBeenCalledWith(PENDING.id, { reasonCode: 'other', reasonText: 'Test sign-up by staff' }))
    expect(await screen.findByText("Alex Testpatient's pre-registration is rejected. Nothing is sent to them.")).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('asks for a reason after a possible duplicate and accepts anyway with it', async () => {
    const accept = vi.fn().mockResolvedValueOnce({ kind: 'duplicate' }).mockResolvedValueOnce({ kind: 'done' })
    render(<PreRegistrationsPanel handlers={handlers({ accept })} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Review Alex Testpatient' }))
    fireEvent.change(screen.getByLabelText(/Photo ID checked/), { target: { value: 'passport' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept and register' }))
    expect(await screen.findByText('This may be a patient who is already registered.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Why it's a different patient/), { target: { value: 'Different date of birth' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept anyway' }))
    await waitFor(() => expect(accept).toHaveBeenLastCalledWith(PENDING.id, expect.objectContaining({ overrideReason: 'Different date of birth' }), false))
    expect(await axeViolations()).toEqual([])
  })

  it('offers the shared mic on the reason when dictation is on (D126)', async () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true })
    Object.assign(window, { SpeechRecognition: class { start() {} stop() {} abort() {} } })
    const accept = vi.fn().mockResolvedValueOnce({ kind: 'duplicate' })
    render(<PreRegistrationsPanel handlers={handlers({ accept })} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Review Alex Testpatient' }))
    fireEvent.change(screen.getByLabelText(/Photo ID checked/), { target: { value: 'passport' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept and register' }))
    expect(await screen.findByRole('button', { name: "Dictate into Why it's a different patient" })).toBeTruthy()
  })

  it('says so when the role may not see pre-registrations (403)', async () => {
    render(<PreRegistrationsPanel handlers={handlers({ load: vi.fn().mockResolvedValue({ kind: 'denied' }) })} />)
    expect(await screen.findByText("Your role can't see pre-registrations.")).toBeTruthy()
  })

  it('says so when the role may not accept (403)', async () => {
    render(<PreRegistrationsPanel handlers={handlers({ accept: vi.fn().mockResolvedValue({ kind: 'denied' }) })} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Review Alex Testpatient' }))
    fireEvent.change(screen.getByLabelText(/Photo ID checked/), { target: { value: 'passport' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept and register' }))
    expect(await screen.findByText("Your role can't accept pre-registrations.")).toBeTruthy()
  })

  it('shows the empty state and the read error with Retry', async () => {
    const load = vi.fn().mockResolvedValueOnce({ kind: 'failed' }).mockResolvedValueOnce({ kind: 'ok', items: [] })
    render(<PreRegistrationsPanel handlers={handlers({ load })} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('No pre-registrations waiting')).toBeTruthy()
  })
})
