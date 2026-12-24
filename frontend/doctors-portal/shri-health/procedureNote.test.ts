import { describe, expect, it } from 'vitest'

import { ApiError } from '../../src/api/client'
import { consentStatement, detailsBody, procedureNoteOn, procedureProblem } from './procedureNote'

// #635 W9: the flag, the signed words, the structured body as sent, the problems. Synthetic only.
const err = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())

describe('procedureNote', () => {
  it('is off unless the flag is on', () => {
    expect(procedureNoteOn({})).toBe(false)
    expect(procedureNoteOn({ VITE_FEATURE_PROCEDURE_NOTE: 'on' })).toBe(true)
  })

  it('words the consent with the procedure', () => {
    expect(consentStatement('  lumbar puncture ')).toMatch(/^I agree to lumbar puncture\. The reason for it/)
  })

  it('sends only what was recorded, doses as typed', () => {
    expect(detailsBody({ medicines: [{ name: ' ', doseText: '' }], consentId: 'c1' })).toEqual({ consentId: 'c1' })
    expect(detailsBody({ asaClass: 'IIE', sedation: 'moderate', medicines: [{ name: 'Midazolam', doseText: ' 2 mg IV ' }, { name: 'Fentanyl', doseText: '' }], consentId: 'c1' })).toEqual({
      asaClass: 'IIE',
      sedation: 'moderate',
      medicationsGiven: [{ name: 'Midazolam', doseText: '2 mg IV' }, { name: 'Fentanyl' }],
      consentId: 'c1',
    })
  })

  it('maps the answers the screen explains', () => {
    expect(procedureProblem(err(409, 'record-locked'))).toBe('locked')
    expect(procedureProblem(err(412, 'precondition-failed'))).toBe('stale')
    expect(procedureProblem(err(422, 'file-not-ready'))).toBe('not-ready')
    expect(procedureProblem(err(403, 'break-glass-required'))).toBe('restricted')
    expect(procedureProblem(new Error('x'))).toBe('error')
  })
})
