// SHRI_HEALTH data layer: the API helpers care-entry's screens import, over SHRI_HEALTH's own
// client (CSRF, Idempotency-Key, If-Match, Problem errors). Errors are worded by their Problem
// code (problemCopy), never by the server's title.
import { ApiError } from '../../src/api/client'
import { fieldErrorMessage, fieldKey, problemCopy } from '../../src/design-system/problem/problem'

export { ApiError, newIdempotencyKey } from '../../src/api/client'
export { keepsKey } from '../../src/lib/keepsKey'

/** Started with SHRI_API=real (vite.config.ts): no sample data, and the clinic's time zone and
 *  currency come from the server. Off in mock mode. */
export const REAL_API: boolean = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

/** Plain words for a refusal, for the toasts and alerts the screens already have. */
export function problemMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : String(error)
  if (error.networkError) return 'The server did not answer. Check the connection and try again.'
  const ref = error.problem.requestId ? ` (reference ${error.problem.requestId})` : ''
  return `${reason(error)}${ref}`
}

/** The desk's name for each field the server can refuse; a pointer also covers the ones below it. */
const FIELD_NAMES: Record<string, string> = {
  '/name/given': 'First name',
  '/name/family': 'Last name',
  '/birthDate': 'Date of birth',
  '/phones': 'Phone number',
  '/emails': 'Email',
  '/address': 'Address',
  '/address/city': 'City',
  '/address/state': 'State',
  '/address/postalCode': 'ZIP code',
  '/homeFacilityId': 'Home facility',
  '/generalPractitionerId': 'Provider',
  '/consents': 'Consent forms',
  '/payerId': 'Insurance company',
  '/memberId': 'Member ID',
  '/groupNumber': 'Group number',
  '/startDate': 'Start date',
  '/endDate': 'End date',
  '/appointmentTypeId': 'Visit type',
  '/providerId': 'Doctor',
  '/roomLocationId': 'Room',
  '/reasonText': 'Reason',
  '/amount': 'Amount',
  '/method': 'Payment method',
}

/** The refused fields this screen's reader can find, in words: "Phone number: This is not in the right format." */
function namedFields(error: ApiError): string {
  const out: string[] = []
  for (const e of error.problem.errors ?? []) {
    const pointer = fieldKey(e)
    const key = Object.keys(FIELD_NAMES)
      .filter((k) => pointer === k || pointer.startsWith(`${k}/`))
      .sort((a, b) => b.length - a.length)[0]
    const line = key ? `${FIELD_NAMES[key]}: ${fieldErrorMessage(e.code)}` : null
    if (line && !out.includes(line)) out.push(line)
  }
  return out.join(' ')
}

/** True when the server refused the time of a booking: outside the doctor's hours, or already past. */
export const timeRefused = (error: unknown): boolean => error instanceof ApiError && (error.problem.errors ?? []).some((e) => fieldKey(e).endsWith('/startAt'))

/** Why, and what to do next. Never points at highlighted fields: these messages stand alone. */
function reason(error: ApiError): string {
  if (timeRefused(error)) return "That time can't be booked. It is outside the doctor's hours or has passed. Choose another time."
  const fields = namedFields(error)
  if (fields) return `${fields} Correct it and try again.`
  switch (error.problem.code) {
    case 'validation-failed':
    case 'business-rule-violation':
      return "This doesn't fit the practice's rules, so it wasn't saved. Check what you entered, then try again."
    case 'malformed-request':
    case 'internal-error':
      return 'Something went wrong on the server. Try again; if it keeps happening, contact support.'
    case 'idempotency-key-reused':
      return "The earlier request was already answered, so this one wasn't sent. Try again."
    case 'not-found':
      return "We couldn't find this record. It may have been removed, or you may not have access to it. Reload the page and try again."
    default:
      return problemCopy(error.problem).message
  }
}
