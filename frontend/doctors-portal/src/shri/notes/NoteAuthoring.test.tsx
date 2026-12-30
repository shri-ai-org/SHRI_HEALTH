import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { Suspense } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ENCOUNTERS, noteSeedsFor } from '@/data/clinical'
import { patient } from '@/data/kit'

import { axeViolations } from '../../../../src/test/axe'
import { useClinical } from '../../../shri-health/clinical'
import { NoteAuthoring, NoteEditor } from './NoteAuthoring'

// Today's note screen (S-06-03), as it is before the note editor is shared with the visit page:
// sections, the Sign gate, autosave, signing and the locked view, and the rail. These tests pass
// unchanged before and after the extraction. Sample data only (D12).
// The note's endpoints, in memory: one draft note with the four SOAP sections; nothing is sent.
const api = vi.hoisted(() => {
  const codes = { subjective: '61150-9', objective: '61149-1', assessment: '51848-0', plan: '18776-5' }
  const state = { note: null as Record<string, unknown> | null, version: 1 }
  const reply = () => ({ status: 200, data: structuredClone(state.note), headers: new Headers({ ETag: `W/"${state.version}"` }) })
  return {
    fresh: () => {
      state.version = 1
      state.note = { id: 'note-1', status: 'preliminary', sections: Object.values(codes).map((code, i) => ({ id: `s${i}`, code, text: '' })), addenda: [], updatedAt: '2026-12-16T17:00:00Z' }
    },
    // A visit with no note yet: the note opens empty and is created from the SOAP template on the first save.
    listEncounterNotes: vi.fn(async () => ({ status: 200, data: { items: [] } })),
    listNoteTemplates: vi.fn(async () => ({ status: 200, data: { items: [{ id: 'tpl-1', code: 'SOAP' }] } })),
    createNote: vi.fn(async () => reply()),
    getNote: vi.fn(async () => reply()),
    updateNoteDraft: vi.fn(async (_id: string, body: { sections: { id: string; text: string }[] }) => {
      const n = state.note as { sections: { id: string; text: string }[] }
      for (const s of body.sections) n.sections.find((x) => x.id === s.id)!.text = s.text
      state.version++
      return reply()
    }),
    signNote: vi.fn(async () => {
      Object.assign(state.note!, { status: 'final', signedBy: { displayName: 'Dr. Test Clinician' }, signedAt: '2026-12-16T17:30:00Z' })
      state.version++
      return reply()
    }),
    getEncounter: vi.fn(async (id: string) => ({ status: 200, data: { id, diagnoses: [] } })),
    addEncounterDiagnosis: vi.fn(async () => ({ status: 201, data: { id: 'dx-1', code: { code: 'I10' }, verificationStatus: 'provisional' } })),
    createAfterVisitSummary: vi.fn(async () => ({ status: 202, data: {} })),
  }
})
vi.mock('../../../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  listEncounterNotes: api.listEncounterNotes,
  getNote: api.getNote,
  updateNoteDraft: api.updateNoteDraft,
  signNote: api.signNote,
  getEncounter: api.getEncounter,
  createNote: api.createNote,
  addEncounterDiagnosis: api.addEncounterDiagnosis,
  createAfterVisitSummary: api.createAfterVisitSummary,
}))
vi.mock('../../../../src/api/generated/endpoints/practice-setup/practice-setup', async (actual) => ({
  ...(await actual<object>()),
  listNoteTemplates: api.listNoteTemplates,
}))
// The patient's problem list (listProblems with the API): one synthetic leaf problem.
vi.mock('../logic/record', async (actual) => ({
  ...(await actual<object>()),
  useProblemsFor: () => [{ id: 'pr-1', label: 'Essential hypertension', icd10: 'I10', leaf: true, onset: '2024' }],
}))
vi.mock('@/store/session', async (actual) => ({
  ...(await actual<object>()),
  useCurrentStaff: () => ({ id: 'u1', name: 'Dr. Test Clinician', identifier: 'T-1', identifierKind: 'NPI', personaLabel: 'Physician' }),
}))

const enc = ENCOUNTERS.find((e) => e.type !== 'IP' && e.patientId !== 'SD-P-01' && e.patientId !== 'SD-P-03')!
const p = patient(enc.patientId)
let seq = 0
/** A fresh visit per test (synthetic ID), so no test's note carries into the next. */
const nextVisit = () => ({ ...enc, id: `0e000000-0000-4000-8000-${String(++seq).padStart(12, '0')}` })
const seeds = noteSeedsFor(p.id)

