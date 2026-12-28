import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Consent, ProcedureDetails } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { renderSignedForm, type Outcome, type ProcedureDraft, type SignedHow } from '../../../shri-health/procedureNote'
import { ProcedureCard, type ProcedureData } from './ProcedureCard'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// #635 W9: the patient signs on screen, the consent is recorded and the note starts; ASA, sedation and
// typed doses go with the note's sections in one save, then it is signed once. Synthetic only.
const CONSENT = { id: 'c1', patientId: 'p1', kind: 'procedure', decision: 'permit', signatureMethod: 'electronic', signedAt: '2026-12-22T20:00:00Z', status: 'active', createdAt: '2026-12-22T20:00:00Z' } as Consent
const DRAFT: ProcedureDraft = { noteId: 'n1', etag: '"1"', sections: [{ id: 's1', title: 'Procedure', required: true }, { id: 's2', title: 'Complications', required: false }] }

function setup(o: { consent?: Outcome<Consent>; sign?: Array<Outcome<null> & { etag?: string }> } = {}) {
  const calls = { consent: 0, start: 0, how: [] as SignedHow[], signed: [] as Array<[ProcedureDraft, ProcedureDetails, Record<string, string>]> }
  const data: ProcedureData = {
    render: (_p, _s, _at, how) => {
      calls.how.push(how)
      return Promise.resolve(new Blob(['png'], { type: 'image/png' }))
    },
    consent: () => {
      calls.consent++
      return Promise.resolve(o.consent ?? { kind: 'done', value: CONSENT })
    },
    start: () => {
      calls.start++
      return Promise.resolve({ kind: 'done', value: DRAFT })
    },
    sign: (d, details, sections) => {
      calls.signed.push([d, details, sections])
      return Promise.resolve(o.sign?.shift() ?? { kind: 'done', value: null })
    },
  }
  return { data, calls }
}

async function show(data: ProcedureData) {
  await act(async () => {
    render(<ProcedureCard encounterId="e1" patientId="p1" data={data} />)
  })
  fireEvent.click(screen.getByRole('button', { name: 'Add a procedure note' }))
}

async function signAsPatient() {
  fireEvent.change(screen.getByRole('textbox', { name: 'Procedure' }), { target: { value: 'lumbar puncture' } })
  const pad = screen.getByRole('img', { name: /not signed yet/ })
  fireEvent.pointerDown(pad, { clientX: 10, clientY: 10 })
  fireEvent.pointerMove(pad, { clientX: 40, clientY: 30 })
  fireEvent.pointerUp(pad)
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Patient signed' }))
  })
}

