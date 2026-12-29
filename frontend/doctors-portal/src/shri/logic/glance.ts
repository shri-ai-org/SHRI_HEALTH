// SHRI_HEALTH: the record overview's "At a glance" card (src/shri/record/GlanceCard.tsx). Four reads
// that already serve the record, fetched in parallel, each row on its own: a failed read fails its
// row only, and a restricted chart (403 break-glass-required) fails the whole card, so the route's
// sealed card shows instead of part of the chart.
//   problems     ⇐ listProblems: active, recurrence or relapse, names only
//   medications  ⇐ listMedications: active only, name and directions
//   allergies    ⇐ listAllergies: substance and reaction; "No known allergies" only for the
//                  SNOMED CT 716186003 statement, "Not recorded" for an empty list
//   last visit   ⇐ listPatientEncounters: the newest finished visit, its type and clinician
// Vitals and test results have their own cards on the page. Every list is newest first from the API; one page of up to 100 is read for each.

import { ApiError } from '../../../../src/api/client'
import { listPatientEncounters } from '../../../../src/api/generated/endpoints/encounters/encounters'
import { listAllergies, listProblems } from '../../../../src/api/generated/endpoints/history/history'
import { listMedications } from '../../../../src/api/generated/endpoints/medications/medications'
import type { Allergy, CodeableConcept, EncounterSummary, Medication, Problem2 } from '../../../../src/api/generated/model'

const PAGE = 100
export const MAX_LISTED = 5
/** SNOMED CT "No known allergy" (the contract's no-known-allergies statement). */
const NO_KNOWN_ALLERGY = '716186003'
/** The recorded statement that the patient has no known allergies: good news, never shown as a warning. */
export function isNoKnownAllergy(a: Pick<Allergy, 'code'>): boolean {
  return a.code.codings?.some((c) => c.code === NO_KNOWN_ALLERGY) ?? false
}
/** On the chart and still true: not entered in error, refuted, inactive or resolved. */
const isLive = (a: Allergy) => a.verificationStatus !== 'entered-in-error' && a.verificationStatus !== 'refuted' && a.clinicalStatus !== 'inactive' && a.clinicalStatus !== 'resolved'
/** Whether the chart says today that the patient has no known allergies; a refuted or inactive statement doesn't count. */
export function saysNoKnownAllergies(items: Allergy[] | undefined): boolean {
  return (items ?? []).some((a) => isNoKnownAllergy(a) && isLive(a))
}
const ACTIVE_PROBLEM = new Set(['active', 'recurrence', 'relapse'])

export type GlanceKey = 'problems' | 'medications' | 'allergies' | 'lastVisit'
export const GLANCE_KEYS: GlanceKey[] = ['problems', 'medications', 'allergies', 'lastVisit']

export interface Listed<T> {
  items: T[]
  /** How many more there are beyond those listed. */
  more: number
}
export interface MedLine {
  name: string
  directions?: string
}
export interface AllergyLine {
  substance: string
  reaction?: string
}
export type AllergyRow = { kind: 'none-known' } | { kind: 'not-recorded' } | { kind: 'listed'; items: AllergyLine[] }
export interface LastVisit {
  at: string
  type?: string
  clinician?: string
}

export interface GlanceData {
  problems: Listed<string>
  medications: Listed<MedLine>
  allergies: AllergyRow
  lastVisit: LastVisit | null
}

export type RowState<K extends GlanceKey> = { status: 'ok'; data: GlanceData[K] } | { status: 'error' }
export type Glance = { [K in GlanceKey]: RowState<K> }

const textOf = (c: CodeableConcept, fallback: string) => c.text ?? c.codings?.[0]?.display ?? fallback
const listed = <T>(all: T[], max = MAX_LISTED): Listed<T> => ({ items: all.slice(0, max), more: Math.max(0, all.length - max) })

// ---- the rows, from their API items (newest first) ----

export function problemsRow(items: Problem2[]): Listed<string> {
  return listed(items.filter((p) => p.clinicalStatus !== undefined && ACTIVE_PROBLEM.has(p.clinicalStatus)).map((p) => textOf(p.code, 'Problem')))
}

export function medicationsRow(items: Medication[]): Listed<MedLine> {
  return listed(items.filter((m) => m.status === 'active').map((m) => ({ name: textOf(m.medication, 'Medication'), ...(m.dosageText ? { directions: m.dosageText } : {}) })))
}

export function allergiesRow(items: Allergy[]): AllergyRow {
  const live = items.filter(isLive)
  const known = live.filter((a) => !isNoKnownAllergy(a))
  if (known.length > 0) {
    return {
      kind: 'listed',
      items: known.map((a) => {
        const reaction = a.reactions?.flatMap((r) => r.manifestations.map((m) => textOf(m, ''))).filter(Boolean).join(', ')
        return { substance: textOf(a.code, 'Allergy'), ...(reaction ? { reaction } : {}) }
      }),
    }
  }
  return live.length > 0 ? { kind: 'none-known' } : { kind: 'not-recorded' }
}

export function lastVisitRow(items: EncounterSummary[]): LastVisit | null {
  const visit = items.filter((e) => e.status === 'finished').sort((a, b) => Date.parse(b.startedAt) - Date.parse(a.startedAt))[0]
  if (!visit) return null
  const type = visit.types?.[0] ? textOf(visit.types[0], '') : ''
  return { at: visit.startedAt, ...(type ? { type } : {}), ...(visit.renderingProvider ? { clinician: visit.renderingProvider.displayName } : {}) }
}

// ---- the reads ----

/** The chart is restricted: the route's sealed card shows instead of the card. */
export const isRestricted = (e: unknown) => e instanceof ApiError && e.status === 403 && e.code === 'break-glass-required'

async function itemsOf<T>(call: Promise<{ status: number; data: unknown }>): Promise<T[]> {
  const res = await call
  if (res.status !== 200) throw new Error('The read did not answer 200')
  return (res.data as { items: T[] }).items
}

/** One row's read and shape. */
export function loadRow<K extends GlanceKey>(key: K, patientId: string): Promise<GlanceData[K]> {
  const page = { limit: PAGE }
  const loaders: { [P in GlanceKey]: () => Promise<GlanceData[P]> } = {
    problems: async () => problemsRow(await itemsOf<Problem2>(listProblems(patientId, page))),
    medications: async () => medicationsRow(await itemsOf<Medication>(listMedications(patientId, page))),
    allergies: async () => allergiesRow(await itemsOf<Allergy>(listAllergies(patientId, page))),
    lastVisit: async () => lastVisitRow(await itemsOf<EncounterSummary>(listPatientEncounters(patientId, page))),
  }
  return loaders[key]()
}

/** All at once. Throws only for a restricted chart; any other failure fails its row. */
export async function loadGlance(patientId: string): Promise<Glance> {
  const settled = await Promise.allSettled(GLANCE_KEYS.map((k) => loadRow(k, patientId)))
  const restricted = settled.find((s) => s.status === 'rejected' && isRestricted(s.reason))
  if (restricted && restricted.status === 'rejected') throw restricted.reason
  return Object.fromEntries(
    GLANCE_KEYS.map((k, i) => {
      const s = settled[i]
      return [k, s.status === 'fulfilled' ? { status: 'ok', data: s.value } : { status: 'error' }]
    }),
  ) as Glance
}
