import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'

// The prescription record's writes (Vimal's live test, 28 Dec): what is signed is what is on screen,
// a removed draft stays removed, and another drug can be added after signing. Synthetic only.
/** On: a read runs its loader. */
const loaders = vi.hoisted(() => ({ on: false }))
const calls: [string, string, unknown?][] = []
const toasts: { title: string; detail?: string }[] = []
let version = 1
let onUpdate: () => Promise<void> = async () => {}
let onCreate: () => Promise<void> = async () => {}
let onOverride: () => Promise<void> = async () => {}
let onRemove: () => Promise<void> = async () => {}
const answer = (data: object) => ({ status: 200, data, headers: new Headers({ ETag: `"${++version}"` }) })
vi.mock('../../src/api/generated/endpoints/medications/medications', () => ({
  createPrescription: async () => { calls.push(['create', '']); await onCreate(); return answer({ id: 'n1' }) },
  updatePrescription: async (id: string, body: unknown) => { calls.push(['update', id, body]); await onUpdate(); return answer({ id }) },
  checkPrescriptionSafety: async (id: string) => { calls.push(['check', id]); return answer({ alerts: [], checkedAt: 'now' }) },
  signAndSendPrescription: async (id: string) => { calls.push(['sign', id]); return answer({ id, transmission: { status: 'queued' } }) },
  markPrescriptionEnteredInError: async (id: string, body: unknown) => { calls.push(['remove', id, body]); await onRemove(); return answer({ id }) },
  getPrescription: async (id: string) => answer({ id, status: 'draft', pharmacyId: 'ph1', medication: { text: DRUG }, dosageText: 'Take 500 mg by mouth twice daily for 10 days', daysSupply: 10, refills: 0, alerts: [] }),
  listEncounterPrescriptions: async () => ({ status: 200, data: { items: [{ id: 'p1' }] } }),
  listPharmacies: async () => ({ status: 200, data: { items: [] } }),
  overrideAlert: async (id: string) => { calls.push(['override', id]); await onOverride(); return answer({}) },
}))
vi.mock('./resource', async (orig) => ({ ...(await orig<object>()), read: (_key: string, load: () => unknown) => (loaders.on ? void load() : undefined) }))
vi.mock('./encounter', async (orig) => ({ ...(await orig<object>()), maybeEncounter: () => ({ patientId: 'pt1' }) }))
vi.mock('./formulary', async (orig) => ({ ...(await orig<object>()), rxNormProduct: () => ({ code: '1', display: 'x', drug: { doseForm: 'Oral Capsule' } }) }))

const { useClinical } = await import('./clinical')
const { basketFor } = await import('./rx')
const { directionsOf } = await import('./directions')
const { useUI } = await import('@/store/ui')

const DRUG = 'amoxicillin 500 MG Oral Capsule'
const line = { drug: DRUG, dose: '500 mg', route: 'Oral', frequency: 'twice daily', durationDays: 10, substitutionAllowed: true }
const store = () => useClinical.getState()
const gate = () => basketFor([], store().prescriptions.e1, [])[0]
const names = () => calls.map(([what, id]) => `${what} ${id}`.trim())
const settle = () => new Promise((r) => setTimeout(r, 20))
const sign = () => store().signRx({ encounterId: 'e1', by: 'Dr. Avery Chen', registrationNo: '' })
const refusal = (status: number) => new ApiError({ type: 'about:blank', title: 'Refused', status, code: 'precondition-failed' } as never)

beforeEach(() => {
  calls.length = 0
  toasts.length = 0
  onUpdate = onCreate = onRemove = onOverride = async () => {}
  useUI.setState({ toast: (t: { title: string; detail?: string }) => void toasts.push(t) } as never)
  useClinical.setState({
    prescriptions: { e1: { encounterId: 'e1', status: 'draft', removedLines: [], substitutions: {}, added: [{ ...line, id: 'p1' }], edits: {} } },
    rxServer: { p1: { etag: '"1"', pharmacyId: 'ph1', alerts: [], queue: Promise.resolve() } },
    rxPharmacy: { e1: { id: 'ph1', name: 'Garden Pharmacy', detail: '' } },
  } as never)
})

describe('a saved draft read back', () => {
  it('has its unit from the drug when no quantity was saved yet', async () => {
    loaders.on = true
    useClinical.setState({ prescriptions: {} } as never)
    store().rx('e1')
    await settle()
    loaders.on = false
    expect(store().prescriptions.e1!.edits?.p1).toMatchObject({ quantity: undefined, quantityUnit: 'capsule' })
  })
})

describe('signing', () => {
  it('saves a change typed just before Sign first, then signs that version', async () => {
    store().editRxLine('e1', 'p1', { dose: '1 capsule', durationDays: 7 })
    expect(await sign()).toBe(true)
    expect(names()).toEqual(['update p1', 'check p1', 'sign p1'])
    expect(calls[0][2]).toMatchObject({ dosageText: 'Take 1 capsule by mouth twice daily for 7 days', daysSupply: 7, pharmacyId: 'ph1' })
  })

  it('never signs a line whose last change could not be saved', async () => {
    onUpdate = async () => { throw new TypeError('Failed to fetch') }
    store().editRxLine('e1', 'p1', { dose: '1 capsule' })
    expect(await sign()).toBe(false)
    expect(names()).not.toContain('sign p1')
    expect(toasts.at(-1)?.detail).toContain(`Your last change to ${DRUG} was not saved, so it was not signed.`)
    // Still on screen, and saved by the next Sign once the connection is back.
    onUpdate = async () => {}
    expect(await sign()).toBe(true)
    expect(names().slice(-3)).toEqual(['update p1', 'check p1', 'sign p1'])
  })

  it('shows the server’s version when the change was refused as out of date', async () => {
    onUpdate = async () => { throw refusal(412) }
    store().editRxLine('e1', 'p1', { dose: '1 capsule' })
    expect(await sign()).toBe(false)
    const rec = store().prescriptions.e1
    expect([rec.status, rec.added?.[0].dose, rec.edits?.p1?.dose]).toEqual(['draft', '500 mg', undefined])
    onUpdate = async () => {}
    calls.length = 0
    expect(await sign()).toBe(true)
    expect(names()).toEqual(['sign p1'])
  })

  it('never signs for a pharmacy that could not be saved', async () => {
    onUpdate = async () => { throw new TypeError('Failed to fetch') }
    store().chooseRxPharmacy('e1', { id: 'ph2', name: 'Willow Pharmacy', detail: '' })
    expect(await sign()).toBe(false)
    expect(names()).not.toContain('sign p1')
  })
})

