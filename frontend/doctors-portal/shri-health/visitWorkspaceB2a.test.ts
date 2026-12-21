import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement, Fragment, Suspense } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'

import { axeViolations } from '../../src/test/axe'
import { VisitWorkspacePage } from '../src/shri/visit/VisitWorkspacePage'
import type { WorkspaceAccess } from './visitWorkspace'

// W17 wiring, part B2a (#635): the visit tabs mounted, chart results opening in the side panel, and
// the stroke flowsheet in the Assist column, with mocked endpoints; nothing is sent. Synthetic data
// only (D12).
const MD: WorkspaceAccess = { chart: true, chartReadOnly: false, visit: true, assist: true, start: true, finish: true }
const access = vi.hoisted(() => ({ value: null as WorkspaceAccess | null }))
// B2b: the Note tab's editor has its own tests (visitWorkspaceB2b.test.ts).
vi.mock('../src/shri/visit/VisitNote', () => ({ VisitNote: () => null }))
vi.mock('./visitWorkspace', async (actual) => ({ ...(await actual<object>()), currentWorkspaceAccess: () => access.value }))
vi.mock('./encounter', () => ({ maybeEncounter: (id: string) => (id ? { id, patientId: 'sample' } : undefined) }))
vi.mock('./kit', async (actual) => ({ ...(await actual<object>()), patientByAnyId: () => PATIENTS[0] }))
vi.mock('../src/shri/visit/StrokeFlowsheet', () => ({ StrokeFlowsheet: ({ encounterId }: { encounterId: string }) => createElement('p', null, `Stroke flowsheet for ${encounterId}`) }))

const analyte = (name: string, value: string) => ({ id: name, name, value, unit: 'mmol/L', range: '3.5–5.1', outside: false })
// The visit page's scans (D132): one CT study on the chart (opaque IDs, synthetic).
vi.mock('./imagingStudies', async (actual) => ({
  ...(await actual<object>()),
  usePatientImagingStudies: () => ({
    denied: false,
    items: [{ id: 'study-1', patientId: 'sample', status: 'available', modalities: ['CT', 'SEG'], description: 'CT head without contrast', startedAt: '2026-12-16T08:00:00Z', seriesCount: 2, instanceCount: 167 }],
  }),
}))
vi.mock('./results', async (actual) => ({
  ...(await actual<object>()),
  usePatientLabResults: () => ({
    denied: false,
    items: [
      { id: 'r1', name: 'Basic metabolic panel', status: 'final', collectedAt: '2026-12-16T09:00:00Z', analytes: [analyte('Potassium', '4.2'), analyte('Sodium', '139')] },
      { id: 'r2', name: 'Complete blood count', status: 'final', collectedAt: '2026-12-15T09:00:00Z', analytes: [analyte('Hemoglobin', '13.1')] },
    ],
  }),
}))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  getVisitWorkspace: async (id: string) => ({ status: 200, data: { encounter: { id }, patient: {}, visitState: 'in-consultation', telehealth: false, appointment: { id: 'a1' }, counts: {}, unavailable: [] } }),
}))

let seq = 0
const visitId = () => `0e000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`

beforeEach(() => {
  access.value = MD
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
})

/** Links to two visits, as "Next patient" or the queue would open them. */
function GoTo({ a, b }: { a: string; b: string }) {
  const navigate = useNavigate()
  return createElement(
    Fragment,
    null,
    createElement('button', { type: 'button', onClick: () => navigate(`/encounter/${a}/workspace`) }, 'Open visit A'),
    createElement('button', { type: 'button', onClick: () => navigate(`/encounter/${b}/workspace`) }, 'Open visit B'),
  )
}

const settle = () => act(async () => new Promise((r) => setTimeout(r, 0)))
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
  await settle()
}
/** The side panel, if open: its title, or null. */
const sidePanel = () => document.querySelector('[data-side-panel]')?.getAttribute('aria-label') ?? null
const press = async (name: string | RegExp) => act(async () => fireEvent.click(screen.getAllByRole('button', { name })[0]!))

describe('the visit page with its tabs, side panel and Assist column (B2a)', () => {
  it('mounts the four visit tabs, the chart’s results, and the stroke flowsheet in the Assist column', async () => {
    const id = visitId()
    await show(id)
    expect(screen.getByRole('tablist', { name: 'Visit' }).querySelectorAll('[role=tab]')).toHaveLength(4)
    expect(screen.getAllByRole('region', { name: 'Test results' })[0]!.textContent).toContain('Basic metabolic panel')
    expect(screen.getAllByText(`Stroke flowsheet for ${id}`).length).toBeGreaterThan(0)
    expect(await axeViolations()).toEqual([])
  })

  it('a result opens in the side panel beside the visit, and Escape closes it', async () => {
    await show(visitId())
    await press(/Basic metabolic panel/)
    expect(sidePanel()).toBe('Basic metabolic panel')
    expect(document.querySelector('[data-side-panel]')!.textContent).toContain('Potassium')
    await act(async () => fireEvent.keyDown(document.querySelector('[data-side-panel]')!, { key: 'Escape' }))
    expect(sidePanel()).toBeNull()
  })

  it('a scan opens in the side panel with Open in viewer, which opens the study page in a new tab', async () => {
    await show(visitId())
    expect(screen.getAllByRole('region', { name: 'Scans' })[0]!.textContent).toContain('CT head without contrast')
    await press(/CT head without contrast/)
    expect(sidePanel()).toBe('CT head without contrast')
    const link = document.querySelector('[data-side-panel] a')!
    expect(link.textContent).toContain('Open in viewer')
    expect(link.getAttribute('href')).toMatch(/radiology\/study\/study-1\/view\?patient=[^&]+&dicom=1$/)
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(document.querySelector('[data-side-panel]')!.textContent).toContain('2 series, 167 images')
    expect(await axeViolations()).toEqual([])
  })

  // Vimal's rule for the visit page (#635, 7738707728), for the parts this PR mounts: a result open
  // in the side panel for visit A is gone in visit B, and still closed on return to A. Fails without
  // the encounter's ID as the key. (The Note tab's typed text joins this test in part B2b.)
  it('resets for each visit: visit A’s open result is gone in visit B, and closed again on return to A', async () => {
    const a = visitId()
    const b = visitId()
    await show(a, b)
    await press(/Complete blood count/)
    expect(sidePanel()).toBe('Complete blood count')
    await press('Open visit B')
    await settle()
    expect(sidePanel()).toBeNull()
    await press('Open visit A')
    await settle()
    expect(sidePanel()).toBeNull()
  })
})
