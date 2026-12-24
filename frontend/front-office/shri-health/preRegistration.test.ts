import { describe, expect, it } from 'vitest'
import { acceptErrors, initialForm, preRegistrationOn, rejectErrors, toAccept, toReject, usDate } from './preRegistration'

describe('pre-registration accept (#748, D138)', () => {
  it('is on only when the build sets VITE_FEATURE_PRE_REGISTRATION=on', () => {
    expect(preRegistrationOn({ VITE_FEATURE_PRE_REGISTRATION: 'on' })).toBe(true)
    expect(preRegistrationOn({})).toBe(false)
    expect(preRegistrationOn({ VITE_FEATURE_PRE_REGISTRATION: 'true' })).toBe(false)
  })

  it('pre-fills the current working facility (the first) and sends it only with several', () => {
    const form = { ...initialForm(['fac-b', 'fac-a']), idDocumentType: 'passport' as const }
    expect(form.homeFacilityId).toBe('fac-b')
    expect(toAccept(form, true)).toEqual({ identityVerified: true, idDocumentType: 'passport', homeFacilityId: 'fac-b' })
    expect(toAccept({ ...form, homeFacilityId: 'fac-a' }, true).homeFacilityId).toBe('fac-a')
    expect(toAccept(form, false)).toEqual({ identityVerified: true, idDocumentType: 'passport' })
  })

  it('needs the ID, a facility with several, and a reason after a duplicate warning', () => {
    const empty = initialForm([])
    expect(Object.keys(acceptErrors(empty, true, true)).sort()).toEqual(['homeFacilityId', 'idDocumentType', 'overrideReason'])
    expect(acceptErrors({ ...empty, idDocumentType: 'state-id' }, false, false)).toEqual({})
  })

  it('sends the override with its reason after a duplicate warning', () => {
    const form = { idDocumentType: 'state-id' as const, homeFacilityId: '', overrideReason: '  Different person  ' }
    expect(toAccept(form, false)).toEqual({
      identityVerified: true,
      idDocumentType: 'state-id',
      duplicateCheck: 'override',
      duplicateOverrideReason: 'Different person',
    })
  })

  it('shows dates of birth as U.S. dates', () => {
    expect(usDate('2020-04-15')).toBe('04/15/2020')
    expect(usDate(undefined)).toBe('—')
  })
})

describe('pre-registration reject (D96)', () => {
  it('needs a reason, and detail only for Other', () => {
    expect(rejectErrors({ reasonCode: '', reasonText: '' })).toHaveProperty('reasonCode')
    expect(rejectErrors({ reasonCode: 'spam', reasonText: '' })).toEqual({})
    expect(rejectErrors({ reasonCode: 'other', reasonText: ' ' })).toHaveProperty('reasonText')
  })
  it('sends the detail only when there is some', () => {
    expect(toReject({ reasonCode: 'duplicate', reasonText: '  ' })).toEqual({ reasonCode: 'duplicate' })
    expect(toReject({ reasonCode: 'other', reasonText: ' Test ' })).toEqual({ reasonCode: 'other', reasonText: 'Test' })
  })
})
