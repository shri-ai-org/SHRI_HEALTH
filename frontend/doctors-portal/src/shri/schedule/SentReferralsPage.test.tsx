import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Referral } from '../../../../src/api/generated/model'
import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { nextStatuses, referralsApiOn } from '../../../shri-health/referrals'
import { SentReferralsPage } from './SentReferralsPage'

const api = vi.hoisted(() => ({ listReferrals: vi.fn(), updateReferralStatus: vi.fn(), getPatientSummaries: vi.fn() }))
vi.mock('../../../../src/api/generated/endpoints/orders/orders', () => ({ listReferrals: api.listReferrals, updateReferralStatus: api.updateReferralStatus }))
vi.mock('../../../../src/api/generated/endpoints/patients/patients', () => ({ getPatientSummaries: api.getPatientSummaries }))
vi.mock('../app/ScreenFrame', () => ({ ScreenFrame: ({ heading, sub, children }: { heading: string; sub: string; children: React.ReactNode }) => <main><h1>{heading}</h1><p>{sub}</p>{children}</main> }))
vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

const P1 = '11111111-1111-4111-8111-111111111111'
const referral = (id: string, status: Referral['status']): Referral => ({
  id,
  patientId: P1,
  specialty: { text: 'Cardiology' },
  reason: 'Palpitations on exertion',
  urgency: 'urgent',
  status,
  referredAt: '2026-12-20T17:30:00Z',
  referredBy: { id: 'u1', displayName: 'Dr. Test Clinician' },
  version: '"1"',
} as Referral)
const problem = (status: number) => new ApiError({ type: 'about:blank', title: 'x', status } as never)

describe('sent referrals rules (#606)', () => {
  it('is off unless the build turns it on', () => {
    expect(referralsApiOn({})).toBe(false)
    expect(referralsApiOn({ VITE_FEATURE_REFERRALS_API: 'on' })).toBe(true)
  })
  it('moves sent → scheduled → completed, and cancels from sent or scheduled', () => {
    expect(nextStatuses('sent')).toEqual(['scheduled', 'cancelled'])
    expect(nextStatuses('scheduled')).toEqual(['completed', 'cancelled'])
    expect(nextStatuses('completed')).toEqual([])
    expect(nextStatuses('cancelled')).toEqual([])
  })
})

describe('SentReferralsPage', () => {
  beforeEach(() => {
    api.listReferrals.mockReset().mockResolvedValue({ data: { items: [referral('r1', 'sent')] } })
    api.getPatientSummaries.mockReset().mockResolvedValue({ data: { items: [{ id: P1, name: { given: ['Ava'], family: 'Synthetic' }, mrn: 'SH-1' }] } })
    api.updateReferralStatus.mockReset()
  })
  afterEach(cleanup)
  const show = () => render(<MemoryRouter><SentReferralsPage /></MemoryRouter>)

  it('lists the referrals with names from ONE summaries call', async () => {
    show()
    const item = await screen.findByRole('listitem')
    expect(item.textContent).toContain('Ava Synthetic · Cardiology')
    expect(item.textContent).toContain('Urgent · Referred by Dr. Test Clinician')
    expect(api.getPatientSummaries).toHaveBeenCalledTimes(1)
    expect(api.getPatientSummaries).toHaveBeenCalledWith({ patientIds: [P1] })
  })

  it('filters by status', async () => {
    show()
    await screen.findByRole('listitem')
    fireEvent.change(screen.getByRole('combobox', { name: 'Status' }), { target: { value: 'scheduled' } })
    await waitFor(() => expect(api.listReferrals).toHaveBeenLastCalledWith({ limit: 50, status: 'scheduled' }))
  })

  it('marks a referral scheduled with If-Match', async () => {
    api.updateReferralStatus.mockResolvedValue({ data: { ...referral('r1', 'scheduled'), version: '"2"' } })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Mark scheduled' }))
    await waitFor(() => expect(api.updateReferralStatus).toHaveBeenCalledWith('r1', { status: 'scheduled' }, expect.objectContaining({ 'If-Match': '"1"' })))
    expect(await screen.findByRole('button', { name: 'Mark completed' })).toBeTruthy()
  })

  it('needs a note to cancel', async () => {
    api.updateReferralStatus.mockResolvedValue({ data: referral('r1', 'cancelled') })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel…' }))
    const cancel = screen.getByRole('button', { name: 'Cancel referral' }) as HTMLButtonElement
    expect(cancel.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(/Why is it cancelled/), { target: { value: 'Patient chose another clinic' } })
    fireEvent.click(cancel)
    await waitFor(() => expect(api.updateReferralStatus).toHaveBeenCalledWith('r1', { status: 'cancelled', note: 'Patient chose another clinic' }, expect.anything()))
  })

  it('says "Not available for your role" when the change is refused', async () => {
    api.updateReferralStatus.mockRejectedValue(problem(403))
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Mark scheduled' }))
    expect((await within(screen.getByRole('listitem')).findByRole('alert')).textContent).toBe('Not available for your role.')
  })

  it('shows the empty state', async () => {
    api.listReferrals.mockResolvedValue({ data: { items: [] } })
    show()
    expect((await screen.findByText('No referrals sent yet.')).textContent).toBeTruthy()
    expect(api.getPatientSummaries).not.toHaveBeenCalled()
  })

  it('offers Retry on a failed load, and no Retry without permission', async () => {
    api.listReferrals.mockRejectedValueOnce(problem(500))
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('listitem')).toBeTruthy()
    cleanup()
    api.listReferrals.mockRejectedValue(problem(403))
    show()
    expect((await screen.findByRole('alert')).textContent).toBe('Not available for your role.')
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
  })

  it('has no axe violations', async () => {
    show()
    await screen.findByRole('listitem')
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
