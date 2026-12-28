import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { VideoVisitPanel } from './VideoVisitPanel'

// The consent step (video test blocker, 24 Dec): a start refused for a missing telehealth consent
// offers "<Name> agrees: record and start", which records the verbal consent and starts again.
// Stand-ins for the data layer; IDs are made up.
const calls = { start: 0, consent: [] as string[] }
let consentOnFile = false
vi.mock('../../../shri-health/videoVisit', () => ({
  startAndJoin: () => {
    calls.start += 1
    return Promise.resolve(
      consentOnFile
        ? { ok: true, value: { started: { visit: { id: 'vv1' }, version: '"1"' }, join: {} } }
        : { ok: false, reason: 'consent-required', message: 'Record the patient’s telehealth consent before the video visit starts.' },
    )
  },
  recordTelehealthConsent: (id: string) => {
    calls.consent.push(id)
    consentOnFile = true
    return Promise.resolve({ ok: true, value: undefined })
  },
  joinVideo: vi.fn(),
  endVideo: vi.fn(),
  roomOf: () => ({ domain: 'video.example.test', room: 'r', jwt: 'not-a-real-token' }),
}))
vi.mock('./JitsiRoom', () => ({ JitsiRoom: () => <div>In the room</div> }))

beforeEach(() => {
  calls.start = 0
  calls.consent = []
  consentOnFile = false
})

describe('VideoVisitPanel consent step', () => {
  it('records the patient’s agreement, then starts the visit', async () => {
    render(<VideoVisitPanel appointmentId="a1" patientId="p1" patientFirstName="Alex" clinicianName="Dr Test" />)
    fireEvent.click(screen.getByRole('button', { name: /Start video visit/ }))
    expect(await screen.findByText(/Do you agree to receive care by video today/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Alex agrees: record and start' }))
    await waitFor(() => expect(screen.getByText('In the room')).toBeTruthy())
    expect(calls.consent).toEqual(['p1'])
    expect(calls.start).toBe(2)
  })

  it('without the patient, offers only Try again', async () => {
    render(<VideoVisitPanel appointmentId="a1" patientFirstName="Alex" clinicianName="Dr Test" />)
    fireEvent.click(screen.getByRole('button', { name: /Start video visit/ }))
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /agrees/ })).toBeNull()
  })
})