beforeEach(() => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
  // jsdom has no canvas drawing; the pad only needs a context to draw on.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, clearRect() {}, fillText() {} } as never)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('ProcedureCard', () => {
  it('shows no consent or signature pad until a procedure is added', async () => {
    await act(async () => {
      render(<ProcedureCard encounterId="e1" patientId="p1" data={setup().data} />)
    })
    expect(screen.queryByRole('img', { name: /not signed yet/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Add a procedure note' })).toBeTruthy()
  })

  it('offers nothing to add on a signed visit', async () => {
    let container!: HTMLElement
    await act(async () => {
      ;({ container } = render(<ProcedureCard encounterId="e1" patientId="p1" data={setup().data} canAdd={false} />))
    })
    expect(container.textContent).toBe('')
  })

  it('needs the procedure and the signature before the patient has signed', async () => {
    await show(setup().data)
    expect((screen.getByRole('button', { name: 'Patient signed' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByRole('textbox', { name: 'Procedure' }), { target: { value: 'lumbar puncture' } })
    expect(screen.getByText(/I agree to lumbar puncture\./)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Patient signed' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('lets the patient sign by typing their name, with no pointer', async () => {
    const s = setup()
    await show(s.data)
    fireEvent.change(screen.getByRole('textbox', { name: 'Procedure' }), { target: { value: 'lumbar puncture' } })
    const name = screen.getByRole('textbox', { name: "Or type the patient's full name to sign" })
    fireEvent.change(name, { target: { value: 'Alex Rivera' } })
    expect(screen.getByRole('img', { name: "Patient's signature: signed" })).toBeTruthy()
    const signed = screen.getByRole('button', { name: 'Patient signed' }) as HTMLButtonElement
    // A typed name needs the patient's agreement box first (Vimal, 23 Dec).
    expect(signed.disabled).toBe(true)
    const agree = screen.getByRole('checkbox', { name: 'I agree to this procedure' })
    fireEvent.click(agree)
    expect(signed.disabled).toBe(false)
    fireEvent.change(name, { target: { value: '' } })
    expect(signed.disabled).toBe(true)
    expect(screen.queryByRole('checkbox', { name: 'I agree to this procedure' })).toBeNull()
    fireEvent.change(name, { target: { value: 'Alex Rivera' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'I agree to this procedure' }))
    fireEvent.click(signed)
    await waitFor(() => expect(s.calls).toMatchObject({ consent: 1, start: 1 }))
    expect(s.calls.how).toEqual([{ witness: 'Test Clinician', typedName: true }])
  })

  it('shows the witness, and a drawn signature needs no agreement box', async () => {
    const s = setup()
    await show(s.data)
    expect(screen.getByText('Witness: Test Clinician')).toBeTruthy()
    await signAsPatient()
    expect(screen.queryByRole('checkbox', { name: 'I agree to this procedure' })).toBeNull()
    expect(s.calls.how).toEqual([{ witness: 'Test Clinician', typedName: false }])
  })

  it('writes the witness and how it was signed onto the form', async () => {
    const text: string[] = []
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ fillRect() {}, drawImage() {}, measureText: () => ({ width: 10 }), fillText: (t: string) => text.push(t) } as never)
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((cb) => cb(new Blob(['png'])))
    await renderSignedForm('lumbar puncture', document.createElement('canvas'), 'Dec 23, 2026, 4:30 PM', { witness: 'Test Clinician', typedName: true })
    expect(text).toContain('Witnessed by Test Clinician')
    expect(text).toContain('Signed by typed name on Dec 23, 2026, 4:30 PM (Pacific time)')
  })

  it('records the consent, starts the note, and signs it once with the details', async () => {
    const s = setup()
    await show(s.data)
    await signAsPatient()
    expect(s.calls).toMatchObject({ consent: 1, start: 1 })
    fireEvent.change(screen.getByRole('combobox', { name: 'ASA class' }), { target: { value: 'II' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Sedation' }), { target: { value: 'minimal' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Medicine 1' }), { target: { value: 'Lidocaine 1%' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Dose and route of medicine 1' }), { target: { value: '5 mL SC' } })
    expect((screen.getByRole('button', { name: 'Sign procedure note' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('Still to write: Procedure.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/^Procedure/, { selector: 'textarea' }), { target: { value: 'L3-L4, clear fluid.' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign procedure note' }))
    })
    expect(s.calls.signed[0]![1]).toEqual({ asaClass: 'II', sedation: 'minimal', medicationsGiven: [{ name: 'Lidocaine 1%', doseText: '5 mL SC' }], consentId: 'c1' })
    expect(s.calls.signed[0]![2]).toEqual({ s1: 'L3-L4, clear fluid.' })
    expect(screen.getByRole('status').textContent).toContain('Procedure note signed')
  })

  it("says plainly when the consent can't be saved, and starts no note", async () => {
    const s = setup({ consent: { kind: 'problem', problem: 'offline' } })
    await show(s.data)
    await signAsPatient()
    expect(screen.getByRole('alert').textContent).toContain("Couldn't reach the server")
    expect(s.calls.start).toBe(0)
  })

  it('reads a stale note in plain words and keeps the newer version', async () => {
    const s = setup({ sign: [{ kind: 'problem', problem: 'stale', etag: '"2"' }] })
    await show(s.data)
    await signAsPatient()
    fireEvent.change(screen.getByLabelText(/^Procedure/, { selector: 'textarea' }), { target: { value: 'Done.' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign procedure note' }))
    })
    expect(screen.getByRole('alert').textContent).toContain('changed in another tab')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign procedure note' }))
    })
    expect(s.calls.signed[1]![0].etag).toBe('"2"')
  })

  it('has no axe violations on either step', async () => {
    const s = setup()
    await show(s.data)
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
    await signAsPatient()
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
