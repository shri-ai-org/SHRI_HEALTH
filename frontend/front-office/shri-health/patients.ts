// Patients on the SHRI_HEALTH API: search, registration and the patient's record (#78).
//
// The screens keep reading the store through selectors (domain/store.ts's DEV NOTE): every patient
// the API returns is reconciled into `state.patients` under its API id, and the screens show it
// like any other. Only what the API returns is held, so there is no browsable list of every
// patient (SHRI_HEALTH D65): a patient appears once searched, registered or opened.
//
// Field mapping, Care Entry ⇄ contract:
//   patientId      ⇄ id (opaque UUID; the only patient key that goes in a URL, D13)
//   uhid           ⇐ mrn (issued by the server, never typed: D41)
//   name           ⇐ name.given + name.family;  first and last name ⇒ name.given[0], name.family
//   age            ⇐ birthDate (computed);       date of birth ⇒ birthDate (required, D44)
//   sex            ⇄ gender (Male/Female/Other ⇄ male/female/other; unknown shows as Other)
//   mobile         ⇄ phones[0] (10-digit US number ⇄ E.164 +1…, shown as (617) 555-0188; a search result has only phoneLast4)
//   email          ⇐ emails[0].address
//   address        ⇐ address (lines, city, state, postal code); free text is not sent (the contract's
//                    address is structured: lines, city, two-letter state, ZIP)
//   abhaId         ⇐ never (the contract has no ABHA; India market codes are SHRI_HEALTH D26)
import {
  getPatient as apiGetPatient,
  getPatientSummaries as apiGetPatientSummaries,
  registerPatient as apiRegisterPatient,
  searchPatients as apiSearchPatients,
  updatePatient as apiUpdatePatient,
} from '../../src/api/generated/endpoints/patients/patients'
import type { Patient as ApiPatient, PatientCreate, PatientPatch, PatientSearchRequestCriteria, PatientSummary } from '../../src/api/generated/model'
import { ApiError, etagOf } from '../../src/api/client'
import { newIdempotencyKey, problemMessage } from './client'

/**
 * Why a details edit wasn't saved, in words the desk can act on (Vimal's review, 8 Dec): a 412 means
 * someone else changed the record first, so the desk reloads to see it; 403 is a restricted chart;
 * 404 a record that is gone. Anything else keeps the API's own message.
 */
export function detailsSaveProblem(err: unknown): { text: string; reload: boolean } {
  if (err instanceof ApiError) {
    if (err.status === 412) return { text: 'Someone else changed this patient’s details while you were editing. Reload to see the latest, then make your change again.', reload: true }
    if (err.status === 403) return { text: 'Restricted chart: ask the care team to change these details.', reload: false }
    if (err.status === 404) return { text: 'This patient record wasn’t found. It may have been merged or marked as entered in error; search for the patient again.', reload: false }
  }
  return { text: problemMessage(err), reload: false }
}
import { setState } from '../src/domain/store'
import { formatMobile } from '../src/utils/phone'
import { phoneDigits, phoneE164 } from '../../src/lib/usInputFormat'
import type { Patient, Sex } from '../src/types/patient'

const SEX_FROM_GENDER: Record<string, Sex> = { male: 'Male', female: 'Female', other: 'Other', unknown: 'Other' }
const GENDER_FROM_SEX: Record<Sex, 'male' | 'female' | 'other'> = { Male: 'male', Female: 'female', Other: 'other' }

function displayName(name: { family: string; given?: string[] }): string {
  return [...(name.given ?? []), name.family].filter(Boolean).join(' ')
}

/** Whole years on `today` (local date), or null without a birth date. */
export function ageOn(birthDate: string | null | undefined, today: Date = new Date()): number | null {
  if (!birthDate) return null
  const [y, m, d] = birthDate.split('-').map(Number)
  if (!y || !m || !d) return null
  let age = today.getFullYear() - y
  if (today.getMonth() + 1 < m || (today.getMonth() + 1 === m && today.getDate() < d)) age -= 1
  return age
}

/** A phone as the contract stores it (E.164): +1 and the 10 digits, or a foreign number whole (shared rule, src/lib/usInputFormat). */
export function toE164(mobile: string): string {
  return phoneE164(mobile) ?? `+1${phoneDigits(mobile).replace(/\D/g, '').slice(-10)}`
}

function fromE164(number: string | undefined): string {
  if (!number) return ''
  // A US number reads as (617) 555-0188 (display only; the contract keeps E.164).
  const us = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(number)
  if (us) return `(${us[1]}) ${us[2]}-${us[3]}`
  return number.startsWith('+91') ? formatMobile(number) : number
}

