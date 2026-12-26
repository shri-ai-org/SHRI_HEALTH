// Pre-registrations (#748, D138): the front desk's queue of portal sign-ups and its Accept step.
//
//   listPreRegistrations({ status: 'pending' })  ⇒ the queue
//   acceptPreRegistration(id, body)              ⇐ identityVerified, idDocumentType, homeFacilityId,
//                                                  duplicateCheck / duplicateOverrideReason
//   rejectPreRegistration(id, body)              ⇐ reasonCode, reasonText (required for `other`); D96
//
// The home facility is pre-filled with the user's current working facility (their first, in the
// session's order, as #728's registration form lists them) and sent only when the user has several;
// with one, the server uses it.

import {
  acceptPreRegistration as apiAcceptPreRegistration,
  listPreRegistrations as apiListPreRegistrations,
  rejectPreRegistration as apiRejectPreRegistration,
} from '../../src/api/generated/endpoints/patients/patients'
import type { PreRegistration, PreRegistrationAccept, PreRegistrationAcceptIdDocumentType, PreRegistrationReject, PreRegistrationRejectReasonCode } from '../../src/api/generated/model'
import { ApiError, newIdempotencyKey } from './client'

/** Behind VITE_FEATURE_PRE_REGISTRATION, off by default. */
export function preRegistrationOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_PRE_REGISTRATION === 'on'
}

export type ListOutcome = { kind: 'ok'; items: PreRegistration[] } | { kind: 'denied' } | { kind: 'failed' }

/** The pending pre-registrations, oldest first as the server sends them. */
export async function loadPending(): Promise<ListOutcome> {
  try {
    const res = await apiListPreRegistrations({ status: 'pending', limit: 100 })
    if (res.status === 200) return { kind: 'ok', items: res.data.items }
    return res.status === 403 ? { kind: 'denied' } : { kind: 'failed' }
  } catch (error) {
    return error instanceof ApiError && error.status === 403 ? { kind: 'denied' } : { kind: 'failed' }
  }
}

export const ID_DOCUMENTS: { value: PreRegistrationAcceptIdDocumentType; label: string }[] = [
  { value: 'drivers-license', label: 'Driver’s license' },
  { value: 'state-id', label: 'State ID' },
  { value: 'passport', label: 'Passport' },
  { value: 'military-id', label: 'Military ID' },
  { value: 'other', label: 'Other photo ID' },
]

export interface AcceptForm {
  idDocumentType: PreRegistrationAcceptIdDocumentType | ''
  homeFacilityId: string
  /** Set once the server warned of a possible duplicate and the desk registers anyway. */
  overrideReason: string
}

/** The pre-filled form: the user's current working facility (their first), changeable. */
export function initialForm(userFacilityIds: readonly string[]): AcceptForm {
  return { idDocumentType: '', homeFacilityId: userFacilityIds[0] ?? '', overrideReason: '' }
}

export function acceptErrors(f: AcceptForm, severalFacilities: boolean, duplicateWarned: boolean): Partial<Record<keyof AcceptForm, string>> {
  return {
    ...(f.idDocumentType ? {} : { idDocumentType: 'Select the photo ID you checked' }),
    ...(severalFacilities && !f.homeFacilityId ? { homeFacilityId: 'Select Home Facility' } : {}),
    ...(duplicateWarned && !f.overrideReason.trim() ? { overrideReason: 'Say why this is not the same patient' } : {}),
  }
}

export function toAccept(f: AcceptForm, severalFacilities: boolean): PreRegistrationAccept {
  return {
    identityVerified: true,
    idDocumentType: f.idDocumentType as PreRegistrationAcceptIdDocumentType,
    // D138: omitted for a user with one facility (the server uses it); required with several.
    ...(severalFacilities && f.homeFacilityId ? { homeFacilityId: f.homeFacilityId } : {}),
    ...(f.overrideReason.trim() ? { duplicateCheck: 'override', duplicateOverrideReason: f.overrideReason.trim() } : {}),
  }
}

export type AcceptOutcome =
  | { kind: 'done'; patientId?: string }
  | { kind: 'duplicate' }
  | { kind: 'denied' }
  | { kind: 'gone' }
  | { kind: 'failed'; error: unknown }

/** One attempt; a new Idempotency-Key per attempt, since the body changes after a duplicate warning. */
export async function accept(id: string, body: PreRegistrationAccept): Promise<AcceptOutcome> {
  try {
    const res = await apiAcceptPreRegistration(id, body, { 'Idempotency-Key': newIdempotencyKey() })
    if (res.status === 200) return { kind: 'done', patientId: res.data.patientId }
    return { kind: 'failed', error: new Error('The pre-registration was not accepted') }
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.problem.code === 'possible-duplicate') return { kind: 'duplicate' }
      if (error.status === 403) return { kind: 'denied' }
      if (error.status === 404 || error.status === 409) return { kind: 'gone' }
    }
    return { kind: 'failed', error }
  }
}

/** Why the front desk turns one away (D96). Nothing is sent to the person; it is deleted 30 days later. */
export const REJECT_REASONS: { value: PreRegistrationRejectReasonCode; label: string }[] = [
  { value: 'duplicate', label: 'Already registered (duplicate)' },
  { value: 'incomplete', label: 'Details incomplete' },
  { value: 'not-our-practice', label: 'Not our practice' },
  { value: 'spam', label: 'Spam or test' },
  { value: 'other', label: 'Other' },
]

export interface RejectForm {
  reasonCode: PreRegistrationRejectReasonCode | ''
  reasonText: string
}

export function rejectErrors(f: RejectForm): Partial<Record<keyof RejectForm, string>> {
  const e: Partial<Record<keyof RejectForm, string>> = {}
  if (!f.reasonCode) e.reasonCode = 'Choose why you are rejecting it'
  if (f.reasonCode === 'other' && !f.reasonText.trim()) e.reasonText = 'Say why'
  return e
}

export function toReject(f: RejectForm): PreRegistrationReject {
  const text = f.reasonText.trim()
  return { reasonCode: f.reasonCode as PreRegistrationRejectReasonCode, ...(text ? { reasonText: text } : {}) }
}

export type RejectOutcome = { kind: 'done' } | { kind: 'denied' } | { kind: 'gone' } | { kind: 'failed'; error: unknown }

export async function reject(id: string, body: PreRegistrationReject): Promise<RejectOutcome> {
  try {
    const res = await apiRejectPreRegistration(id, body)
    if (res.status === 200) return { kind: 'done' }
    return { kind: 'failed', error: new Error('The pre-registration was not rejected') }
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 403) return { kind: 'denied' }
      if (error.status === 404 || error.status === 409) return { kind: 'gone' }
    }
    return { kind: 'failed', error }
  }
}

export function nameOf(p: PreRegistration): string {
  const n = p.details?.name
  return n ? [...(n.given ?? []), n.family].filter(Boolean).join(' ') : 'Name not shown'
}

/** "YYYY-MM-DD" as a U.S. date, "MM/DD/YYYY". */
export function usDate(isoDate: string | undefined): string {
  const m = isoDate ? /^(\d{4})-(\d{2})-(\d{2})/.exec(String(isoDate)) : null
  return m ? `${m[2]}/${m[3]}/${m[1]}` : '—'
}
