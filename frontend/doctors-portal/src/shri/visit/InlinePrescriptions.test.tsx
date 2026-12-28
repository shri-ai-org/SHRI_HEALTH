import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { PrescriptionsCard } from './DraftCards'

const listAmbientSuggestions = vi.fn()
const decideAmbientSuggestion = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/ai/ai', () => ({
  listAmbientSuggestions: (...a: unknown[]) => listAmbientSuggestions(...a),
  decideAmbientSuggestion: (...a: unknown[]) => decideAmbientSuggestion(...a),
}))
vi.mock('../../../shri-health/visitSuggestions', async (orig) => ({ ...(await orig<object>()), inlineDraftsOn: () => true }))

let roles = ['MD']
vi.mock('../../../shri-health/opd', async (orig) => ({ ...(await orig<object>()), signedInUser: () => ({ roles }), hasPermission: () => true }))
vi.mock('../../../shri-health/formulary', () => ({ useFormulary: (q: string) => (q.length >= 2 ? [{ drug: 'Amoxicillin 500 mg oral capsule' }] : []) }))

const addRxLine = vi.fn(() => 'pending:1')
const editRxLine = vi.fn()
const state = {
  rx: () => ({ encounterId: 'e1', status: 'draft', removedLines: [], substitutions: {}, added: [{ id: 'p1', drug: 'Amlodipine 5 mg tablet', dose: '5 mg', route: 'Oral', frequency: 'once daily', durationDays: 0, substitutionAllowed: true }], edits: {} }),
  prescriptions: {},
  rxServer: { p1: { alerts: [{ id: 'a1' }], queue: Promise.resolve() } },
  addRxLine,
  editRxLine,
}
vi.mock('../../../shri-health/clinical', () => ({ useClinical: (sel: (s: unknown) => unknown) => sel(state) }))

