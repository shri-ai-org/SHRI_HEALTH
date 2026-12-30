import { describe, expect, it } from 'vitest'

import { fromPatient, planSearch, toE164 as patientE164, toPatientCreate as quickCreate } from './patients'
import { emptyRegistration, isUsPhone, toEmergencyContact, toPatientCreate } from './registration'
import { isValidMobile, toEditableMobile } from '../src/utils/phone'

// Vimal (review of bd8f3ef6): the front office's older phone rules cut a foreign number to 10 digits
// and saved a wrong U.S. number. One shared rule now (src/lib/usInputFormat). Synthetic numbers only.
const FOREIGN = ['+447911123456', '+919845012345']

describe('foreign phone numbers in the front office', () => {
  it.each(FOREIGN)('registration sends %s whole for the patient and the relation', (number) => {
    const f = emptyRegistration()
    f.basicInfo = { ...f.basicInfo, firstName: 'Avery401', lastName: 'Example118', date: '1990-04-12', phoneNo: number, relationPhoneno: number, address: '1 Sample Way', city: 'Springfield', state: 'CA', zip: '90001' }
    expect(isUsPhone(number)).toBe(true)
    const body = toPatientCreate(f)
    expect(body.phones?.[0]?.number).toBe(number)
    expect(JSON.stringify(body)).not.toMatch(/\+1(4479|9198)/)
    f.basicInfo = { ...f.basicInfo, relationFirstname: 'Jordan', relationLastname: 'Example118', relation: 'Spouse' }
    expect(toEmergencyContact(f).phones?.[0]?.number).toBe(number)
  })

  it.each(FOREIGN)('quick registration sends %s whole', (number) => {
    const body = quickCreate({ firstName: 'Avery401', lastName: 'Example118', birthDate: '1990-04-12', sex: 'female', mobile: number } as Parameters<typeof quickCreate>[0])
    expect(body.phones?.[0]?.number).toBe(number)
  })

  it.each(FOREIGN)('the details card opens %s whole and saves it unchanged', (number) => {
    const editable = toEditableMobile(number)
    expect(editable).toBe(number)
    expect(isValidMobile(editable)).toBe(true)
    expect(patientE164(editable)).toBe(number)
  })

  it.each(FOREIGN)('a saved %s reads back unchanged through the patient record and the details card', (number) => {
    const patient = fromPatient({ id: 'p-1', mrn: 'SH-1', name: { given: ['Avery401'], family: 'Example118' }, birthDate: '1990-04-12', gender: 'female', phones: [{ number }] } as unknown as Parameters<typeof fromPatient>[0])
    expect(patient.mobile).toBe(number)
    const editable = toEditableMobile(patient.mobile ?? '')
    expect(editable).toBe(number)
    expect(patientE164(editable)).toBe(number)
  })

  it.each(FOREIGN)('the search bar looks for %s as stored', (number) => {
    expect(planSearch(number)).toEqual({ criteria: { phone: number } })
  })

  it('keeps U.S. numbers as before', () => {
    expect(patientE164('(617) 555-0188')).toBe('+16175550188')
    expect(toEditableMobile('+16175550188')).toBe('6175550188')
    expect(planSearch('(617) 555-0188')).toEqual({ criteria: { phone: '+16175550188' } })
  })
})
