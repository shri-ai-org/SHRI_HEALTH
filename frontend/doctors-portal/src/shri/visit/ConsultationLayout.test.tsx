import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { forgetAll, read } from '../../../shri-health/resource'
import { ConsultationLayout } from './ConsultationLayout'

const createRecordingConsent = vi.fn()
const listen = { start: vi.fn(), stop: vi.fn() }
// A stand-in for the voice engine: start() records, stop() ends; what it "heard" is synthetic. With
// `engine.real` the page runs on the real engine, over a stand-in for Chrome's recogniser.
const engine = { real: false }
vi.mock('../logic/voiceEngine', async (original) => {
  const { useState } = await import('react')
  const actual = await original<typeof import('../logic/voiceEngine')>()
  return {
    useVoiceEngine: (o: { arbiterId: string }) => (engine.real ? actual.useVoiceEngine(o) : useFakeEngine()),
  }
  function useFakeEngine() {
      const [phase, setPhase] = useState('idle')
      return {
        phase, settled: 'Synthetic visit conversation.', interim: '', notice: null, supportNotice: null,
        start: () => { listen.start(); setPhase('recording') },
        stop: () => { listen.stop(); setPhase('idle') },
      }
  }
})
const draftWithAi = vi.fn()
const saveDraft = vi.fn()
const store = { notes: {} as Record<string, unknown>, server: {} as Record<string, unknown> }
vi.mock('../../../shri-health/clinical', () => ({ useClinical: { getState: () => ({ draftWithAi, saveDraft, ...store }) } }))
vi.mock('../../../../src/api/generated/endpoints/ai/ai', () => ({ createRecordingConsent: (...a: unknown[]) => createRecordingConsent(...a) }))
const wrapUpVisit = vi.fn((_encounterId: string) => Promise.resolve({ ok: true, value: undefined }))
vi.mock('../../../shri-health/visitWorkspaceData', async (original) => ({
  ...(await original<typeof import('../../../shri-health/visitWorkspaceData')>()),
  wrapUpVisit: (id: string) => wrapUpVisit(id),
}))
vi.mock('./DraftCards', () => ({ PrescriptionsCard: () => null, OrdersCard: () => null }))
vi.mock('./DiagnosesCard', () => ({ DiagnosesCard: () => <section aria-label="Diagnoses card" /> }))
vi.mock('../telehealth/VideoVisitPanel', () => ({ VideoVisitPanel: ({ appointmentId }: { appointmentId: string }) => <section aria-label="Video visit">{appointmentId}</section> }))

