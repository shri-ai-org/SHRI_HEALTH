import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'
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
const wrapUpVisit = vi.fn((_encounterId: string): Promise<{ ok: true; value: unknown }> => Promise.resolve({ ok: true, value: undefined }))
vi.mock('../../../shri-health/visitWorkspaceData', async (original) => ({
  ...(await original<typeof import('../../../shri-health/visitWorkspaceData')>()),
  wrapUpVisit: (id: string) => wrapUpVisit(id),
  signAndFinishVisit: (...a: unknown[]) => signAndFinishVisit(...a),
  makeAfterVisitSummary: (id: string) => makeAfterVisitSummary(id),
  afterVisitSummaryLink: (id: string) => afterVisitSummaryLink(id),
}))
const signAndFinishVisit = vi.fn((..._a: unknown[]) => Promise.resolve({ ok: true, value: undefined }))
const makeAfterVisitSummary = vi.fn((_id: string) => Promise.resolve({ ok: true, value: undefined }))
const afterVisitSummaryLink = vi.fn((_id: string) => Promise.resolve({ ok: true, value: 'https://test.invalid/summary' }))
vi.mock('./VisitSummary', () => ({ VisitSummary: () => <section aria-label="Patient overview" /> }))
vi.mock('../imaging/ImagingPanel', () => ({ ImagingPanel: () => <section aria-label="Imaging viewer" /> }))
vi.mock('./DraftCards', () => ({ PrescriptionsCard: () => <section aria-label="Prescriptions card" />, OrdersCard: () => <section aria-label="Orders card" /> }))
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
  render(<MemoryRouter><ConsultationLayout encounterId={E} patient={PATIENTS[0]!} access={{ start: true, visit: true, finish: true } as never} visit={<p>Note editor</p>} /></MemoryRouter>)
}

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
  forgetAll()
})

const signButtons = () => screen.getAllByRole('button', { name: 'Sign and finish' })
const missing = { visitState: 'wrapping-up', canSignAndFinish: false, items: [{ kind: 'no-diagnosis', blocking: true, message: 'Add a diagnosis before signing.' }] }
const clear = { visitState: 'wrapping-up', canSignAndFinish: true, items: [] }

