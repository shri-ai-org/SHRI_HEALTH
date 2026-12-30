import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement, Suspense } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'

import { axeViolations } from '../../src/test/axe'
import { VisitWorkspacePage } from '../src/shri/visit/VisitWorkspacePage'
import { visitWorkspaceOn, workspaceAccess, type WorkspaceAccess } from './visitWorkspace'

// W17 slice 1 (#635): the visit workspace shell, its columns and who sees them (Vimal's decisions,
// 7693863660). No network: the encounter and patient lookups are stand-ins. Synthetic data (D12).
const ENCOUNTER_ID = '0e000000-0000-4000-8000-000000000001'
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
// The page reads the visit (getVisitWorkspace, #651) for its state bar: a waiting visit.
vi.mock('../../src/api/generated/endpoints/encounters/encounters', async (actual) => ({
  ...(await actual<object>()),
  getVisitWorkspace: vi.fn(async (id: string) => ({ status: 200, data: { encounter: { id }, patient: {}, visitState: 'waiting', telehealth: false, appointment: { id: 'a1' }, counts: {}, unavailable: [] } })),
}))

const ALL = new Set(['encounters:read', 'notes:create', 'appointments:status', 'notes:sign', 'encounters:close'])
const has = (held: Set<string>) => (p: string) => held.has(p)

// jsdom has no ResizeObserver or matchMedia, which the drawer's frame and layer read.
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
  access.value = null
})

async function show(a: WorkspaceAccess | null) {
  access.value = a
  await act(async () => {
    render(
      createElement(
        MemoryRouter,
        { initialEntries: [`/encounter/${ENCOUNTER_ID}/workspace`] },
        createElement(Suspense, { fallback: null }, createElement(Routes, null, createElement(Route, { path: '/encounter/:id/workspace', element: createElement(VisitWorkspacePage) }))),
      ),
    )
  })
  // Let the visit's read settle (Suspense).
  await act(async () => new Promise((r) => setTimeout(r, 0)))
}

describe('who sees which part of the visit workspace', () => {
  it('MD and APP see the whole workspace and may start the consultation', () => {
    for (const role of ['MD', 'APP'])
      expect(workspaceAccess([role], has(ALL))).toEqual({ chart: true, chartReadOnly: false, visit: true, assist: true, start: true, finish: true })
  })
  it('RN and MA see only the chart, read-only, and may not start or finish (Vimal, 7693863660)', () => {
    for (const role of ['RN', 'MA'])
      expect(workspaceAccess([role], has(ALL))).toEqual({ chart: true, chartReadOnly: true, visit: false, assist: false, start: false, finish: false })
  })
  it('Sign & finish needs encounters:close as well as notes:sign (#639)', () => {
    expect(workspaceAccess(['MD'], has(new Set(['encounters:read', 'notes:create', 'notes:sign'])))?.finish).toBe(false)
  })
  it('other roles, or no encounters:read, get no workspace', () => {
    expect(workspaceAccess(['FD'], has(ALL))).toBeNull()
    expect(workspaceAccess(['BIL'], has(ALL))).toBeNull()
    expect(workspaceAccess(['MD'], has(new Set(['notes:create'])))).toBeNull()
  })
  it('is off unless VITE_FEATURE_VISIT_WORKSPACE=on', () => {
    expect(visitWorkspaceOn({})).toBe(false)
    expect(visitWorkspaceOn({ VITE_FEATURE_VISIT_WORKSPACE: 'on' })).toBe(true)
  })
})

describe('the visit workspace shell', () => {
  it('shows the banner and the three columns for a doctor: the chart and Assist still partly "Work in progress", the visit with its tabs', async () => {
    await show(workspaceAccess(['MD'], has(ALL)))
    for (const name of ['Chart', 'Visit', 'Assist']) expect(screen.getAllByRole('region', { name }).length).toBeGreaterThan(0)
    // B2b: the visit column shows its tabs, the Note tab first; the chart and Assist columns still say what's to come.
    expect(screen.getAllByRole('region', { name: 'Work in progress' })).toHaveLength(2)
    expect(screen.getByRole('tablist', { name: 'Visit' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Chart' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Assist' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('opens the assist drawer with the focus inside, keeps Tab inside, and closes with Escape', async () => {
    await show(workspaceAccess(['MD'], has(ALL)))
    const button = screen.getByRole('button', { name: 'Assist' })
    button.focus()
    await act(async () => fireEvent.click(button))
    const drawer = screen.getByRole('dialog', { name: 'Assist' })
    expect(drawer.contains(document.activeElement)).toBe(true)
    // The only control inside is Close: Tab and Shift+Tab stay on it.
    await act(async () => fireEvent.keyDown(document.activeElement!, { key: 'Tab' }))
    expect(drawer.contains(document.activeElement)).toBe(true)
    await act(async () => fireEvent.keyDown(document.activeElement!, { key: 'Tab', shiftKey: true }))
    expect(drawer.contains(document.activeElement)).toBe(true)
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      fireEvent.keyDown(drawer, { key: 'Escape' })
      await new Promise((r) => setTimeout(r, 400))
    })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a nurse sees only the chart, read-only, like a medical assistant', async () => {
    await show(workspaceAccess(['RN'], has(ALL)))
    expect(screen.getByRole('region', { name: 'Chart' }).textContent).toContain('Read-only')
    expect(screen.queryByRole('region', { name: 'Visit' })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Assist' })).toBeNull()
  })

  it('a medical assistant sees only the chart, marked read-only, with no drawers', async () => {
    await show(workspaceAccess(['MA'], has(ALL)))
    expect(screen.getByRole('region', { name: 'Chart' }).textContent).toContain('Read-only')
    expect(screen.queryByRole('region', { name: 'Visit' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Chart' })).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('a role without the workspace is told plainly, with no error', async () => {
    await show(null)
    expect(screen.getByText('The visit workspace isn’t available for your role.')).toBeTruthy()
    expect(screen.queryByRole('region', { name: 'Chart' })).toBeNull()
  })
})
