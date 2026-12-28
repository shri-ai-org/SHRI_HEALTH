import { afterEach, describe, expect, it } from 'vitest'

import type { RxRecord } from '@/store/clinical'

import { useClinical } from './clinical'
import { basketFor } from './rx'

// A seeded sig in its own words: the screen reads no separate dose or frequency from it.
const line = { id: 'rx1', drug: 'Omeprazole 20 mg capsule', dose: '—', route: 'Oral', frequency: 'as prescribed', durationDays: 60, substitutionAllowed: true, instructions: 'Take 1 capsule by mouth once daily before breakfast' }
// The server's quantity and refills ride on the screen's edits (shri-health RxLineEdit).
const rec = { encounterId: 'e1', status: 'draft', removedLines: [], substitutions: {}, added: [line], edits: { rx1: { quantity: '60', quantityUnit: 'capsule', refills: 2 } } } as RxRecord

afterEach(() => useClinical.setState({ rxServer: {} }))

describe('basketFor, a signed line (Vimal’s audit, 8017699378)', () => {
  it('has nothing left to state once the server has signed it', () => {
    useClinical.setState({ rxServer: { rx1: { signed: true, alerts: [], queue: Promise.resolve() } } } as never)
    const [l] = basketFor([], rec, [])
    expect(l.gaps).toEqual([])
    expect(l.durationDays).toBe(60)
    expect(l.refills).toBe(2)
  })

  it('still lists what is missing on a draft', () => {
    useClinical.setState({ rxServer: { rx1: { signed: false, alerts: [], queue: Promise.resolve() } } } as never)
    expect(basketFor([], rec, [])[0].gaps).toEqual(['Dose and frequency are not stated yet.'])
  })
})

describe('basketFor, the dose checks (Vimal’s live test, 28 Dec)', () => {
  const draft = (dose: string, edit: object = {}) => {
    useClinical.setState({ rxServer: { rx1: { signed: false, alerts: [], queue: Promise.resolve() } } } as never)
    const added = [{ ...line, drug: 'amoxicillin 500 MG Oral Capsule', instructions: undefined, dose, frequency: 'three times daily', durationDays: 7 }]
    return basketFor([], { ...rec, added, edits: { rx1: { quantity: '21', quantityUnit: 'capsule', ...edit } } } as never, [])[0]
  }

  it('drops the old placeholder from a saved dose, and keeps the space while typing', () => {
    expect(draft('300—').dose).toBe('300')
    expect(draft('—', { dose: '300 ' }).dose).toBe('300 ')
    expect(draft('—').dose).toBe('—')
  })

  it('asks to check a dose and a quantity that don’t add up, never on a signed line', () => {
    expect(draft('500 mg').doseWarnings).toEqual([])
    expect(draft('500 mg', { quantity: '30' }).doseWarnings).toHaveLength(1)
    useClinical.setState({ rxServer: { rx1: { signed: true, alerts: [], queue: Promise.resolve() } } } as never)
    expect(basketFor([], rec, [])[0].doseWarnings).toEqual([])
  })
})