describe('what is confirmed is what is sent', () => {
  it('saves the directions the card shows, after changing from as needed to regular', async () => {
    store().editRxLine('e1', 'p1', { routeFrequency: 'Oral · every 6 hours as needed', maxDaily: '4 capsules' })
    store().editRxLine('e1', 'p1', { routeFrequency: 'Oral · twice daily' })
    expect(directionsOf(gate())).toBe('Take 500 mg by mouth twice daily for 10 days')
    await sign()
    expect((calls[0][2] as { dosageText: string }).dosageText).toBe('Take 500 mg by mouth twice daily for 10 days')
  })

  it('moves a draft saved for another pharmacy to the one shown before signing it', async () => {
    useClinical.setState({ rxServer: { p1: { ...store().rxServer.p1, pharmacyId: 'ph9' } } })
    expect(await sign()).toBe(true)
    expect(names()).toEqual(['update p1', 'check p1', 'sign p1'])
    expect(calls[0][2]).toMatchObject({ pharmacyId: 'ph1' })
  })
})

describe('high alerts', () => {
  const alert = (id: string, kind: string, message: string) => ({ id, kind, severity: 'high', overrideRequired: true, message })
  const give = () => store().overrideHardStop({ encounterId: 'e1', lineId: 'p1', reason: 'Tolerated before', prescriber: 'Dr. Avery Chen', coSigner: '', auditEvent: '' })
  const alerts = (...list: object[]) => useClinical.setState({ rxServer: { p1: { ...store().rxServer.p1, alerts: list } } } as never)

  it('names every one before an override, and stops again for one found later', async () => {
    alerts(alert('a1', 'allergy', 'Active allergy to penicillin.'), alert('a2', 'interaction', 'Interacts with warfarin.'))
    expect(gate().stop).toMatchObject({ rule: 'Allergy and Drug interaction — fixed rule', finding: 'Active allergy to penicillin. Interacts with warfarin.' })
    give()
    expect(gate().override?.reason).toBe('Tolerated before')
    await settle()
    expect(names()).toEqual(['override a1', 'override a2'])
    alerts(alert('a1', 'allergy', 'Active allergy to penicillin.'), alert('a3', 'duplicate-medication', 'Already takes amoxicillin.'))
    expect(gate().override).toBeUndefined()
    expect(gate().stop?.finding).toBe('Already takes amoxicillin.')
  })

  it('stops again when the override could not be recorded', async () => {
    alerts(alert('a1', 'allergy', 'Active allergy to penicillin.'))
    onOverride = async () => { throw refusal(500) }
    give()
    await settle()
    expect(gate().override).toBeUndefined()
    expect(toasts).toHaveLength(1)
  })
})

describe('adding and removing', () => {
  it('saves what was typed while the draft was being created', async () => {
    let created = () => {}
    onCreate = () => new Promise((r) => { created = r })
    const id = store().addRxLine('e1', { ...line, dose: '' })!
    store().editRxLine('e1', id, { dose: '500 mg' })
    created()
    await settle()
    expect(calls.find(([what]) => what === 'update')).toEqual(['update', 'n1', expect.objectContaining({ dosageText: 'Take 500 mg by mouth twice daily for 10 days' })])
  })

  it('marks a removed draft entered-in-error, and brings it back if that fails', async () => {
    store().removeRxLine('e1', 'p1')
    await settle()
    expect(calls).toEqual([['remove', 'p1', { reason: 'Removed by the prescriber before signing.' }]])
    expect(store().prescriptions.e1.removedLines).toEqual(['p1'])
    onRemove = async () => { throw refusal(500) }
    store().removeRxLine('e1', 'p1')
    await settle()
    expect(store().prescriptions.e1.removedLines).toEqual([])
    expect(toasts).toHaveLength(1)
  })

  it('removes one that was still being created', async () => {
    let created = () => {}
    onCreate = () => new Promise((r) => { created = r })
    store().removeRxLine('e1', store().addRxLine('e1', { ...line, dose: '' })!)
    created()
    await settle()
    expect(names()).toEqual(['create', 'remove n1'])
  })

  it('adds another drug after signing, signs only that one, and leaves the signed one alone', async () => {
    expect(await sign()).toBe(true)
    store().addRxLine('e1', { ...line })
    await settle()
    calls.length = 0
    store().chooseRxPharmacy('e1', { id: 'ph2', name: 'Willow Pharmacy', detail: '' })
    store().removeRxLine('e1', 'p1')
    await settle()
    expect(store().prescriptions.e1.removedLines).toEqual([])
    expect(await sign()).toBe(true)
    expect(names()).toEqual(['update n1', 'check n1', 'sign n1'])
  })
})
