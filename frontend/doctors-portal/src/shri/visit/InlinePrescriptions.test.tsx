import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
const removeRxLine = vi.fn()
const overrideHardStop = vi.fn()
const signRx = vi.fn(async () => true)
const pollRxStatus = vi.fn(() => () => {})
const line = { id: 'p1', drug: 'amoxicillin 500 MG Oral Capsule', dose: '500 mg', route: 'Oral', frequency: 'three times daily', durationDays: 10, substitutionAllowed: true }
const complete = { p1: { quantity: '30', quantityUnit: 'capsule' } }
const blank = () => ({
  prescriptions: { e1: { encounterId: 'e1', status: 'draft', removedLines: [], substitutions: {}, added: [line], edits: complete } } as Record<string, Record<string, unknown>>,
  rxServer: { p1: { alerts: [] as object[], queue: Promise.resolve() } } as Record<string, Record<string, unknown>>,
  rxPharmacy: { e1: { id: 'ph1', name: 'Garden Pharmacy' } } as Record<string, unknown>,
})
const state = {
  ...blank(),
  rx: (id: string) => state.prescriptions[id],
  diagnoses: { e1: [] },
  loadDiagnoses: async () => {},
  loadRxPharmacy: async () => {},
  chooseRxPharmacy: vi.fn(),
  addRxLine, editRxLine, removeRxLine, overrideHardStop, signRx, pollRxStatus,
}
const rec = (patch: object) => { state.prescriptions = { e1: { ...state.prescriptions.e1, ...patch } } }
vi.mock('../../../shri-health/clinical', () => ({
  useClinical: Object.assign((sel: (s: unknown) => unknown) => sel(state), { getState: () => state }),
  searchPharmacies: async () => [],
}))
vi.mock('@/store/session', async (orig) => ({ ...(await orig<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Dr. Avery Chen', identifier: '' }) }))
vi.mock('../../../shri-health/record', () => ({ useProblemsFor: () => [] }))

const onChanged = vi.fn()
const tree = (readOnly = false) => (
    <MemoryRouter initialEntries={['/visit']}>
      <Routes>
        <Route path="/visit" element={<PrescriptionsCard encounterId="e1" readOnly={readOnly} onChanged={onChanged} />} />
        <Route path="/encounter/:id/rx" element={<p>Prescription screen</p>} />
      </Routes>
    </MemoryRouter>
)
const at = (readOnly = false) => render(tree(readOnly))

const chip = { id: 's1', kind: 'prescription', decision: 'pending', confidence: 'high', rationale: 'Ear infection', proposal: { code: { system: 'rxnorm', code: '1', display: 'Amoxicillin 500 mg' }, dosageText: '3 times a day' } }

beforeEach(() => {
  roles = ['MD']
  Object.assign(state, blank())
  listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [] } })
  // jsdom has no ResizeObserver or matchMedia, which the reject dialog reads.
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => { cleanup(); forgetAll(); vi.clearAllMocks(); vi.unstubAllGlobals() })

const box = (name: string) => screen.getByRole('textbox', { name }) as HTMLInputElement
const DRUG = 'amoxicillin 500 MG Oral Capsule'

describe('Prescribing on the visit page (Vimal’s live test, 28 Dec)', () => {
  it('shows the boxes, the quantity and the directions, and never links away', async () => {
    at()
    await screen.findByText('Take 500 mg by mouth three times daily for 10 days')
    expect(box(`Take for ${DRUG}`).value).toBe('500 mg')
    expect(box(`For how many days for ${DRUG}`).value).toBe('10')
    expect(box(`Quantity for ${DRUG}`).value).toBe('30')
    expect((screen.getByRole('combobox', { name: `Refills for ${DRUG}` }) as HTMLSelectElement).value).toBe('0')
    expect(screen.getByText('Garden Pharmacy')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.queryByText(/Prescriptions screen/)).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('adds a drug with its route and an empty dose', async () => {
    at()
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Add a drug' }), { target: { value: 'amox' } })
    fireEvent.click(screen.getByRole('button', { name: 'Amoxicillin 500 mg oral capsule' }))
    expect(addRxLine).toHaveBeenCalledWith('e1', expect.objectContaining({ drug: 'Amoxicillin 500 mg oral capsule', dose: '', route: 'Oral' }))
  })

  it('works the quantity out again with each change, but keeps one the prescriber typed', async () => {
    at()
    await screen.findByText(DRUG)
    fireEvent.change(box(`For how many days for ${DRUG}`), { target: { value: '7' } })
    expect(editRxLine).toHaveBeenLastCalledWith('e1', 'p1', { durationDays: 7, quantity: '21', quantityUnit: 'capsule' })
    fireEvent.change(screen.getByRole('combobox', { name: `How often for ${DRUG}` }), { target: { value: 'twice daily' } })
    expect(editRxLine).toHaveBeenLastCalledWith('e1', 'p1', { routeFrequency: 'Oral · twice daily', quantity: '20', quantityUnit: 'capsule' })
    cleanup()
    rec({ edits: { p1: { quantity: '45', quantityUnit: 'capsule' } } })
    at()
    await screen.findByText(DRUG)
    fireEvent.change(box(`For how many days for ${DRUG}`), { target: { value: '7' } })
    expect(editRxLine).toHaveBeenLastCalledWith('e1', 'p1', { durationDays: 7 })
    expect(screen.getByRole('note').textContent).toContain('needs 30 capsules')
  })

  it('signs and sends here, after showing exactly what is signed', async () => {
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign and send' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Sign and send this prescription?' })
    expect(ask.textContent).toContain('Garden Pharmacy')
    expect(ask.textContent).toContain('Take 500 mg by mouth three times daily for 10 days. 30 capsules, 0 refills.')
    expect(signRx).not.toHaveBeenCalled()
    fireEvent.click(within(ask).getByRole('button', { name: 'Sign and send' }))
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(signRx).toHaveBeenCalledTimes(1)
    expect(pollRxStatus).toHaveBeenCalledWith('e1')
    expect(screen.queryByText('Prescription screen')).toBeNull()
  })

  it('won’t sign while something is missing, and says what', async () => {
    rec({ added: [{ ...line, dose: '', frequency: 'every 6 hours as needed' }], edits: {} })
    state.rxPharmacy = { e1: null }
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign and send' }))
    const said = screen.getByText('Before you can sign').parentElement!.textContent!
    for (const words of ['Dose is not stated yet.', 'Say the most the patient may take in 24 hours.', 'Quantity and its unit are not stated yet.', 'Choose the pharmacy.']) expect(said).toContain(words)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(signRx).not.toHaveBeenCalled()
  })

  it('holds signing on a high alert until it is overridden with a reason, here', async () => {
    state.rxServer.p1.alerts = [{ id: 'a1', kind: 'allergy', severity: 'high', overrideRequired: true, message: 'Active allergy to penicillin.' }]
    at()
    fireEvent.click(await screen.findByRole('button', { name: 'Sign and send' }))
    expect(screen.getByText(/override the alert with your reason, or remove the drug/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Override with a reason' }))
    const gate = await screen.findByRole('alertdialog', { name: 'Override this alert' })
    expect(gate.textContent).toContain('Active allergy to penicillin.')
    fireEvent.change(within(gate).getByRole('textbox'), { target: { value: 'Tolerated amoxicillin in 2024' } })
    fireEvent.click(within(gate).getByRole('checkbox'))
    fireEvent.click(within(gate).getByRole('button', { name: /^Override/ }))
    expect(overrideHardStop).toHaveBeenCalledWith(expect.objectContaining({ encounterId: 'e1', lineId: 'p1', reason: 'Tolerated amoxicillin in 2024' }))
    expect(signRx).not.toHaveBeenCalled()
  })

  it('asks for the route when the drug’s name doesn’t give one', async () => {
    rec({ added: [{ ...line, drug: 'ceftriaxone 1000 MG Injection', dose: '1 g', route: '', frequency: 'once daily' }] })
    at()
    fireEvent.change(await screen.findByRole('combobox', { name: 'Route for ceftriaxone 1000 MG Injection' }), { target: { value: 'Intramuscular' } })
    expect(editRxLine).toHaveBeenCalledWith('e1', 'p1', expect.objectContaining({ routeFrequency: 'Intramuscular · once daily' }))
  })

  it('starts with an empty dose box, never the old "—", and warns when the dose doesn’t fit the strength', async () => {
    rec({ added: [
      { ...line, dose: '—', frequency: 'as prescribed', durationDays: 0 },
      { ...line, id: 'p2', drug: 'lisinopril 10 MG Oral Tablet', dose: '300—' },
      { ...line, id: 'p3', drug: 'metFORMIN HCl 500 MG Oral Tablet', dose: '300 mg' },
    ], edits: {} })
    at()
    await screen.findByText(DRUG)
    expect(box(`Take for ${DRUG}`).value).toBe('')
    expect(box('Take for lisinopril 10 MG Oral Tablet').value).toBe('300—')
    expect(screen.getByRole('note').textContent).toBe('Check the dose: A dose of 300 mg is 0.6 tablets, which can’t be given. This drug comes as 500 mg tablets.')
    fireEvent.click(screen.getByRole('button', { name: 'Sign and send' }))
    expect(screen.getByText(/lisinopril 10 MG Oral Tablet: The dose has a stray/)).toBeTruthy()
  })

  it('shows directions another screen wrote until the boxes replace them, and locks a signed one', async () => {
    rec({ added: [{ ...line, dose: '—', frequency: 'as prescribed', instructions: '3 times a day' }, { ...line, id: 'p2', drug: 'lisinopril 10 MG Oral Tablet', dose: '10 mg', frequency: 'once daily', durationDays: 30 }] })
    state.rxServer.p2 = { alerts: [], queue: Promise.resolve(), signed: true, transmission: { status: 'accepted' } }
    at()
    expect(await screen.findByText(/Written so far: “3 times a day”/)).toBeTruthy()
    expect(screen.getByText('Take 10 mg by mouth once daily for 30 days')).toBeTruthy()
    expect(screen.getByText('Received by the pharmacy')).toBeTruthy()
    expect(screen.getByText('Signed')).toBeTruthy()
    expect(screen.queryByRole('textbox', { name: 'Take for lisinopril 10 MG Oral Tablet' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Remove lisinopril 10 MG Oral Tablet' })).toBeNull()
  })

  it('keeps the cursor in the box when the server confirms a new line', async () => {
    rec({ added: [{ ...line, id: 'pending:1', dose: '5' }] })
    const { rerender } = at()
    const typing = await screen.findByRole('textbox', { name: `Take for ${DRUG}` })
    typing.focus()
    rec({ added: [{ ...line, dose: '5', screenKey: 'pending:1' }] })
    rerender(tree())
    await screen.findByText('Draft')
    expect(document.activeElement).toBe(typing)
    expect(typing.isConnected).toBe(true)
  })

  it('removes a draft', async () => {
    at()
    fireEvent.click(await screen.findByRole('button', { name: `Remove ${DRUG}` }))
    expect(removeRxLine).toHaveBeenCalledWith('e1', 'p1')
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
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
    expect(screen.queryByRole('button', { name: 'Sign and send' })).toBeNull()
  })

  it('lists a signed visit’s prescriptions read only: no adding, no chips, nothing to sign', async () => {
    listAmbientSuggestions.mockResolvedValue({ status: 200, data: { items: [chip] } })
    at(true)
    expect(await screen.findByText(DRUG)).toBeTruthy()
    expect(screen.queryByRole('searchbox', { name: 'Add a drug' })).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Accept/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sign and send' })).toBeNull()
  })
})