beforeEach(() => {
  api.fresh()
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

async function show(encounter = nextVisit()) {
  await act(async () => {
    render(
    <MemoryRouter>
      <Suspense fallback={null}>
      <NoteAuthoring
        screenId="S-06-03"
        encounter={encounter}
        patient={p}
        seeds={seeds}
        scribeModel="scribe test"
        rail={<p>Rail content</p>}
        railTitle="Suggestions"
        banner={<p>Banner content</p>}
        headerActions={<button type="button">Prescribe</button>}
        afterAssessment={<p>After the assessment</p>}
      />
      </Suspense>
    </MemoryRouter>,
    )
  })
  // Let the note and the visit's diagnoses settle (Suspense).
  await act(async () => new Promise((r) => setTimeout(r, 0)))
}

const signButton = () => screen.getAllByRole('button', { name: /^(Sign|Save for co-sign)$/ })[0]!
const write = (label: string, text: string) => {
  const field = screen.getByLabelText(new RegExp(`^${label}`))
  fireEvent.change(field, { target: { value: text } })
  fireEvent.blur(field)
}
const required = seeds.filter((s) => !s.optional)

describe('the note screen (NoteAuthoring)', () => {
  it('opens as a draft with every section, the code card, the banner and the rail', async () => {
    await show()
    expect(screen.getByText('Draft')).toBeTruthy()
    for (const s of seeds) expect(screen.getByLabelText(new RegExp(`^${s.label}`))).toBeTruthy()
    expect(screen.getByText('Diagnosis and ICD-10')).toBeTruthy()
    expect(screen.getByText('Banner content')).toBeTruthy()
    expect(screen.getByText('After the assessment')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Prescribe' })).toBeTruthy()
    // The rail (collapsed until opened) is the screen's own aside.
    expect(screen.getByRole('complementary', { name: 'Suggestions' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeTruthy()
    expect(screen.getByText('Autosave on')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('keeps Sign gated until every section is written and a code is chosen, and says why', async () => {
    await show()
    expect(screen.getByText(`0 of ${seeds.length} sections written`)).toBeTruthy()
    expect(signButton().getAttribute('aria-disabled')).toBe('true')
    fireEvent.click(signButton())
    expect(screen.getAllByText(/at least 10 characters/)).toHaveLength(required.length)
  })

  it('autosaves every 20 seconds and saves a draft by hand', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    await show()
    write(seeds[0]!.label, 'Headache for three days, worse in the morning.')
    await act(async () => vi.advanceTimersByTime(20_000))
    expect(api.createNote).toHaveBeenCalledTimes(1)
    expect(api.updateNoteDraft).toHaveBeenCalledTimes(1)
    expect(screen.getByText(/^Autosaved /)).toBeTruthy()
    write(seeds[1]!.label, 'Alert and oriented, no focal deficit found.')
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Save draft' })))
    expect(api.updateNoteDraft).toHaveBeenCalledTimes(2)
    expect(screen.getByText(/^Saved /)).toBeTruthy()
  })

  it('signs once every section has text and a code is chosen, then shows the locked note', async () => {
    await show()
    for (const s of required) write(s.label, `${s.label} written in full for the test.`)
    expect(screen.getByText('ICD-10 code needed')).toBeTruthy()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: /Essential hypertension · I10/ })))
    expect(screen.getAllByText(/Coded I10/).length).toBeGreaterThan(0)
    expect(signButton().getAttribute('aria-disabled')).toBe('false')
    fireEvent.click(signButton())
    await act(async () => fireEvent.click(screen.getAllByRole('button', { name: /^(Sign|Save for co-sign)$/ }).at(-1)!))
    expect(api.signNote).toHaveBeenCalledWith('note-1', { 'If-Match': expect.any(String) })
    expect(screen.getByText('Signed')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Print' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Addendum' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Save draft' })).toBeNull()
  })

  // W17: the visit page hosts the same editor in its Note tab, with no ScreenFrame of its own.
  it('the editor without a frame lays out its own parts and keeps the same Sign gate', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <Suspense fallback={null}>
            <NoteEditor
              encounter={nextVisit()}
              patient={p}
              seeds={seeds}
              scribeModel="scribe test"
              frame={({ chips, actionBar, body }) => (
                <section aria-label="Note tab">
                  {chips}
                  {body}
                  <div role="toolbar" aria-label="Note actions">{actionBar}</div>
                </section>
              )}
            />
          </Suspense>
        </MemoryRouter>,
      )
    })
    await act(async () => new Promise((r) => setTimeout(r, 0)))
    expect(screen.getByRole('region', { name: 'Note tab' })).toBeTruthy()
    expect(screen.getByText('Draft')).toBeTruthy()
    for (const s of seeds) expect(screen.getByLabelText(new RegExp(`^${s.label}`))).toBeTruthy()
    expect(screen.getByRole('toolbar', { name: 'Note actions' }).textContent).toContain(`0 of ${seeds.length} sections written`)
    expect(signButton().getAttribute('aria-disabled')).toBe('true')
    expect(await axeViolations()).toEqual([])
  })

  it('on a finished visit keeps saying Co-sign pending while the note waits for a co-signature, and stays locked', async () => {
    const enc = nextVisit()
    const note = useClinical.getState().note
    useClinical.setState({ note: (id: string) => ({ ...note(id), status: 'cosign-pending' as const }) })
    try {
      await act(async () => {
        render(
          <MemoryRouter>
            <Suspense fallback={null}>
              <NoteEditor encounter={enc} patient={p} seeds={seeds} scribeModel="scribe test" locked frame={({ chips, body }) => <section aria-label="Note tab">{chips}{body}</section>} />
            </Suspense>
          </MemoryRouter>,
        )
      })
      expect(screen.getByText('Co-sign pending')).toBeTruthy()
      expect(screen.queryByText('Signed')).toBeNull()
      expect(screen.queryByText('Draft')).toBeNull()
    } finally {
      useClinical.setState({ note })
    }
  })

  it('on a finished visit reads Signed when the note is a draft in the store', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <Suspense fallback={null}>
            <NoteEditor encounter={nextVisit()} patient={p} seeds={seeds} scribeModel="scribe test" locked frame={({ chips, body }) => <section aria-label="Note tab">{chips}{body}</section>} />
          </Suspense>
        </MemoryRouter>,
      )
    })
    expect(screen.getByText('Signed')).toBeTruthy()
  })
})
