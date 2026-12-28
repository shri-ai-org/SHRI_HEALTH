/**
 * SHRI_HEALTH: how a U.S. phone number and a date of birth are typed, in every app (Vimal, 28 Dec).
 * Plain functions, no styling, so the front office, the patient portal and the doctors' portal
 * each wrap them in their own look. Values sent to the API never change shape: a phone is E.164
 * (`+16175550188`, API_STANDARDS §6.2) and a date of birth is yyyy-mm-dd.
 *
 * Phone: digits only, at most 10, shown as (617) 555-0188 while typing; a leading 1 or +1 is
 * dropped (no U.S. area code starts with 1). A number from another country is kept whole, never cut. Date of birth: MM/DD/YYYY with the slashes filled in,
 * a real calendar date from 1900 to today, read as a calendar day and never through a time zone.
 */

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/
const NANP = /^[2-9]\d{2}[2-9]\d{6}$/
export const FIRST_YEAR = 1900

/**
 * Backspace or Delete that took only a formatting character ("/", "(", ")", " ", "-") takes the
 * digit beside it instead, so the cursor never sticks on a bracket or slash. A formatting
 * character at the end still just goes.
 */
export function deleteAcrossFormat(before: string, raw: string, at: number, inputType: string | undefined): { raw: string; at: number } {
  const digits = (s: string) => s.replace(/\D/g, '')
  if (raw.length >= before.length || at >= raw.length || digits(raw) !== digits(before)) return { raw, at }
  // Step over any formatting left between the cursor and the digit to delete.
  if (inputType === 'deleteContentBackward') {
    let i = at - 1
    while (i >= 0 && !/\d/.test(raw[i]!)) i--
    return i < 0 ? { raw, at } : { raw: raw.slice(0, i) + raw.slice(i + 1), at: i }
  }
  if (inputType === 'deleteContentForward') {
    let i = at
    while (i < raw.length && !/\d/.test(raw[i]!)) i++
    return i >= raw.length ? { raw, at } : { raw: raw.slice(0, i) + raw.slice(i + 1), at }
  }
  return { raw, at }
}

/**
 * Where the cursor goes in formatted text: just after its `digits`-th digit, and past the
 * formatting that follows it when typing, so the next digit lands in the next part.
 */
export function caretAfterDigits(text: string, digits: number, pastFormat: boolean): number {
  let pos = 0
  for (let seen = 0; pos < text.length && seen < digits; pos++) if (/\d/.test(text[pos]!)) seen++
  if (pastFormat) while (pos < text.length && !/\d/.test(text[pos]!)) pos++
  return pos
}

// ── Phone ────────────────────────────────────────────────────────────────────────────────────────

const E164 = /^\+[1-9]\d{6,14}$/

/**
 * A number from another country: it starts with + and a country code other than 1, or it has
 * more digits than a U.S. number. It is never cut to 10 digits (that would turn +44 7911 123456
 * into a valid-looking U.S. number); it is kept as typed, digits only, with its + if it had one.
 */
export function isForeignPhone(value: string): boolean {
  const all = value.replace(/\D/g, '')
  if (/^\s*\+/.test(value) && all !== '' && !all.startsWith('1')) return true
  return all.replace(/^1/, '').length > 10
}

/**
 * The digits a phone field keeps. A U.S. number: the national digits, a leading 1 (or +1) dropped,
 * at most 10. A number from another country (isForeignPhone): its digits as typed, at most 15,
 * with its + kept. A lone + stays so an international number can be typed.
 */
export function phoneDigits(raw: string): string {
  const all = raw.replace(/\D/g, '')
  const plus = /^\s*\+/.test(raw)
  if (plus && all === '') return '+'
  if (isForeignPhone(raw)) return `${plus ? '+' : ''}${all.slice(0, 15)}`
  return all.replace(/^1/, '').slice(0, 10)
}

/** Digits as they are typed: "617" → "(617", "617555" → "(617) 555", ten → "(617) 555-0188". A foreign number is shown as kept. */
export function formatPhoneDigits(digits: string): string {
  const d = phoneDigits(digits)
  if (!d || d.startsWith('+') || d.length > 10) return d
  if (d.length <= 3) return `(${d}`
  if (d.length <= 6) return `(${d.slice(0, 3)}) ${d.slice(3)}`
  return `(${d.slice(0, 3)}) ${d.slice(3, 6)}-${d.slice(6)}`
}

/** A real U.S. number as E.164 (`+16175550188`), or a foreign number already in E.164 form (`+447911123456`); null otherwise. */
export function phoneE164(digits: string): string | null {
  const d = phoneDigits(digits)
  if (E164.test(d)) return d
  return NANP.test(d) ? `+1${d}` : null
}

/** E.164 or national digits from the API, as the digits a field edits; a stored foreign number is unchanged. */
export function phoneFromValue(value: string | null | undefined): string {
  return phoneDigits(value ?? '')
}

