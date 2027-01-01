import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { createElement, Fragment, Suspense } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { INSTRUCTIONS_SEED, noteSeedsFor } from '@/data/clinical'
import { PATIENTS } from '@/data/kit'

import { VisitWorkspacePage } from '../src/shri/visit/VisitWorkspacePage'
import type { WorkspaceAccess } from './visitWorkspace'

// W17 wiring, part B2b (#635): the note editor in the visit page's Note tab, the guard against
// losing typed text, and Vimal's full reset test (7738707728), with mocked endpoints; nothing is
// sent. Synthetic data only (D12).
const MD: WorkspaceAccess = { chart: true, chartReadOnly: false, visit: true, assist: true, start: true, finish: true }
const p = PATIENTS[0]!
vi.mock('./visitWorkspace', async (actual) => ({ ...(await actual<object>()), currentWorkspaceAccess: () => MD }))
vi.mock('./encounter', async () => {
  const { ENCOUNTERS: all } = await import('@/data/clinical')
  const e = all.find((x) => x.type !== 'IP')!
  return { maybeEncounter: (id: string) => (id ? { ...e, id } : undefined) }
})
vi.mock('./kit', async (actual) => ({ ...(await actual<object>()), patientByAnyId: () => p }))
vi.mock('../src/shri/visit/StrokeFlowsheet', () => ({ StrokeFlowsheet: () => null }))
vi.mock('@/store/session', async (actual) => ({
  ...(await actual<object>()),
  useCurrentStaff: () => ({ id: 'u1', name: 'Dr. Test Clinician', identifier: 'T-1', identifierKind: 'NPI', personaLabel: 'Physician' }),
}))
vi.mock('../src/shri/logic/record', async (actual) => ({ ...(await actual<object>()), useProblemsFor: () => [] }))
// The visit page's scans (D132): none here; their own tests are in imagingStudies.test.ts.
vi.mock('./imagingStudies', async (actual) => ({ ...(await actual<object>()), usePatientImagingStudies: () => ({ items: [], denied: false }) }))
vi.mock('./results', async (actual) => ({
  ...(await actual<object>()),
  usePatientLabResults: () => ({
    denied: false,
    items: [{ id: 'r1', name: 'Complete blood count', status: 'final', collectedAt: '2026-12-15T09:00:00Z', analytes: [{ id: 'h', name: 'Hemoglobin', value: '13.1', unit: 'g/dL', range: '12–16', outside: false }] }],
  }),
}))

// The note's endpoints, in memory per visit: each visit has no note until the first save.
const api = vi.hoisted(() => {
  const codes = ['61150-9', '61149-1', '51848-0', '18776-5', '69730-0']
  const notes = new Map<string, { id: string; sections: { id: string; code: string; text: string }[] }>()
  const reply = (n: unknown) => ({ status: 200, data: structuredClone(n), headers: new Headers({ ETag: 'W/"1"' }) })
  return {
    notes,
    listEncounterNotes: vi.fn(async () => ({ status: 200, data: { items: [] } })),
    listNoteTemplates: vi.fn(async () => ({ status: 200, data: { items: [{ id: 'tpl-1', code: 'SOAP' }] } })),
    createNote: vi.fn(async (encounterId: string) => {
      const n = { id: `note-${encounterId.slice(-4)}`, status: 'preliminary', sections: codes.map((code, i) => ({ id: `s${i}`, code, text: '' })), addenda: [], updatedAt: '2026-12-16T17:00:00Z' }
      notes.set(encounterId, n)
      return reply(n)
    }),
    updateNoteDraft: vi.fn(async (_noteId: string, body: { sections: { id: string; text: string }[] }) => reply({ id: _noteId, status: 'preliminary', sections: body.sections.map((s) => ({ ...s, code: '61150-9' })), addenda: [], updatedAt: '2026-12-16T17:01:00Z' })),
    getEncounter: vi.fn(async (id: string) => ({ status: 200, data: { id, diagnoses: [] } })),
  }
})
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  getVisitWorkspace: async (id: string) => ({ status: 200, data: { encounter: { id }, patient: {}, visitState: 'in-consultation', telehealth: false, appointment: { id: 'a1' }, counts: {}, unavailable: [] } }),
  listEncounterNotes: api.listEncounterNotes,
  createNote: api.createNote,
  updateNoteDraft: api.updateNoteDraft,
  getEncounter: api.getEncounter,
}))
vi.mock('../../src/api/generated/endpoints/practice-setup/practice-setup', async (actual) => ({ ...(await actual<object>()), listNoteTemplates: api.listNoteTemplates }))

