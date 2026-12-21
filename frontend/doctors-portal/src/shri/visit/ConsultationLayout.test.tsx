import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { forgetAll, read } from '../../../shri-health/resource'
import { ConsultationLayout } from './ConsultationLayout'

vi.mock('../telehealth/VideoVisitPanel', () => ({ VideoVisitPanel: ({ appointmentId }: { appointmentId: string }) => <section aria-label="Video visit">{appointmentId}</section> }))

const E = 'e1', P = 'p1'
const ws = (telehealth: boolean) => ({
  encounter: { id: E }, patient: { id: P, name: { given: ['Jordan'], family: 'Rivera' }, mrn: 'SH-1', restricted: false, active: true },
  appointment: { id: 'ap1', provider: { id: 'pr1', displayName: 'Dr. Avery Chen' } }, allergies: [], problems: [],
  visitState: 'in-consultation', consultationStartedAt: new Date().toISOString(), telehealth, counts: {}, unavailable: [],
})
const overview = { denied: false, overview: { patientId: P, generatedAt: 't', trends: [], unavailable: [], insurance: { status: 'active' } } }

async function prime(key: string, value: unknown) {
  try { read(key, () => Promise.resolve(value)) } catch (p) { await p }
}
async function show(telehealth: boolean) {
  await prime(`visit-workspace:${E}`, ws(telehealth))
  await prime(`overview:${P}`, overview)
  render(<MemoryRouter><ConsultationLayout encounterId={E} access={{ start: true, visit: true, finish: true } as never} visit={<p>Note editor</p>} /></MemoryRouter>)
}

afterEach(() => {
  cleanup()
  forgetAll()
})

describe('ConsultationLayout (#635 Stage 2)', () => {
  it('shows the bar, the overview and the visit, and the video panel for a telehealth visit', async () => {
    await show(true)
    expect(screen.getByRole('banner', { name: 'Patient' })).toBeTruthy()
    expect(await screen.findByText('Insurance active')).toBeTruthy()
    expect(screen.getByLabelText('Patient overview')).toBeTruthy()
    expect(screen.getByText('Note editor')).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Video visit' }).textContent).toBe('ap1')
    expect(await axeViolations()).toEqual([])
  })

  it('has no video panel for an in-person visit', async () => {
    await show(false)
    expect(screen.queryByRole('region', { name: 'Video visit' })).toBeNull()
  })
})