/**
 * One keystroke in a phone field: the new text, where the cursor goes and the digits.
 * `before` is the text shown before the edit; `raw` and `at` are the input's value and cursor.
 */
export function editPhone(before: string, raw: string, at: number, inputType?: string): { text: string; caret: number; digits: string } {
  const deleting = raw.length < before.length
  const fixed = deleteAcrossFormat(before, raw, at, inputType)
  const digits = phoneDigits(fixed.raw)
  const text = formatPhoneDigits(digits)
  // Count the digits before the cursor that stay: a dropped leading 1 is not one of them.
  const head = fixed.raw.slice(0, fixed.at).replace(/\D/g, '')
  const foreign = digits.startsWith('+') || digits.length > 10
  const dropped = !foreign && /^1/.test(fixed.raw.replace(/\D/g, '')) ? 1 : 0
  const count = Math.min(Math.max(head.length - dropped, 0), digits.replace(/\D/g, '').length)
  return { text, digits, caret: digits === '+' ? 1 : caretAfterDigits(text, count, !deleting) }
}

/** What is wrong with a typed phone, in plain words; null when it is empty, a real U.S. number or a complete international number. */
export function phoneProblem(digits: string): string | null {
  const d = phoneDigits(digits)
  if (!d || NANP.test(d) || E164.test(d)) return null
  if (d.startsWith('+') || d.length > 10) return 'Enter an international number with + and the country code, or a 10-digit U.S. number.'
  return d.length < 10 ? 'Enter all 10 digits of the phone number.' : 'Enter a valid U.S. phone number.'
}

// ── Date of birth ───────────────────────────────────────────────────────────────────────────────

/**
 * Digits only, with the slashes filled in: "04" becomes "04/" while typing. While deleting, a
 * slash is added only if it is still there, so backspace can go back over it.
 */
export function maskDob(raw: string, deleting = false): string {
  const digits = raw.replace(/\D/g, '').slice(0, 8)
  const keepSlash = !deleting || raw.endsWith('/')
  let out = digits.slice(0, 2)
  if (digits.length > 2 || (digits.length === 2 && keepSlash)) out += '/'
  out += digits.slice(2, 4)
  if (digits.length > 4 || (digits.length === 4 && keepSlash)) out += '/'
  return out + digits.slice(4)
}

/** A pasted whole date (ISO, MM/DD/YYYY or eight digits) as MM/DD/YYYY; null for anything else. */
export function pastedDob(pasted: string): string | null {
  const text = pasted.trim()
  const two = (n: string) => n.padStart(2, '0')
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(text)
  if (m) return `${two(m[2]!)}/${two(m[3]!)}/${m[1]}`
  m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(text)
  if (m) return `${two(m[1]!)}/${two(m[2]!)}/${m[3]}`
  return /^\d{8}$/.test(text) ? maskDob(text) : null
}

export function isoDate(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

/** A day that exists on the calendar, from 1900 on. Checked in UTC, so no time zone moves it. */
export function realDate(year: number, month: number, day: number): boolean {
  const d = new Date(Date.UTC(year, month - 1, day))
  return year >= FIRST_YEAR && d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day
}

/** yyyy-mm-dd for a complete real date, '' for nothing typed, otherwise the text as typed. */
export function dobValue(text: string): string {
  const digits = text.replace(/\D/g, '')
  if (!digits) return ''
  if (digits.length !== 8) return text
  const [month, day, year] = [Number(digits.slice(0, 2)), Number(digits.slice(2, 4)), Number(digits.slice(4))]
  return realDate(year, month, day) ? isoDate(year, month, day) : text
}

/** yyyy-mm-dd as MM/DD/YYYY; anything else is shown as it is. */
export function dobText(value: string): string {
  const m = ISO.exec(value)
  return m ? `${m[2]}/${m[3]}/${m[1]}` : value
}

/** Today on this device, as yyyy-mm-dd (the calendar day the person sees). */
export function localToday(): string {
  const now = new Date()
  return isoDate(now.getFullYear(), now.getMonth() + 1, now.getDate())
}

/**
 * What is wrong with a date of birth (yyyy-mm-dd or the text as typed), in plain words; null when
 * it is empty or fine. `today` is yyyy-mm-dd; ISO strings compare as calendar days.
 */
export function dobProblem(value: string, today: string = localToday()): string | null {
  if (!value) return null
  if (!ISO.test(value)) {
    const digits = value.replace(/\D/g, '')
    if (digits.length < 8) return 'Enter the date of birth as MM/DD/YYYY.'
    const year = Number(digits.slice(4))
    return year < FIRST_YEAR ? `Enter a year from ${FIRST_YEAR} on.` : 'Enter a real date, such as 04/15/2020.'
  }
  return value > today ? 'The date of birth can’t be in the future.' : null
}