function at(readOnly = false) {
  render(
    <MemoryRouter initialEntries={['/visit']}>
      <Routes>
        <Route path="/visit" element={<PrescriptionsCard encounterId="e1" readOnly={readOnly} />} />
        <Route path="/encounter/:id/rx" element={<p>Prescription screen</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

const chip = { id: 's1', kind: 'prescription', decision: 'pending', confidence: 'high', rationale: 'Ear infection', proposal: { code: { system: 'rxnorm', code: '1', display: 'Amoxicillin 500 mg' }, dosageText: '3 times a day' } }

beforeEach(() => {
  roles = ['MD']
  // jsdom has no ResizeObserver or matchMedia, which the reject dialog reads.
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => { cleanup(); forgetAll(); vi.clearAllMocks(); vi.unstubAllGlobals() })

describe('Inline prescriptions card (#635 Stage 2, Tue 29 cut)', () => {
  it('edits the dose and directions in place, adds a drug, and keeps one click to the screen', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [] } })
    at()
    const dose = await screen.findByRole('textbox', { name: 'Dose for Amlodipine 5 mg tablet' })
    fireEvent.change(dose, { target: { value: '10 mg' } })
    expect(editRxLine).toHaveBeenCalledWith('e1', 'p1', { dose: '10 mg' })
    fireEvent.change(screen.getByRole('combobox', { name: 'Route and frequency for Amlodipine 5 mg tablet' }), { target: { value: 'Oral · twice daily' } })
    expect(editRxLine).toHaveBeenCalledWith('e1', 'p1', { routeFrequency: 'Oral · twice daily' })
    expect(screen.getByText('Safety alert for Amlodipine 5 mg tablet: review on the Prescriptions screen.')).toBeTruthy()
    expect(screen.getByText('Draft')).toBeTruthy()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Add a drug' }), { target: { value: 'amox' } })
    fireEvent.click(screen.getByRole('button', { name: 'Amoxicillin 500 mg oral capsule' }))
    expect(addRxLine).toHaveBeenCalledWith('e1', expect.objectContaining({ drug: 'Amoxicillin 500 mg oral capsule' }))
    expect(await axeViolations()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Sign, pharmacy and alerts' }))
    expect(screen.getByText('Prescription screen')).toBeTruthy()
  })

  it('starts with an empty dose box, never the old "—", and warns when the dose doesn’t fit the strength', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [] } })
    const before = state.rx
    state.rx = () => ({ ...before(), added: [
      { id: 'p1', drug: 'amoxicillin 500 MG Oral Capsule', dose: '—', route: 'Oral', frequency: 'as prescribed', durationDays: 0, substitutionAllowed: true },
      { id: 'p2', drug: 'lisinopril 10 MG Oral Tablet', dose: '300—', route: 'Oral', frequency: 'once daily', durationDays: 0, substitutionAllowed: true },
      { id: 'p3', drug: 'metFORMIN HCl 500 MG Oral Tablet', dose: '300 mg', route: 'Oral', frequency: 'twice daily', durationDays: 0, substitutionAllowed: true },
    ] })
    try {
      at()
      const box = (name: string) => screen.getByRole('textbox', { name }) as HTMLInputElement
      await screen.findByRole('textbox', { name: 'Dose for amoxicillin 500 MG Oral Capsule' })
      expect(box('Dose for amoxicillin 500 MG Oral Capsule').value).toBe('')
      expect(box('Dose for lisinopril 10 MG Oral Tablet').value).toBe('300—')
      expect(screen.getAllByRole('note').map((n) => n.textContent)).toEqual([
        'Check the dose: The dose has a stray “—” in it. Write the dose again, for example 500 mg.',
        'Check the dose: A dose of 300 mg is 0.6 tablets, which can’t be given. This drug comes as 500 mg tablets.',
      ])
    } finally {
      state.rx = before
    }
  })

  it('shows the server’s sig for a prescription another screen wrote, and locks a signed one', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [] } })
    const before = { rx: state.rx, rxServer: state.rxServer }
    state.rx = () => ({ ...before.rx(), added: [
      { id: 'p1', drug: 'Amlodipine 5 mg tablet', dose: '—', route: 'Oral', frequency: 'as prescribed', durationDays: 0, substitutionAllowed: true, instructions: '1 tablet once daily' },
      { id: 'p2', drug: 'Lisinopril 10 mg tablet', dose: '10 mg', route: 'Oral', frequency: 'once daily', durationDays: 0, substitutionAllowed: true },
    ] })
    state.rxServer = { p1: { alerts: [], queue: Promise.resolve() }, p2: { alerts: [], queue: Promise.resolve(), signed: true } } as never
    try {
      at()
      expect(await screen.findByText(/1 tablet once daily/)).toBeTruthy()
      expect(screen.getByText('10 mg · Oral · once daily')).toBeTruthy()
      expect(screen.getByText('Signed')).toBeTruthy()
      expect(screen.getByText('Draft')).toBeTruthy()
      expect(screen.queryByRole('textbox', { name: /Dose for/ })).toBeNull()
      expect(screen.queryByRole('combobox', { name: /Route and frequency/ })).toBeNull()
    } finally {
      Object.assign(state, before)
    }
  })

  it('accepts an AI suggestion as a draft and rejects one with a reason', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [chip] } })
    decideAmbientSuggestion.mockResolvedValue({ status: 200, data: {} })
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Accept Amoxicillin 500 mg · 3 times a day as a draft' }))
    await waitFor(() => expect(decideAmbientSuggestion).toHaveBeenCalledWith('s1', { decision: 'accepted' }, expect.objectContaining({ 'Idempotency-Key': expect.any(String) })))
    fireEvent.click(await screen.findByRole('button', { name: 'Reject Amoxicillin 500 mg · 3 times a day' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Record rejection' }))
    await waitFor(() => expect(decideAmbientSuggestion).toHaveBeenLastCalledWith('s1', { decision: 'rejected', reason: 'Clinically incorrect' }, expect.anything()))
  })

  it('hides the chips when AI is off (409), and shows nothing to edit for other roles', async () => {
    listAmbientSuggestions.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'x', status: 409, code: 'feature-disabled' } as never))
    roles = ['MA']
    at()
    expect(await screen.findByText('Only an MD or APP can change prescriptions.')).toBeTruthy()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Accept/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open prescriptions' })).toBeTruthy()
  })

  it('lists a signed visit’s prescriptions read only: no adding, no chips, one click to the screen', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [chip] } })
    at(true)
    expect((await screen.findAllByText(/Amlodipine 5 mg tablet/)).length).toBeGreaterThan(0)
    expect(screen.queryByRole('searchbox', { name: 'Add a drug' })).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Accept/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open prescriptions' })).toBeTruthy()
  })
})
