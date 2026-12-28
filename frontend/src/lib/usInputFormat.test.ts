import { describe, expect, it } from 'vitest'

import { deleteAcrossFormat, dobProblem, dobText, dobValue, editPhone, formatPhoneDigits, isForeignPhone, maskDob, pastedDob, phoneDigits, phoneE164, phoneFromValue, phoneProblem } from './usInputFormat'

describe('phone', () => {
  it('formats while typing, one digit at a time', () => {
    let text = ''
    for (const d of '6175550188') text = editPhone(text, text + d, text.length + 1, 'insertText').text
    expect(text).toBe('(617) 555-0188')
    expect(formatPhoneDigits('617')).toBe('(617')
    expect(formatPhoneDigits('6175')).toBe('(617) 5')
    expect(formatPhoneDigits('617555')).toBe('(617) 555')
    expect(formatPhoneDigits('6175550')).toBe('(617) 555-0')
  })
  it('drops a leading 1 or +1 from a U.S. number', () => {
    expect(phoneDigits('+1 617-555-0188')).toBe('6175550188')
    expect(phoneDigits('617.555.0188')).toBe('6175550188')
    expect(phoneDigits('16175550188')).toBe('6175550188')
    expect(phoneFromValue('+16175550188')).toBe('6175550188')
  })
  it('backspace goes over the dash, the space and the bracket', () => {
    // Cursor just after "-": the browser took the dash only; the 5 before it goes instead.
    const dash = editPhone('(617) 555-0188', '(617) 5550188', 9, 'deleteContentBackward')
    expect(dash.digits).toBe('617550188')
    expect(dash.text).toBe('(617) 550-188')
    const bracket = editPhone('(617) 555-0188', '(617 555-0188', 4, 'deleteContentBackward')
    expect(bracket.digits).toBe('615550188')
    expect(bracket.caret).toBe(3)
    expect(deleteAcrossFormat('(617) 5', '(617) ', 6, 'deleteContentBackward')).toEqual({ raw: '(617) ', at: 6 })
    expect(editPhone('(617) 5', '(617) ', 6, 'deleteContentBackward').text).toBe('(617')
  })
  it('keeps the cursor after the digit typed in the middle', () => {
    const mid = editPhone('(617) 555-018', '(6172) 555-018', 5, 'insertText')
    expect(mid.text).toBe('(617) 255-5018')
    expect(mid.caret).toBe(7)
  })
  it('sends E.164 only for a real U.S. number, and names what is wrong', () => {
    expect(phoneE164('6175550188')).toBe('+16175550188')
    expect(phoneE164('617555018')).toBeNull()
    expect(phoneE164('0175550188')).toBeNull()
    expect(phoneProblem('')).toBeNull()
    expect(phoneProblem('617555')).toBe('Enter all 10 digits of the phone number.')
    expect(phoneProblem('6171550188')).toBe('Enter a valid U.S. phone number.')
    expect(phoneProblem('6175550188')).toBeNull()
  })
  it('never cuts a number from another country to a U.S. one (Vimal, #875)', () => {
    // Pasted: kept whole, sent as typed in E.164.
    for (const [pasted, kept] of [['+44 7911 123456', '+447911123456'], ['+91 98450 12345', '+919845012345']] as const) {
      expect(isForeignPhone(pasted)).toBe(true)
      const next = editPhone('', pasted, pasted.length)
      expect(next.digits).toBe(kept)
      expect(next.text).toBe(kept)
      expect(phoneE164(next.digits)).toBe(kept)
      expect(phoneProblem(next.digits)).toBeNull()
    }
    // Loaded from the API: a stored foreign number is shown unchanged, a U.S. one as before.
    expect(phoneFromValue('+447911123456')).toBe('+447911123456')
    expect(formatPhoneDigits(phoneFromValue('+447911123456'))).toBe('+447911123456')
    expect(phoneE164(phoneFromValue('+447911123456'))).toBe('+447911123456')
    expect(isForeignPhone('+16175550188')).toBe(false)
    // More digits than a U.S. number, with no +: kept, not sent, and the field says why.
    expect(phoneDigits('617555018899')).toBe('617555018899')
    expect(phoneE164('617555018899')).toBeNull()
    expect(phoneProblem('617555018899')).toBe('Enter an international number with + and the country code, or a 10-digit U.S. number.')
    // Typing an international number starts with a lone +.
    expect(editPhone('', '+', 1, 'insertText')).toEqual({ text: '+', digits: '+', caret: 1 })
    expect(editPhone('+', '+4', 2, 'insertText').text).toBe('+4')
    expect(phoneProblem('+44')).toBe('Enter an international number with + and the country code, or a 10-digit U.S. number.')
  })
})

describe('date of birth', () => {
  it('fills in the slashes and gives yyyy-mm-dd', () => {
    expect(maskDob('04152020')).toBe('04/15/2020')
    expect(dobValue('04/15/2020')).toBe('2020-04-15')
    expect(dobText('2020-04-15')).toBe('04/15/2020')
    expect(pastedDob('2020-04-15')).toBe('04/15/2020')
    expect(pastedDob('4/5/2020')).toBe('04/05/2020')
    expect(pastedDob('04-15-2020')).toBe('04/15/2020')
    expect(pastedDob('hello')).toBeNull()
  })
  it('backspace after a slash takes the digit before it', () => {
    expect(deleteAcrossFormat('04/15/2020', '0415/2020', 2, 'deleteContentBackward')).toEqual({ raw: '015/2020', at: 1 })
  })
  it('refuses a date that is not real, before 1900 or in the future', () => {
    const today = '2026-12-28'
    expect(dobProblem('', today)).toBeNull()
    expect(dobProblem('2020-04-15', today)).toBeNull()
    expect(dobProblem('2026-12-28', today)).toBeNull()
    expect(dobProblem('2026-12-29', today)).toBe('The date of birth can’t be in the future.')
    expect(dobProblem('02/30/2020', today)).toBe('Enter a real date, such as 04/15/2020.')
    expect(dobProblem('01/01/1899', today)).toBe('Enter a year from 1900 on.')
    expect(dobProblem('04/15', today)).toBe('Enter the date of birth as MM/DD/YYYY.')
  })
  it('reads the date as a calendar day in any time zone', () => {
    // Dec 31 stays Dec 31: the check never builds a local Date from the text.
    expect(dobValue('12/31/1999')).toBe('1999-12-31')
    expect(dobValue('01/01/1900')).toBe('1900-01-01')
  })
})
