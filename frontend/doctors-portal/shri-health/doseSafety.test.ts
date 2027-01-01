import { describe, expect, it } from 'vitest'

import { doseWarnings, noDose, strayDash, timesPerDay, type DoseLine } from './doseSafety'

const line = (patch: Partial<DoseLine> = {}): DoseLine => ({
  drug: 'amoxicillin 500 MG Oral Capsule', dose: '500 mg', frequency: 'three times daily', durationDays: 7, quantity: '21', quantityUnit: 'capsule', ...patch,
})

describe('dose checks before signing (fixed rules, D99)', () => {
  it('finds nothing to say about a prescription that adds up', () => {
    expect(doseWarnings(line())).toEqual([])
    expect(doseWarnings(line({ dose: '1 capsule' }))).toEqual([])
    expect(doseWarnings(line({ drug: 'lisinopril 10 MG Oral Tablet', dose: '5 mg', frequency: 'once daily', durationDays: 30, quantity: '15', quantityUnit: 'tablets' }))).toEqual([])
    expect(doseWarnings(line({ drug: 'levothyroxine sodium 0.05 MG Oral Tablet', dose: '50 mcg', frequency: 'once daily', durationDays: 90, quantity: '90', quantityUnit: 'tablet' }))).toEqual([])
  })

  it('warns when the quantity isn’t dose × times a day × days', () => {
    expect(doseWarnings(line({ quantity: '30' }))).toEqual(['The quantity is 30 capsules, but 500 mg three times daily for 7 days needs 21 capsules.'])
    expect(doseWarnings(line({ dose: '1000 mg' }))).toEqual(['The quantity is 21 capsules, but 1000 mg three times daily for 7 days needs 42 capsules.'])
    expect(doseWarnings(line({ drug: 'amoxicillin 50 MG/ML Oral Suspension', dose: '250 mg', frequency: 'every 12 hours', durationDays: 10, quantity: '150', quantityUnit: 'mL' })))
      .toEqual(['The quantity is 150 mL, but 250 mg every 12 hours for 10 days needs 100 mL.'])
  })

  it('warns when the dose can’t be made from the drug’s strength', () => {
    expect(doseWarnings(line({ dose: '300 mg', quantity: undefined }))).toEqual(['A dose of 300 mg is 0.6 capsules, which can’t be given. This drug comes as 500 mg capsules.'])
    // Half a plain tablet is fine; half a slow-release one is not.
    expect(doseWarnings(line({ drug: 'metoprolol tartrate 50 MG Oral Tablet', dose: '25 mg', quantity: undefined }))).toEqual([])
    expect(doseWarnings(line({ drug: '24 HR metoprolol succinate 50 MG Extended Release Oral Tablet', dose: '25 mg', quantity: undefined }))[0]).toMatch(/0\.5 tablets, which can’t be given/)
  })

  it('warns about a slipped zero and a dose with no unit', () => {
    expect(doseWarnings(line({ dose: '5000 mg', quantity: undefined }))).toEqual(['A dose of 5000 mg is 10 capsules at a time. Check the dose and the strength.'])
    expect(doseWarnings(line({ dose: '300' }))).toEqual(['The dose is "300" with no unit. Add one, such as mg or tablets.'])
  })

  it('tells the old placeholder from a dose saved with it, and from a range', () => {
    expect([noDose('—'), noDose(' '), noDose('300—'), noDose('5—10 mg')]).toEqual([true, true, false, false])
    expect([strayDash('300—'), strayDash('— 300 mg'), strayDash('—'), strayDash('5—10 mg'), strayDash('1—2 tablets')]).toEqual([true, true, false, false, false])
    expect(doseWarnings(line({ dose: '—' }))).toEqual([])
  })

  it('never misreads a number: a range or a decimal comma is left alone, a thousands comma is read', () => {
    expect(doseWarnings(line({ dose: '5—10 mg' }))).toEqual([])
    expect(doseWarnings(line({ dose: '2,5 mg' }))).toEqual([])
    expect(doseWarnings(line({ dose: '1,000 mg', quantity: '42' }))).toEqual([])
  })

  it('stays silent where it can’t tell: combinations, inhalers, ranges, as needed, other units', () => {
    expect(doseWarnings(line({ drug: 'amoxicillin 875 MG / clavulanate 125 MG Oral Tablet', dose: '875 mg', quantityUnit: 'tablet' }))).toEqual([])
    expect(doseWarnings(line({ drug: 'albuterol 0.09 MG/ACTUAT Metered Dose Inhaler', dose: '0.18 mg', quantity: '1', quantityUnit: 'inhaler' }))).toEqual([])
    expect(doseWarnings(line({ dose: '1-2 capsules' }))).toEqual([])
    expect(doseWarnings(line({ frequency: 'every 6 hours as needed', quantity: '10' }))).toEqual([])
    expect(doseWarnings(line({ quantity: '1', quantityUnit: 'bottle' }))).toEqual([])
    expect(timesPerDay('as prescribed')).toBeUndefined()
    expect(timesPerDay('once a week')).toBeUndefined()
  })

  it('accepts half tablets rounded up to a whole one, and nothing further', () => {
    const half = { drug: 'metoprolol tartrate 50 MG Oral Tablet', dose: '25 mg', frequency: 'once daily', durationDays: 7, quantityUnit: 'tablet' }
    expect(doseWarnings({ ...half, quantity: '4' })).toEqual([])
    expect(doseWarnings({ ...half, quantity: '5' })).toHaveLength(1)
    expect(doseWarnings({ ...half, quantity: '3' })).toHaveLength(1)
  })
})