let seq = 0
const visitId = () => `0e000000-0000-4000-8000-${String(++seq + 700).padStart(12, '0')}`
const seeds = [...noteSeedsFor(p.id), INSTRUCTIONS_SEED]

beforeEach(() => {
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
  vi.clearAllMocks()
})

function GoTo({ a, b }: { a: string; b: string }) {
  const navigate = useNavigate()
  return createElement(
    Fragment,
    null,
    createElement('button', { type: 'button', onClick: () => navigate(`/encounter/${a}/workspace`) }, 'Open visit A'),
    createElement('button', { type: 'button', onClick: () => navigate(`/encounter/${b}/workspace`) }, 'Open visit B'),
  )
}
const settle = async () => {
  for (let i = 0; i < 6; i++) await act(async () => new Promise((r) => setTimeout(r, 0)))
}
async function show(a: string, b = a) {
  await act(async () => {
    render(
      createElement(
        MemoryRouter,
        { initialEntries: [`/encounter/${a}/workspace`] },
        createElement(Suspense, { fallback: null }, createElement(Routes, null, createElement(Route, { path: '/encounter/:id/workspace', element: createElement(Fragment, null, createElement(VisitWorkspacePage), createElement(GoTo, { a, b })) }))),
      ),
    )
  })
  await settle()
}
const press = async (name: string | RegExp) => act(async () => fireEvent.click(screen.getAllByRole('button', { name })[0]!))
const sidePanel = () => document.querySelector('[data-side-panel]')?.getAttribute('aria-label') ?? null
const subjective = () => screen.getByLabelText(new RegExp(`^${seeds[0]!.label}`)) as HTMLTextAreaElement
const type = (text: string) => fireEvent.change(subjective(), { target: { value: text } })

describe('the note in the visit page’s Note tab (B2b)', () => {
  it('shows the consultation’s note editor in the Note tab, with its own action bar', async () => {
    await show(visitId())
    const note = screen.getByRole('region', { name: 'Visit note' })
    for (const s of seeds) expect(within(note).getByLabelText(new RegExp(`^${s.label}`))).toBeTruthy()
    expect(note.querySelector('[role=toolbar]')!.textContent).toContain('Save draft')
  })

  // Vimal's required check (#635, 7738707728): open a result in the side panel and type in the Note
  // tab for visit A; move to visit B: the panel is closed and nothing from A shows; return to A: the
  // panel is still closed. The typed text isn't lost: it is saved on the way out, and is A's again on
  // return. Fails without the encounter's ID as the key.
  it('resets for each visit: A’s side panel and typed note are gone in B, the panel is still closed back in A, and A’s text was saved', async () => {
    const a = visitId()
    const b = visitId()
    await show(a, b)
    await press(/Complete blood count/)
    expect(sidePanel()).toBe('Complete blood count')
    await act(async () => type('Visit A: headache for three days.'))

    await press('Open visit B')
    await settle()
    expect(sidePanel()).toBeNull()
    expect(subjective().value).toBe('')
    expect(screen.queryByDisplayValue('Visit A: headache for three days.')).toBeNull()
    // Leaving A saved what was typed there.
    expect(api.createNote).toHaveBeenCalledWith(a, expect.anything(), expect.anything())
    expect(api.updateNoteDraft).toHaveBeenCalled()

    await press('Open visit A')
    await settle()
    expect(sidePanel()).toBeNull()
    expect(subjective().value).toBe('Visit A: headache for three days.')
  })

  it('closing or reloading the page with unsaved text asks first; with nothing typed it doesn’t', async () => {
    await show(visitId())
    const quiet = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(quiet)
    expect(quiet.defaultPrevented).toBe(false)
    await act(async () => type('Typed, not yet saved.'))
    const ask = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(ask)
    expect(ask.defaultPrevented).toBe(true)
  })
})
