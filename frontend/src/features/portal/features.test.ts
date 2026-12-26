import { afterEach, describe, expect, it, vi } from 'vitest'

import { CUT_PATHS, pathEnabled, SAMPLE_ONLY_PATHS } from './features'

// M4: with the real API, the screens still on sample data are hidden; with the contract mock they
// stay. The P1 switches (billing, video, immunizations) are off either way.
describe('pathEnabled', () => {
  it('hides every sample-only screen and its sub-pages with the real API', () => {
    for (const p of SAMPLE_ONLY_PATHS) {
      expect(pathEnabled(p, true)).toBe(false)
      expect(pathEnabled(`${p}/abc`, true)).toBe(false)
      expect(pathEnabled(p, false)).toBe(true)
    }
    expect(pathEnabled('/messages/inbox', true)).toBe(false)
  })

  it('keeps the real-API screens and the education links', () => {
    for (const p of ['/', '/appointments', '/appointments/schedule', '/health-issues', '/health-trends', '/allergies', '/patient-education', '/visit-summaries/x']) {
      expect(pathEnabled(p, true)).toBe(true)
    }
  })

  it('keeps P1 features off whatever the API', () => {
    for (const p of ['/billing', '/video-consult', '/video-visit/00000000-0000-4000-8000-0000000000a1', '/immunizations']) {
      expect(pathEnabled(p, true)).toBe(false)
      expect(pathEnabled(p, false)).toBe(false)
    }
  })

  it('does not hide a path that only starts with the same letters', () => {
    expect(pathEnabled('/reports-of-something', true)).toBe(true)
  })
})

describe('Stage 5 cut (VITE_FEATURE_PORTAL_THEME)', () => {
  it('keeps Home, Appointments, visit summaries and Test Results, and hides every other area', () => {
    for (const p of ['/', '/appointments', '/appointments/schedule', '/visit-summaries/abc', '/test-results']) expect(pathEnabled(p, true, true)).toBe(true)
    for (const p of ['/health-issues', '/allergies', '/prescriptions', '/billing', '/patient-education', '/demographics', '/immunizations', '/reports']) expect(pathEnabled(p, true, true)).toBe(false)
  })

  it('still hides sample-only screens inside the cut until they read the API; Messages read it', () => {
    expect(CUT_PATHS).toContain('/messages')
    expect(pathEnabled('/messages', true, true)).toBe(true)
    expect(pathEnabled('/test-results/:resultId', true, true)).toBe(false)
  })

  it('changes nothing with the flag off', () => {
    expect(pathEnabled('/prescriptions', true, false)).toBe(true)
    expect(pathEnabled('/health-issues', false, false)).toBe(true)
  })
})

// Video test blocker (24 Dec): with the theme on, the cut hid the video visit, so Join vanished and
// /video-visit/<id> said "Page not found". The video page follows only its own switch, in both theme states.
describe('video visit with the Stage 5 cut', () => {
  const visit = '/video-visit/00000000-0000-4000-8000-0000000000a1'
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  it('shows the video visit in both theme states when video is on', async () => {
    vi.stubEnv('VITE_FEATURE_PATIENT_VIDEO', 'on')
    vi.resetModules()
    const { pathEnabled: enabled } = await import('./features')
    for (const cut of [true, false]) {
      expect(enabled('/video-visit', true, cut)).toBe(true)
      expect(enabled(visit, true, cut)).toBe(true)
    }
    // The old sample Video Consult page stays outside the cut.
    expect(enabled('/video-consult', true, true)).toBe(false)
  })

  it('keeps it hidden in both theme states when video is off', () => {
    for (const cut of [true, false]) expect(pathEnabled(visit, true, cut)).toBe(false)
  })
})
