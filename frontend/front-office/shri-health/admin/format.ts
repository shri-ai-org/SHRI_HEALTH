// SHRI_HEALTH: dates and small helpers for the Administration screens. Times show in the clinic's
// time zone (D40) once the front office has read it, else America/Los_Angeles: never the computer's.
import { ApiError } from '../../../src/api/client'
import { getClinicTimeZone } from '../../src/domain/time'

/** The zone when the clinic's isn't known yet (D40): the clinic's own, never the computer's. */
export const FALLBACK_TIME_ZONE = 'America/Los_Angeles'

const clinicZone = (): string => getClinicTimeZone() ?? FALLBACK_TIME_ZONE

export function when(at: string | undefined | null): string {
  if (!at) return '—'
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short', timeZone: clinicZone() }).format(new Date(at))
}

/** `YYYY-MM-DD`, `days` before today, as a day in the clinic's zone. */
export function dayBefore(days: number): string {
  const d = new Date(Date.now() - days * 86_400_000)
  return new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: clinicZone() }).format(d)
}

/** A plain line for a failed read; a 403 says the account can't read it. */
export function readFailure(err: unknown, what: string): string {
  if (err instanceof ApiError && err.status === 403) return `Your account can't read ${what}.`
  return `Couldn't read ${what}. Try again.`
}

/** Abbreviations that stay in capitals: `phi-read` → "PHI read", `ai` → "AI". */
const ABBREVIATIONS = new Set(['phi', 'ai', 'mfa', 'api', 'id', 'sso', 'sms', 'pdf', 'mrn', 'fhir', 'hl7', 'npi'])

/** `breakGlass` → "Break glass", `integration-messages` → "Integration messages", `phi-read` → "PHI read". */
export function words(code: string): string {
  const spaced = code.replace(/[-_]/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase()
  const parts = spaced.split(' ').map((w) => (ABBREVIATIONS.has(w) ? w.toUpperCase() : w))
  const text = parts.join(' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}
