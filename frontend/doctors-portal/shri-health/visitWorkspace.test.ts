import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'

import { axeViolations } from '../../src/test/axe'
import { VisitWorkspacePage } from '../src/shri/visit/VisitWorkspacePage'
import { visitWorkspaceOn, workspaceAccess, type WorkspaceAccess } from './visitWorkspace'

// W17 slice 1 (#635): the visit workspace shell, its columns and who sees them (Vimal's decisions,
// 7693863660). No network: the encounter and patient lookups are stand-ins. Synthetic data (D12).
const ENCOUNTER_ID = '0e000000-0000-4000-8000-000000000001'
const access = vi.hoisted(() => ({ value: null as WorkspaceAccess | null }))
vi.mock('./visitWorkspace', async (actual) => ({ ...(await actual<object>()), currentWorkspaceAccess: () => access.value }))
vi.mock('./encounter', () => ({ maybeEncounter: (id: string) => (id ? { id, patientId: 'sample' } : undefined) }))
vi.mock('./kit', async (actual) => ({ ...(await actual<object>()), patientByAnyId: () => PATIENTS[0] }))

const ALL = new Set(['encounters:read', 'notes:create', 'appointments:status', 'notes:sign', 'encounters:close'])
const has = (held: Set<string>) => (p: string) => held.has(p)

afterEach(() => {
  cleanup()
  access.value = null
})

async function show(a: WorkspaceAccess | null) {
  access.value = a
  await act(async () => {
    render(
      createElement(
        MemoryRouter,
        { initialEntries: [`/encounter/${ENCOUNTER_ID}/workspace`] },
        createElement(Routes, null, createElement(Route, { path: '/encounter/:id/workspace', element: createElement(VisitWorkspacePage) })),
      ),
    )
  })
}

describe('who sees which part of the visit workspace', () => {
  it('MD and APP see the whole workspace and may start the consultation', () => {
    for (const role of ['MD', 'APP'])
      expect(workspaceAccess([role], has(ALL))).toEqual({ chart: true, chartReadOnly: false, visit: true, assist: true, start: true, finish: true })
  })
  it('RN sees the chart and the visit, may start, has no assist column and may not Sign & finish', () => {
    expect(workspaceAccess(['RN'], has(ALL))).toEqual({ chart: true, chartReadOnly: false, visit: true, assist: false, start: true, finish: false })
  })
  it('MA sees only the chart, read-only, and may not start', () => {
    expect(workspaceAccess(['MA'], has(ALL))).toEqual({ chart: true, chartReadOnly: true, visit: false, assist: false, start: false, finish: false })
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
  it('shows the banner and the three columns, each "Work in progress", for a doctor', async () => {
    await show(workspaceAccess(['MD'], has(ALL)))
    for (const name of ['Chart', 'Visit', 'Assist']) expect(screen.getAllByRole('region', { name }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('region', { name: 'Work in progress' })).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Chart' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Assist' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('opens the assist drawer and closes it with Escape, focus back on its button', async () => {
    await show(workspaceAccess(['MD'], has(ALL)))
    const button = screen.getByRole('button', { name: 'Assist' })
    button.focus()
    await act(async () => fireEvent.click(button))
    const drawer = screen.getByRole('dialog', { name: 'Assist' })
    expect(document.activeElement).toBe(drawer)
    expect(await axeViolations()).toEqual([])
    await act(async () => fireEvent.keyDown(drawer, { key: 'Escape' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it('a nurse gets no assist column and no Assist button', async () => {
    await show(workspaceAccess(['RN'], has(ALL)))
    expect(screen.queryByRole('region', { name: 'Assist' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Assist' })).toBeNull()
    expect(screen.getByRole('region', { name: 'Visit' })).toBeTruthy()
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
