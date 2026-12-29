import { describe, expect, it } from 'vitest'

import { quantityFor, readDirections, routeOf, writeDirections, AS_NEEDED, FREQUENCIES, ROUTES } from './directions'

const base = { dose: '1 capsule', route: 'Oral', frequency: 'three times daily', durationDays: 10, refills: 0 }

describe('the directions (Vimal’s live test, 28 Dec)', () => {
  it('writes them in label words', () => {
    expect(writeDirections(base)).toBe('Take 1 capsule by mouth three times daily for 10 days')
    expect(writeDirections({ ...base, durationDays: 1 })).toBe('Take 1 capsule by mouth three times daily for 1 day')
    expect(writeDirections({ ...base, extra: 'Take with food' })).toBe('Take 1 capsule by mouth three times daily for 10 days. Take with food')
    expect(writeDirections({ ...base, frequency: 'every 6 hours as needed', maxDaily: '4 capsules' })).toBe('Take 1 capsule by mouth every 6 hours as needed, no more than 4 capsules in 24 hours for 10 days')
    expect(writeDirections({ ...base, dose: '10 units', route: 'Subcutaneous', frequency: 'at bedtime', durationDays: 30, refills: 2 })).toBe('Inject 10 units under the skin at bedtime')
  })

  it('leaves out a maximum once it isn’t taken as needed', () => {
    expect(writeDirections({ ...base, maxDaily: '4 capsules' })).toBe('Take 1 capsule by mouth three times daily for 10 days')
  })

  it('says nothing until the dose, the route and how often are stated', () => {
    for (const gap of [{ dose: '' }, { dose: '—' }, { route: '' }, { frequency: '' }, { frequency: 'as prescribed' }]) expect(writeDirections({ ...base, ...gap })).toBeUndefined()
  })

  it('reads back exactly what it wrote, for every route and frequency', () => {
    for (const route of Object.keys(ROUTES)) {
      for (const frequency of [...FREQUENCIES, ...AS_NEEDED]) {
        for (const more of [{}, { extra: 'Take with food. Avoid alcohol.' }, { refills: 3 }, ...(AS_NEEDED.includes(frequency) ? [{ maxDaily: '4' }] : []), { durationDays: 0 }]) {
          const d = { ...base, route, frequency, maxDaily: undefined, extra: undefined, ...more }
          const text = writeDirections(d)
          const back = readDirections(text, { days: d.durationDays, refills: d.refills })
          expect(writeDirections(back!)).toBe(text)
          expect([back?.dose, back?.frequency, back?.maxDaily, back?.extra]).toEqual([d.dose, d.frequency, d.maxDaily, d.extra])
        }
      }
    }
  })

  it('never guesses at somebody else’s words', () => {
    const saved = { days: 10, refills: 0 }
    for (const text of [undefined, '', '3 times a day', 'Take 1 capsule by mouth once daily before breakfast', '1 tablet by mouth daily', 'Take 1 capsule by mouth three times daily for 7 days']) expect(readDirections(text, saved)).toBeUndefined()
  })

  it('takes the route from RxNorm’s name, and asks when it doesn’t say', () => {
    expect(['amoxicillin 500 MG Oral Capsule', 'nitroglycerin 0.4 MG Sublingual Tablet', 'latanoprost 0.05 MG/ML Ophthalmic Solution', 'hydrocortisone 10 MG/ML Topical Cream', 'insulin glargine 100 UNT/ML Pen Injector', 'ceftriaxone 1000 MG Injection'].map(routeOf))
      .toEqual(['Oral', 'Sublingual', 'Eye', 'Topical', 'Subcutaneous', ''])
  })
})

describe('the quantity', () => {
  const line = { drug: 'amoxicillin 500 MG Oral Capsule', dose: '500 mg', frequency: 'three times daily', durationDays: 10 }
  it('is dose × times a day × days, from a count or from the strength', () => {
    expect(quantityFor(line)).toEqual({ value: '30', unit: 'capsule' })
    expect(quantityFor({ ...line, dose: '2 capsules', durationDays: 7 })).toEqual({ value: '42', unit: 'capsule' })
    expect(quantityFor({ ...line, drug: 'amoxicillin 50 MG/ML Oral Suspension', dose: '250 mg', durationDays: 7 })).toEqual({ value: '105', unit: 'mL' })
  })
  it('rounds half tablets up to whole ones', () => {
    expect(quantityFor({ drug: 'metoprolol tartrate 50 MG Oral Tablet', dose: '25 mg', frequency: 'once daily', durationDays: 7 })).toEqual({ value: '4', unit: 'tablet' })
  })
  it('is left to the prescriber when the rules can’t tell', () => {
    for (const c of [{ frequency: 'every 6 hours as needed' }, { frequency: 'once weekly' }, { durationDays: 0 }, { dose: 'a thin layer' }, { frequency: 'as prescribed' }]) expect(quantityFor({ ...line, ...c })).toBeUndefined()
  })
})
