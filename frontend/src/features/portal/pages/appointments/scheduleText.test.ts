import { timeHint, typeLabel, visitLength } from './SchedulePage'

// Synthetic data only.
describe('schedule wording', () => {
  it('never shows "undefined" for a visit length', () => {
    expect(visitLength(30)).toBe('30 min')
    for (const bad of [undefined, null, NaN, 0, '30']) expect(visitLength(bad)).toBe('')
    expect(typeLabel({ name: 'Follow-up visit', durationMinutes: undefined })).toBe('Follow-up visit')
    expect(typeLabel({ name: 'Follow-up visit', durationMinutes: undefined, telehealth: true })).toBe('Follow-up visit (video)')
    expect(typeLabel({ name: 'Follow-up visit', durationMinutes: 20, telehealth: true })).toBe('Follow-up visit (20 min, video)')
  })

  it('says what is missing before times can be shown, and nothing once all four are set', () => {
    const f = { facilityId: 'f', appointmentTypeId: 't', providerId: 'p', date: '2027-01-05' }
    expect(timeHint({ ...f, providerId: '' }, '2026-12-31', '2027-01-30')).toBe('Select a location, type, provider and date first')
    expect(timeHint({ ...f, date: null }, '2026-12-31', '2027-01-30')).toBe('Select a location, type, provider and date first')
    expect(timeHint({ ...f, date: '2027-03-01' }, '2026-12-31', '2027-01-30')).toBe('Choose a date from 12/31/2026 to 01/30/2027 first')
    expect(timeHint(f, '2026-12-31', '2027-01-30')).toBeUndefined()
  })
})