function base(id: string, mrn: string, name: { family: string; given?: string[] }, birthDate: string | null | undefined, gender: string | null | undefined): Patient {
  return {
    patientId: id,
    uhid: mrn,
    name: displayName(name),
    nameNative: null,
    age: ageOn(birthDate),
    sex: SEX_FROM_GENDER[gender ?? ''] ?? 'Other',
    mobile: '',
    email: null,
    address: null,
    abhaId: null,
    registrationStatus: 'Registered',
    createdAt: Date.now(),
  }
}

/** A search result: the minimum-necessary summary, so the mobile is its last four digits only. It has
 *  no registration time, so it is never shown as registered today. */
export function fromSummary(s: PatientSummary): Patient {
  return { ...base(s.id, s.mrn, s.name, s.birthDate, s.gender), mobile: s.phoneLast4 ? `•••• ${s.phoneLast4}` : '', createdAt: 0 }
}

/** The full record (`GET /patients/{id}`, `POST /patients`). */
export function fromPatient(p: ApiPatient): Patient {
  const address = p.address ? [...p.address.lines, p.address.city, `${p.address.state} ${p.address.postalCode}`].filter(Boolean).join(', ') : null
  return {
    ...base(p.id, p.mrn, p.name, p.birthDate, p.gender),
    mobile: fromE164(p.phones?.[0]?.number),
    email: p.emails?.[0]?.address ?? null,
    address,
    createdAt: p.createdAt ? Date.parse(p.createdAt) : Date.now(),
  }
}

/** Puts API patients into the store, replacing older copies with the same id. A full record is never
 *  overwritten by a summary (which has only the last four digits of the mobile). */
function reconcile(incoming: Patient[], full: boolean): void {
  if (incoming.length === 0) return
  setState((state) => {
    const byId = new Map(state.patients.map((p) => [p.patientId, p]))
    for (const patient of incoming) {
      const existing = byId.get(patient.patientId)
      if (existing && !full) byId.set(patient.patientId, { ...patient, mobile: existing.mobile || patient.mobile, email: existing.email, address: existing.address, createdAt: existing.createdAt })
      else byId.set(patient.patientId, patient)
    }
    return { ...state, patients: [...byId.values()] }
  })
}

// ---- Search ----------------------------------------------------------------------------------

export type SearchPlan = { criteria: PatientSearchRequestCriteria } | { needMore: string }

/** A date of birth typed in the search box: M/D/YYYY, MM-DD-YYYY or MMDDYYYY, as yyyy-mm-dd. */
function typedBirthDate(word: string, today: string): string | undefined {
  const m = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(word) ?? /^(\d{2})(\d{2})(\d{4})$/.exec(word)
  if (!m) return undefined
  const [month, day, year] = [Number(m[1]), Number(m[2]), Number(m[3])]
  const d = new Date(Date.UTC(year, month - 1, day))
  if (year < 1900 || d.getUTCFullYear() !== year || d.getUTCMonth() !== month - 1 || d.getUTCDate() !== day) return undefined
  const iso = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
  return iso <= today ? iso : undefined
}

/**
 * What the app bar's one search box asks the API. A full 10-digit phone is an exact phone search;
 * anything else is what was typed (`query`, D117), from the first letter: every word matches the
 * start of a first, last, preferred or previous name, or of the MRN. A date of birth typed with a
 * name narrows that name to the date (bug 4); it goes in the request body, never a URL (D13). A
 * date of birth on its own is not a search the API allows (API_STANDARDS §14.3), so it asks for a
 * name too.
 */
export function planSearch(query: string, today: string = new Date().toISOString().slice(0, 10)): SearchPlan {
  const q = query.trim()
  if (!q) return { needMore: 'Type a name, an MRN or a 10-digit mobile.' }
  const digits = q.replace(/\D/g, '')
  if (digits.length >= 10 && /^[+\d\s()-]+$/.test(q)) return { criteria: { phone: toE164(q) } }
  const words = q.split(/\s+/)
  const at = words.findIndex((word) => typedBirthDate(word, today) !== undefined)
  if (at >= 0) {
    const birthDate = typedBirthDate(words[at]!, today)!
    const rest = words.filter((_, i) => i !== at).join(' ')
    if (!rest) return { needMore: 'Add the last name to search by date of birth, for example Thompson 04/12/1988.' }
    return { criteria: { query: rest, birthDate } }
  }
  return { criteria: { query: q } }
}