describe('ConsultationLayout (#635 Stage 2)', () => {
  it('Sign and finish is one press: what blocks is shown in Before signing, which takes the focus, and nothing is signed', async () => {
    signAndFinishVisit.mockClear()
    wrapUpVisit.mockResolvedValueOnce({ ok: true, value: { checklist: missing } })
    await show(false)
    fireEvent.click(signButtons()[0]!)
    const before = await screen.findByRole('region', { name: 'Before signing' })
    await waitFor(() => expect(document.activeElement).toBe(before))
    expect(within(before).getByRole('button', { name: 'Add a diagnosis' })).toBeTruthy()
    expect((within(before).getByRole('button', { name: 'Sign and finish' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(signAndFinishVisit).not.toHaveBeenCalled()
    // Fixed since: Check again reads the list anew, and signing is open.
    wrapUpVisit.mockResolvedValueOnce({ ok: true, value: { checklist: clear } })
    fireEvent.click(within(before).getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect((within(before).getByRole('button', { name: 'Sign and finish' }) as HTMLButtonElement).disabled).toBe(false))
    expect(await axeViolations()).toEqual([])
  })

  it('Ctrl+Enter signs and finishes the same way, and Alt+W only shows Before signing', async () => {
    wrapUpVisit.mockResolvedValue({ ok: true, value: { checklist: clear } })
    await show(false)
    fireEvent.keyDown(window, { key: 'w', code: 'KeyW', altKey: true })
    expect(await screen.findByRole('region', { name: 'Before signing' })).toBeTruthy()
    expect(screen.queryByRole('alertdialog')).toBeNull()
    // A shortcut does nothing while the last one is still being checked, as the button is disabled then.
    await waitFor(() => expect((signButtons()[0] as HTMLButtonElement).disabled).toBe(false))
    fireEvent.keyDown(window, { key: 'Enter', code: 'Enter', ctrlKey: true })
    expect(await screen.findByRole('alertdialog', { name: 'Sign and finish this visit?' })).toBeTruthy()
    wrapUpVisit.mockResolvedValue({ ok: true, value: undefined })
  })

  it('Alt+W pressed again never makes the visit read as signed', async () => {
    signAndFinishVisit.mockClear()
    wrapUpVisit.mockClear()
    wrapUpVisit.mockResolvedValue({ ok: true, value: { checklist: clear } })
    await show(false)
    for (const times of [1, 2, 3]) {
      await waitFor(() => expect((signButtons()[0] as HTMLButtonElement).disabled).toBe(false))
      fireEvent.keyDown(window, { key: 'w', code: 'KeyW', altKey: true })
      await waitFor(() => expect(wrapUpVisit).toHaveBeenCalledTimes(times))
      await screen.findByRole('region', { name: 'Before signing' })
    }
    await waitFor(() => expect((signButtons()[0] as HTMLButtonElement).disabled).toBe(false))
    expect(screen.queryByRole('region', { name: 'Visit finished' })).toBeNull()
    expect(signAndFinishVisit).not.toHaveBeenCalled()
    wrapUpVisit.mockResolvedValue({ ok: true, value: undefined })
  })

  it('a message pinned over the page can be closed', async () => {
    wrapUpVisit.mockResolvedValueOnce({ ok: false, message: 'The server could not be reached.' } as never)
    await show(false)
    fireEvent.click(signButtons()[0]!)
    expect(await screen.findByText('The server could not be reached.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Close message' }))
    expect(screen.queryByText('The server could not be reached.')).toBeNull()
  })

  it('shows the bar, the overview and the visit, and the video panel for a telehealth visit', async () => {
    await show(true)
    expect(screen.getByRole('banner', { name: 'Patient' })).toBeTruthy()
    expect(await screen.findByText('Insurance active')).toBeTruthy()
    expect(screen.getByLabelText('Patient overview')).toBeTruthy()
    expect(screen.getByText('Note editor')).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Video visit' }).textContent).toBe('ap1')
    expect(await axeViolations()).toEqual([])
  })

  it('is one page, top to bottom, that scrolls as a whole: no fixed height and no scroll box of its own', async () => {
    await show(true)
    const page = screen.getByRole('region', { name: 'Visit' })
    const order = ['Video visit', 'Patient overview', 'Imaging viewer', 'Diagnoses card', 'Prescriptions card', 'Orders card'].map((name) => screen.getByRole('region', { name }))
    for (const [i, el] of order.entries()) if (i) expect(order[i - 1]!.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(page.querySelector('[class*="overflow-y"], [class*="100dvh"], [class*="max-h-"]')).toBeNull()
  })

  it('jumps to a part of the visit from the bar', async () => {
    await show(false)
    const card = document.getElementById('visit-card-imaging')!
    card.scrollIntoView = vi.fn()
    fireEvent.click(screen.getByRole('button', { name: 'Imaging' }))
    expect(card.scrollIntoView).toHaveBeenCalled()
    expect(document.activeElement).toBe(card)
  })

  it('asks before Sign and finish, and Cancel signs nothing', async () => {
    wrapUpVisit.mockResolvedValueOnce({ ok: true, value: { checklist: { visitState: 'wrapping-up', canSignAndFinish: true, items: [] } } })
    await show(false)
    fireEvent.click(signButtons()[0]!)
    const ask = await screen.findByRole('alertdialog', { name: 'Sign and finish this visit?' })
    expect(within(ask).getByText(/signed and locked/)).toBeTruthy()
    fireEvent.click(within(ask).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog', { name: 'Sign and finish this visit?' })).toBeNull())
    expect(signAndFinishVisit).not.toHaveBeenCalled()
  })

  it('stays here after Sign and finish, with the after-visit summary and the next patient at the foot', async () => {
    wrapUpVisit.mockResolvedValueOnce({ ok: true, value: { checklist: { visitState: 'wrapping-up', canSignAndFinish: true, items: [] } } })
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    await show(false)
    // Beside Draft with AI, and again at the end of the page.
    expect(signButtons()).toHaveLength(2)
    fireEvent.click(signButtons()[1]!)
    // It asks first (live test 28 Dec); nothing is signed until the doctor confirms.
    const ask = await screen.findByRole('alertdialog', { name: 'Sign and finish this visit?' })
    expect(signAndFinishVisit).not.toHaveBeenCalled()
    fireEvent.click(within(ask).getByRole('button', { name: 'Sign and finish' }))
    const foot = await screen.findByRole('region', { name: 'Visit finished' })
    expect(signAndFinishVisit).toHaveBeenCalledTimes(1)
    expect(makeAfterVisitSummary).toHaveBeenCalledWith(E)
    expect(within(foot).getByRole('button', { name: 'Next patient' })).toBeTruthy()
    fireEvent.click(within(foot).getByRole('button', { name: 'After-visit summary' }))
    await waitFor(() => expect(open).toHaveBeenCalledWith('https://test.invalid/summary', '_blank', 'noopener'))
    expect(screen.getByRole('region', { name: 'Patient overview' })).toBeTruthy()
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

  it('turns the microphone off at Sign and finish, and keeps the visit open until what was heard is drafted', async () => {
    vi.stubEnv('VITE_FEATURE_AMBIENT_DRAFT', 'on')
    draftWithAi.mockResolvedValue([])
    wrapUpVisit.mockClear()
    await show(false, { recordingConsent: { id: 'c0', encounterId: E, patientId: P, agreedAt: '2026-12-21T22:00:00Z', recordedBy: { id: 'u1' } } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByText('Recording')).toBeTruthy()
    listen.stop.mockClear()
    fireEvent.click(signButtons()[0]!)
    expect(await screen.findByText(/The microphone is off\. Press Stop to draft the note/)).toBeTruthy()
    expect(listen.stop).toHaveBeenCalled()
    expect(screen.queryByText('Recording')).toBeNull()
    expect(wrapUpVisit).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(await screen.findByText('The AI draft is in the note. Review and edit it before you sign.')).toBeTruthy()
    wrapUpVisit.mockResolvedValueOnce({ ok: true, value: { checklist: clear } })
    fireEvent.click(signButtons()[0]!)
    await waitFor(() => expect(wrapUpVisit).toHaveBeenCalledWith(E))
    expect(await screen.findByRole('alertdialog', { name: 'Sign and finish this visit?' })).toBeTruthy()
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
    render(<MemoryRouter><ConsultationLayout encounterId={E} patient={PATIENTS[0]!} access={{ start: true, visit: true, finish: true } as never} visit={(signed) => <p>{signed ? 'Note signed' : 'Note draft'}</p>} /></MemoryRouter>)
    expect(screen.getByText('Note signed')).toBeTruthy()
    expect(screen.getByText(/This visit is signed\. Book another visit/)).toBeTruthy()
  })
})
