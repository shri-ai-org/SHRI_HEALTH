import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement, Fragment, Suspense } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'

import { ApiError } from '../../src/api/client'
import { axeViolations } from '../../src/test/axe'
import { VisitWorkspacePage } from '../src/shri/visit/VisitWorkspacePage'
import type { WorkspaceAccess } from './visitWorkspace'
import { useVisitWorkspace } from './visitWorkspaceData'

// W17 wiring, part A (#635): the visit page's state bar on the live endpoints (#651), with mocked
// endpoints; nothing is sent. Defaults from #635 (7729050206). Synthetic data only (D12).
const MD: WorkspaceAccess = { chart: true, chartReadOnly: false, visit: true, assist: true, start: true, finish: true }
const access = vi.hoisted(() => ({ value: null as WorkspaceAccess | null }))
// B2a: the chart's results and the Assist column's flowsheet, without the network (their own tests cover them).
// B2b: the Note tab's editor has its own tests (visitWorkspaceB2b.test.ts).
vi.mock('../src/shri/visit/VisitNote', () => ({ VisitNote: () => null }))
// The visit page's scans (D132): none here; their own tests are in imagingStudies.test.ts.
vi.mock('./imagingStudies', async (actual) => ({ ...(await actual<object>()), usePatientImagingStudies: () => ({ items: [], denied: false }) }))
vi.mock('./results', async (actual) => ({ ...(await actual<object>()), usePatientLabResults: () => ({ items: [], denied: false }) }))
vi.mock('../src/shri/visit/StrokeFlowsheet', () => ({ StrokeFlowsheet: () => null }))
vi.mock('./visitWorkspace', async (actual) => ({ ...(await actual<object>()), currentWorkspaceAccess: () => access.value }))
vi.mock('./encounter', () => ({ maybeEncounter: (id: string) => (id ? { id, patientId: 'sample' } : undefined) }))
vi.mock('./kit', async (actual) => ({ ...(await actual<object>()), patientByAnyId: () => PATIENTS[0] }))

const api = vi.hoisted(() => ({
  workspaces: new Map<string, Record<string, unknown>>(),
  getVisitWorkspace: vi.fn(),
  startConsultation: vi.fn(),
  wrapUpEncounter: vi.fn(),
  signAndFinishEncounter: vi.fn(),
  getNote: vi.fn(),
}))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  getVisitWorkspace: api.getVisitWorkspace,
  startConsultation: api.startConsultation,
  wrapUpEncounter: api.wrapUpEncounter,
  signAndFinishEncounter: api.signAndFinishEncounter,
  getNote: api.getNote,
}))

const denied = (status: number, code: string) => new ApiError({ type: 'about:blank', title: 'x', status, code } as never, new Headers())
let seq = 0
/** A fresh encounter ID per test, so the read cache never carries one test's visit into the next. */
function visit(fields: Record<string, unknown> = {}): string {
  const id = `0e000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`
  api.workspaces.set(id, { encounter: { id }, patient: {}, visitState: 'waiting', telehealth: false, appointment: { id: 'a1' }, draftNote: { id: 'note-1' }, counts: {}, unavailable: [], ...fields })
  return id
}