export async function searchPatientsOnServer(criteria: PatientSearchRequestCriteria, signal?: AbortSignal): Promise<Patient[]> {
  const res = await apiSearchPatients({ criteria, limit: 10 }, signal ? { signal } : undefined)
  const found = res.status === 200 ? res.data.items.map(fromSummary) : []
  reconcile(found, false)
  return found
}

// ---- Registration ----------------------------------------------------------------------------

export interface RegisterOnServerInput {
  firstName: string
  lastName: string
  birthDate: string
  sex: Sex
  mobile: string
  /** Register although the server found a possible duplicate (`409 possible-duplicate`), with the reason. */
  overrideReason?: string
}

export function toPatientCreate(input: RegisterOnServerInput): PatientCreate {
  const body: PatientCreate = {
    name: { family: input.lastName.trim(), given: [input.firstName.trim()] },
    birthDate: input.birthDate,
    gender: GENDER_FROM_SEX[input.sex],
    phones: [{ number: toE164(input.mobile), use: 'mobile' }],
  }
  if (input.overrideReason) {
    body.duplicateCheck = 'override'
    body.duplicateOverrideReason = input.overrideReason
  }
  return body
}

/**
 * Registers the patient on the server; the server issues the MRN (shown as the UHID). `key` is the
 * Idempotency-Key for this one attempt: reuse it only to retry the very same request.
 */
export async function registerPatientOnServer(input: RegisterOnServerInput, key: string = newIdempotencyKey()): Promise<Patient> {
  const res = await apiRegisterPatient(toPatientCreate(input), { 'Idempotency-Key': key })
  if (res.status !== 201) throw new Error('Registration did not complete')
  const patient = fromPatient(res.data)
  reconcile([patient], true)
  return patient
}

/** The patients a `409 possible-duplicate` names (`candidateIds`), as summaries (D54), in the store too. */
export async function loadCandidates(ids: string[]): Promise<Patient[]> {
  if (ids.length === 0) return []
  const res = await apiGetPatientSummaries({ patientIds: ids.slice(0, 50) })
  const found = res.status === 200 ? res.data.items.map(fromSummary) : []
  reconcile(found, false)
  return found
}

// ---- The patient's record --------------------------------------------------------------------

/** Reads the patient by API id and puts the full record in the store. */
export async function loadPatient(patientId: string): Promise<Patient> {
  const res = await apiGetPatient(patientId)
  if (res.status !== 200) throw new Error('The patient could not be read')
  const patient = fromPatient(res.data)
  reconcile([patient], true)
  return patient
}

export interface DemographicsChange {
  name?: string
  sex?: Sex
  mobile?: string
  email?: string | null
}

/**
 * The profile's "Edit details" on the server: PATCH /patients/{id} with the record's ETag as
 * If-Match (read just before, so a change made elsewhere is never overwritten silently: a 412
 * means read again). Only what changed is sent. The full name splits at its last space into given
 * names and the family name; the mobile replaces the record's mobile phone and keeps any others;
 * the email replaces the first. Age and address are read-only here: the U.S. record keeps the date
 * of birth (D44) and a structured address, which registration edits.
 */
export async function updatePatientOnServer(patientId: string, change: DemographicsChange): Promise<Patient> {
  const current = await apiGetPatient(patientId)
  if (current.status !== 200) throw new Error('The patient could not be read')
  const etag = etagOf(current) ?? ''
  const p = current.data
  const patch: PatientPatch = {}
  if (change.name !== undefined) {
    const words = change.name.trim().split(/\s+/)
    const family = words.pop() ?? ''
    patch.name = { ...p.name, family, given: words.length ? words : undefined }
  }
  if (change.sex !== undefined) patch.gender = GENDER_FROM_SEX[change.sex]
  if (change.mobile !== undefined) {
    const others = (p.phones ?? []).filter((ph) => ph.use !== 'mobile')
    patch.phones = [{ number: toE164(change.mobile), use: 'mobile' }, ...others]
  }
  if (change.email !== undefined) {
    const rest = (p.emails ?? []).slice(1)
    patch.emails = change.email ? [{ ...(p.emails?.[0] ?? {}), address: change.email.trim() }, ...rest] : rest
  }
  const res = await apiUpdatePatient(patientId, patch, { 'If-Match': etag })
  if (res.status !== 200) throw new Error('The details were not saved')
  const patient = fromPatient(res.data)
  reconcile([patient], true)
  return patient
}

/** API patient ids are UUIDs; Care Entry's seed patients use their UHID. */
export function isApiPatientId(id: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)
}