// jsdom has no ResizeObserver or matchMedia, which the dialog reads (its size, reduced motion).
vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
vi.stubGlobal('matchMedia', (q: string) => ({ matches: false, media: q, onchange: null, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false }))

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
async function show(telehealth: boolean, extra: object = {}) {
  await prime(`visit-workspace:${E}`, { ...ws(telehealth), ...extra })
  await prime(`overview:${P}`, overview)
  render(<MemoryRouter><ConsultationLayout encounterId={E} access={{ start: true, visit: true, finish: true } as never} visit={<p>Note editor</p>} /></MemoryRouter>)
}

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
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

  it('keeps every visit card at full height so the column scrolls instead of cards overlapping', async () => {
    await show(false)
    expect(screen.getByLabelText('Visit').className).toContain('[&>*]:shrink-0')
  })

  it('has no video panel for an in-person visit', async () => {
    await show(false)
    expect(screen.queryByRole('region', { name: 'Video visit' })).toBeNull()
  })
  it('Draft with AI asks for the patient’s consent first and saves it, with no Recording chip until audio is captured', async () => {
    vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
    createRecordingConsent.mockResolvedValue({ status: 201, data: { id: 'c1', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:31:00Z', recordedBy: { id: 'u1' } } })
    await show(false)
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByRole('alertdialog', { name: 'Patient agreed to recording?' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Patient agreed to recording' }))
    expect(await screen.findByText(/Recording consent saved at/)).toBeTruthy()
    expect(createRecordingConsent).toHaveBeenCalledWith({ encounterId: E, patientAgreed: true }, expect.objectContaining({ 'Idempotency-Key': expect.any(String) }))
    expect(listen.start).toHaveBeenCalled()
  })

  it('skips the question when the visit already has the patient’s standing consent', async () => {
    vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
    createRecordingConsent.mockClear()
    listen.start.mockClear()
    await show(false, { recordingConsent: { id: 'c0', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:00:00Z', recordedBy: { id: 'u1' } } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(listen.start).toHaveBeenCalled()
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(createRecordingConsent).not.toHaveBeenCalled()
  })

  it('shows Recording only while the recogniser records, and Stop sends what was heard as an ambient draft', async () => {
    vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
    createRecordingConsent.mockResolvedValue({ status: 201, data: { id: 'c1', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:31:00Z', recordedBy: { id: 'u1' } } })
    draftWithAi.mockResolvedValue([])
    await show(false)
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Patient agreed to recording' }))
    expect(await screen.findByText('Recording')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    expect(screen.queryByText('Recording')).toBeNull()
    expect(screen.getByText('Paused')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    expect(await screen.findByText('Recording')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(await screen.findByText('The AI draft is in the note. Review and edit it before you sign.')).toBeTruthy()
    expect(draftWithAi).toHaveBeenCalledWith(E, 'Synthetic visit conversation.', { ambient: { recordingConsentId: 'c1' } })
    expect(screen.queryByText('Recording')).toBeNull()
  })

  it('turns the microphone off at Wrap up, and keeps the visit open until what was heard is drafted', async () => {
    vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
    draftWithAi.mockResolvedValue([])
    wrapUpVisit.mockClear()
    await show(false, { recordingConsent: { id: 'c0', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:00:00Z', recordedBy: { id: 'u1' } } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByText('Recording')).toBeTruthy()
    listen.stop.mockClear()
    fireEvent.click(screen.getByRole('button', { name: /^Wrap up/ }))
    expect(await screen.findByText(/The microphone is off\. Press Stop to draft the note/)).toBeTruthy()
    expect(listen.stop).toHaveBeenCalled()
    expect(screen.queryByText('Recording')).toBeNull()
    expect(wrapUpVisit).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(await screen.findByText('The AI draft is in the note. Review and edit it before you sign.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /^Wrap up/ }))
    await waitFor(() => expect(wrapUpVisit).toHaveBeenCalledWith(E))
  })

  describe('on a server with no speech service (dep, 28 Dec)', () => {
    const recognisers: { onresult: ((e: unknown) => void) | null; start: () => void }[] = []
    class FakeRecognition {
      onresult: ((e: unknown) => void) | null = null
      onerror = null
      onend = null
      start = vi.fn()
      constructor() { recognisers.push(this) }
      stop() {}
      abort() {}
    }
    const say = (transcript: string) =>
      act(() => recognisers.at(-1)!.onresult!({ resultIndex: 0, results: [Object.assign([{ transcript, confidence: 0.9 }], { isFinal: true })] }))
    const visibility = (state: string) => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: state })
      act(() => void document.dispatchEvent(new Event('visibilitychange')))
    }
    async function listening(telehealth: boolean) {
      engine.real = true
      recognisers.length = 0
      vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
      vi.stubEnv('VITE_ASR_URL', '')
      Object.assign(window, { SpeechRecognition: FakeRecognition, isSecureContext: true })
      Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } })
      await show(telehealth, { recordingConsent: { id: 'c0', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:00:00Z', recordedBy: { id: 'u1' } } })
      fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
      expect(await screen.findByText('Recording')).toBeTruthy()
    }
    afterEach(() => {
      engine.real = false
      visibility('visible')
      Reflect.deleteProperty(window, 'SpeechRecognition')
    })

    it('listens with the browser’s recogniser, and says it hears only the clinician on a video visit', async () => {
      await listening(true)
      expect(recognisers).toHaveLength(1)
      expect(screen.getByText(/hears only you.*doesn’t capture the patient’s side of the call/)).toBeTruthy()
      expect(screen.queryByText(/can’t turn speech into text/)).toBeNull()
    })

    it('keeps what it heard when the tab goes to the background: Paused, then Resume and Stop draft it all', async () => {
      draftWithAi.mockClear()
      draftWithAi.mockResolvedValue([])
      await listening(false)
      say('Headache for two days.')
      visibility('hidden')
      expect(await screen.findByText('Paused')).toBeTruthy()
      expect(screen.getByText(/press Resume to continue/)).toBeTruthy()
      visibility('visible')
      fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
      expect(await screen.findByText('Recording')).toBeTruthy()
      say('No fever.')
      fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
      expect(await screen.findByText('The AI draft is in the note. Review and edit it before you sign.')).toBeTruthy()
      expect(draftWithAi).toHaveBeenCalledWith(E, 'Headache for two days. No fever.', { ambient: { recordingConsentId: 'c0' } })
    })
  })

  it('has no Draft with AI while its flag is off', async () => {
    await show(false)
    expect(screen.queryByRole('button', { name: 'Draft with AI' })).toBeNull()
  })

  it('hands the note its signed state, and the follow-up card books nothing on a signed visit', async () => {
    await prime(`visit-workspace:${E}`, { ...ws(false), visitState: 'done' })
    await prime(`overview:${P}`, overview)
    render(<MemoryRouter><ConsultationLayout encounterId={E} access={{ start: true, visit: true, finish: true } as never} visit={(signed) => <p>{signed ? 'Note signed' : 'Note draft'}</p>} /></MemoryRouter>)
    expect(screen.getByText('Note signed')).toBeTruthy()
    expect(screen.getByText(/This visit is signed\. Book another visit/)).toBeTruthy()
  })
})