beforeEach(() => {
  access.value = MD
  api.getVisitWorkspace.mockImplementation(async (id: string) => ({ status: 200, data: api.workspaces.get(id) }))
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

/** A link to another visit, as "Next patient" or the queue would open it. */
function GoTo({ id }: { id: string }) {
  const navigate = useNavigate()
  return createElement('button', { type: 'button', onClick: () => navigate(`/encounter/${id}/workspace`) }, 'Open the other visit')
}

async function show(id: string, other?: string) {
  await act(async () => {
    render(
      createElement(
        MemoryRouter,
        { initialEntries: [`/encounter/${id}/workspace`] },
        createElement(
          Suspense,
          { fallback: null },
          createElement(
            Routes,
            null,
            createElement(Route, { path: '/encounter/:id/workspace', element: createElement(Fragment, null, createElement(VisitWorkspacePage), other ? createElement(GoTo, { id: other }) : null) }),
            createElement(Route, { path: '/', element: createElement('p', null, 'My Day') }),
          ),
        ),
      ),
    )
  })
  // Let the workspace read settle (Suspense).
  await act(async () => new Promise((r) => setTimeout(r, 0)))
}

const step = () => screen.getByRole('list', { name: 'Visit progress' }).querySelector('[aria-current="step"]')!.textContent
const press = async (name: string) => act(async () => fireEvent.click(screen.getByRole('button', { name })))

describe('the visit workspace on the live W17 endpoints', () => {
  it('starts in the server’s state and Start consultation calls startConsultation', async () => {
    api.startConsultation.mockResolvedValue({ status: 200, data: {} })
    await show(visit())
    expect(step()).toBe('Waiting')
    await press('Start consultation')
    expect(api.startConsultation).toHaveBeenCalledWith(expect.any(String), {}, { 'Idempotency-Key': expect.any(String) })
    expect(step()).toBe('In consultation')
    expect(await axeViolations()).toEqual([])
  })

  it('Wrap up lists the checklist’s blocking items and keeps Sign & finish disabled', async () => {
    api.wrapUpEncounter.mockResolvedValue({
      status: 200,
      data: { visitState: 'wrapping-up', canSignAndFinish: false, items: [{ kind: 'other-draft-open', blocking: true, message: 'Another clinician has an unsigned draft on this visit.' }, { kind: 'x', blocking: false, message: 'Not blocking' }] },
    })
    await show(visit({ visitState: 'in-consultation' }))
    await press('Wrap up')
    expect(screen.getByRole('list', { name: 'Before you can sign' }).textContent).toBe('Another clinician has an unsigned draft on this visit.')
    expect((screen.getByRole('button', { name: 'Sign and finish' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('Sign & finish signs the draft note with its own version as If-Match and sends no follow-up', async () => {
    api.getNote.mockResolvedValue({ status: 200, data: { id: 'note-1' }, headers: new Headers({ ETag: 'W/"4"' }) })
    api.signAndFinishEncounter.mockResolvedValue({ status: 200, data: { encounter: {}, note: {} } })
    const id = visit({ visitState: 'wrapping-up' })
    await show(id)
    await press('Sign and finish')
    expect(api.getNote).toHaveBeenCalledWith('note-1')
    expect(api.signAndFinishEncounter).toHaveBeenCalledWith(id, { noteId: 'note-1' }, { 'If-Match': 'W/"4"', 'Idempotency-Key': expect.any(String) })
    expect(step()).toBe('Done')
  })

  it('says plainly when the role may not act (403) or the visit moved on (409), and keeps the state', async () => {
    api.startConsultation.mockRejectedValueOnce(denied(403, 'permission-denied')).mockRejectedValueOnce(denied(409, 'invalid-state-transition'))
    await show(visit())
    await press('Start consultation')
    expect(screen.getByText('Your role can’t do this for this visit.')).toBeTruthy()
    expect(step()).toBe('Waiting')
    await press('Start consultation')
    expect(screen.getByText(/changed on another screen/)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Start consultation' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('a telehealth visit that isn’t checked in shows Start consultation as unavailable (until #644)', async () => {
    await show(visit({ telehealth: true, appointment: undefined }))
    expect(screen.queryByRole('button', { name: 'Start consultation' })).toBeNull()
    expect(screen.getByText(/can’t be started here yet/)).toBeTruthy()
  })

  it('RN and MA see where the visit is, with no action', async () => {
    access.value = { chart: true, chartReadOnly: true, visit: false, assist: false, start: false, finish: false }
    await show(visit())
    expect(step()).toBe('Waiting')
    expect(screen.queryByRole('button', { name: 'Start consultation' })).toBeNull()
  })

  // Vimal's rule for the visit page (#635, 7738707728), for the part this PR mounts: nothing of
  // one visit stays on screen in the next. Fails without the encounter's ID as the key.
  it('resets for each visit: visit A’s blockers are gone in visit B', async () => {
    api.wrapUpEncounter.mockResolvedValue({ status: 200, data: { visitState: 'wrapping-up', canSignAndFinish: false, items: [{ kind: 'other-draft-open', blocking: true, message: 'Visit A draft is open.' }] } })
    // Visit B is also wrapping up, where A's blockers would still show if nothing reset.
    const b = visit({ visitState: 'wrapping-up' })
    // Visit B is already read, so moving to it doesn't suspend the page: only the key resets it.
    await act(async () => {
      try {
        useVisitWorkspace(b)
      } catch (pending) {
        await pending
      }
    })
    await show(visit({ visitState: 'in-consultation', draftNote: undefined }), b)
    await press('Wrap up')
    expect(screen.getByText('Visit A draft is open.')).toBeTruthy()
    await press('Open the other visit')
    await act(async () => new Promise((r) => setTimeout(r, 0)))
    expect(step()).toBe('Wrap up')
    expect(screen.queryByText('Visit A draft is open.')).toBeNull()
    expect(screen.queryByRole('list', { name: 'Before you can sign' })).toBeNull()
    expect((screen.getByRole('button', { name: 'Sign and finish' }) as HTMLButtonElement).disabled).toBe(false)
  })
})
