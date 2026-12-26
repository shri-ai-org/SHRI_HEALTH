import { cleanup, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { NoteToVisitPage, PatientEntry } from '../src/shri/visit/VisitEntry'
import { useBoard } from './opd'
import { consultPath } from './record'
import { consultationPageOn, workspacePath } from './visitWorkspace'
import type { StatusBoardItem } from '../../src/api/generated/model'

// #635 Stage 2 "Entry" (Vimal, 22 Dec): with both switches on, Start consultation, the queue and a
// patient with a visit today open the visit page, and the old note address redirects there; never a
// bare note page. Synthetic IDs only (D12).
const today = (patientId: string, encounterId: string) =>
  ({ patient: { id: patientId }, encounterId }) as unknown as StatusBoardItem

function Where() {
  const { pathname, search, hash } = useLocation()
  return createElement('p', null, `at ${pathname}${search}${hash}`)
}

function at(path: string) {
  render(createElement(MemoryRouter, { initialEntries: [path] },
    createElement(Routes, null,
      createElement(Route, { path: '/encounter/:id/note', element: createElement(NoteToVisitPage) }),
      createElement(Route, { path: '/patient/:id', element: createElement(PatientEntry, { record: createElement('p', null, 'the record') }) }),
      createElement(Route, { path: '*', element: createElement(Where) }))))
}

afterEach(() => {
  cleanup()
  useBoard.setState({ items: [] })
})

describe('the way into a visit (#635 Stage 2)', () => {
  it('is the visit page only with both switches on', () => {
    expect(consultationPageOn({ VITE_FEATURE_VISIT_WORKSPACE: 'on', VITE_FEATURE_CONSULTATION_V2: 'on' })).toBe(true)
    expect(consultationPageOn({ VITE_FEATURE_VISIT_WORKSPACE: 'on' })).toBe(false)
    expect(consultationPageOn({ VITE_FEATURE_CONSULTATION_V2: 'on' })).toBe(false)
    expect(workspacePath('e-1')).toBe('/encounter/e-1/workspace')
  })

  it('Start consultation opens the visit page, or the note with the page off', () => {
    useBoard.setState({ items: [today('p-1', 'e-1')] })
    expect(consultPath({ id: 'p-1' }, true)).toBe('/encounter/e-1/workspace')
    expect(consultPath({ id: 'p-1' }, false)).toBe('/encounter/e-1/note')
    expect(consultPath({ id: 'p-2' }, true)).toBeUndefined()
  })

  it('the old note address redirects to the visit page, keeping the hash', () => {
    at('/encounter/e-9/note#plan')
    expect(screen.getByText('at /encounter/e-9/workspace#plan')).toBeTruthy()
  })

  it("a patient with a visit today opens that visit's page", () => {
    useBoard.setState({ items: [today('p-1', 'e-1')] })
    at('/patient/p-1')
    expect(screen.getByText('at /encounter/e-1/workspace')).toBeTruthy()
  })

  it('a patient without a visit today, or ?view=record, shows the record', () => {
    useBoard.setState({ items: [today('p-1', 'e-1')] })
    at('/patient/p-2')
    expect(screen.getByText('the record')).toBeTruthy()
    cleanup()
    at('/patient/p-1?view=record')
    expect(screen.getByText('the record')).toBeTruthy()
  })
})
