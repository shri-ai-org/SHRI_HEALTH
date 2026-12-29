// SHRI_HEALTH data layer for the patient record: past consultation notes and the patient's
// appointments, read once through Suspense; and `useProblemsFor`, the encounter's diagnoses
// (GET /encounters/{id}), read once through Suspense, then from the store.
import type { Patient } from '@/data/kit'
import { pastNotesFor as mockPastNotesFor, type PastNote } from '@/data/record'
import type { AddedProblem } from '@/store/clinical'

import { type RecordSection } from '../src/shri/logic/record'
import { appointmentsOf as mockAppointmentsOf, isActive, nextOf as mockNextOf, type ShriAppointment, type ShriStatus } from '../src/shri/logic/schedule'

import { useClinical } from './clinical'
import { encounterOfToday } from './opd'
import { clinicDate, clinicNow } from './format'
import { read, warm } from './resource'
import { consultationPageOn, workspacePath } from './visitWorkspace'
import { getNote, listEncounterNotes, listNoteVersions, listPatientEncounters } from '../../src/api/generated/endpoints/encounters/encounters'
import { listAppointments } from '../../src/api/generated/endpoints/scheduling/scheduling'
import type { AppointmentSummary, NoteStatus } from '../../src/api/generated/model'

const NONE: AddedProblem[] = []

/** The encounter's diagnoses (the screen passed the patient; diagnoses belong to the visit). */
export function useProblemsFor(encounterId: string): AddedProblem[] {
  read(`diagnoses:${encounterId}`, () => useClinical.getState().loadDiagnoses(encounterId))
  return useClinical((s) => s.diagnoses[encounterId]) ?? NONE
}

/**
 * The record's address with the patient's opaque ID. The mock's recordPath put the UHID in the
 * URL; with real data that is the MRN, which D13 keeps out of every URL.
 * TODO: the record screens are not connected yet, so these open their "not found" state.
 */
export function recordPath(p: Pick<Patient, 'id'>, section: RecordSection): string {
  return section === 'record' ? `/patient/${p.id}` : `/patient/${p.id}/${section}`
}

/** "Start consultation": the patient's visit today, from the status board: the Stage 2 visit
 *  page when it is on (consultationPageOn), otherwise the visit's note. */
export function consultPath(p: Pick<Patient, 'id'>, pageOn: boolean = consultationPageOn()): string | undefined {
  const encounterId = encounterOfToday(p.id)
  if (!encounterId) return undefined
  return pageOn ? workspacePath(encounterId) : `/encounter/${encounterId}/note`
}

// ---- Past consultation notes -----------------------------------------------------------------
// `pastNotesFor` (src/data/record.ts) over the patient's encounters (GET /patients/{id}/encounters),
// each one's notes (GET /encounters/{id}/notes) and every signed one in full (GET /notes/{id}).
// Field mapping, PastNote ⇐ Note: at ⇐ signedAt; by ⇐ signedBy (or author); kind ⇐ Consultation;
// setting ⇐ the encounter's type; subjective, objective, assessment, plan ⇐ the sections whose
// LOINC codes are 61150-9, 61149-1, 51848-0 and 18776-5. Drafts and entered-in-error notes are left out.

const SOAP: Record<string, 'subjective' | 'objective' | 'assessment' | 'plan'> = {
  '61150-9': 'subjective',
  '61149-1': 'objective',
  '51848-0': 'assessment',
  '18776-5': 'plan',
}
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

const NOTES_AT_ONCE = 6

/** `work` over every item, at most `size` at a time; the results keep the items' order. */
async function inParallel<T, R>(items: readonly T[], size: number, work: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = []
  let next = 0
  const run = async () => {
    while (next < items.length) {
      const i = next++
      results[i] = await work(items[i]!)
    }
  }
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, run))
  return results
}

async function loadPastNotes(patientId: string): Promise<PastNote[]> {
  const encounters = await listPatientEncounters(patientId, { limit: 50 })
  const items = encounters.status === 200 ? encounters.data.items : []
  // Several visits at a time: one after another, a chart with nine visits took 14 seconds to open over
  // the internet (dep, 29 Dec). Six is what a browser opens to one server anyway.
  const byVisit = await inParallel(items, NOTES_AT_ONCE, async (enc) => {
    const notes: PastNote[] = []
    const list = await listEncounterNotes(enc.id, { limit: 50 })
    const signed = list.status === 200 ? list.data.items.filter((n) => n.status === 'final' || n.status === 'amended') : []
    for (const summary of signed) {
      const full = await getNote(summary.id)
      if (full.status !== 200) continue
      const n = full.data
      const text = { subjective: '', objective: '', assessment: '', plan: '' }
      for (const s of n.sections) if (SOAP[s.code]) text[SOAP[s.code]] = s.text
      notes.push({
        id: n.id,
        patientId,
        at: clinicDate(n.signedAt ?? n.updatedAt),
        by: (n.signedBy ?? n.author).displayName,
        kind: 'Consultation',
        setting: enc.types?.[0]?.text ?? enc.types?.[0]?.codings?.[0]?.display ?? n.title,
        ...text,
      })
    }
    return notes
  })
  return byVisit.flat().sort((a, b) => b.at.getTime() - a.at.getTime())
}

/** A patient's signed notes, newest first: the API's for an API patient, the mock's otherwise. */
export function pastNotesFor(patientId: string): PastNote[] {
  if (!UUID_RE.test(patientId)) return mockPastNotesFor(patientId)
  return read(`pastnotes:${patientId}`, () => loadPastNotes(patientId))
}

/** Start the notes of a chart that has just opened; its tabs count them, so the page waits for them. */
export function warmPastNotes(patientId: string): void {
  if (UUID_RE.test(patientId)) warm(`pastnotes:${patientId}`, () => loadPastNotes(patientId))
}

// ---- The patient's open visit ----------------------------------------------------------------
// For the chart's visit line when today's board has no row for the patient: an unscheduled visit
// (POST /encounters, D16) or one opened on another day is not on the appointment board, so the
// chart read "No open visit" while the visit page had the patient in consultation (Vimal's audit,
// #85 8017699378). GET /patients/{id}/encounters, newest first: the first arrived, triaged or
// in-progress one. 'unknown' when the server didn't answer (the card says so, never "No open visit").
export type OpenVisit = { status: 'arrived' | 'triaged' | 'in-progress'; startedAt: Date } | null | 'unknown'

const OPEN = new Set(['arrived', 'triaged', 'in-progress'])

async function loadOpenVisit(patientId: string): Promise<OpenVisit> {
  try {
    const res = await listPatientEncounters(patientId, { limit: 10 })
    if (res.status !== 200) return 'unknown'
    const e = res.data.items.find((i) => OPEN.has(i.status))
    return e ? { status: e.status as 'arrived' | 'triaged' | 'in-progress', startedAt: clinicDate(e.startedAt) } : null
  } catch {
    return 'unknown'
  }
}

export function openVisitOf(patientId: string): OpenVisit {
  if (!UUID_RE.test(patientId)) return null
  return read(`openvisit:${patientId}`, () => loadOpenVisit(patientId))
}

// ---- A signed note's version history ---------------------------------------------------------
// Every saved version of a note, newest first (GET /notes/{noteId}/versions, listNoteVersions; D8:
// signing keeps every version in _history). Field mapping, NoteVersionRow ⇐ NoteVersion:
// version ⇐ versionId; at ⇐ recordedAt; by ⇐ recordedBy (absent for a system save); status ⇐ status.
// Real API notes only: a mock note has no history.

export interface NoteVersionRow {
  version: number
  at: Date
  by: string | null
  status: string
}

export type NoteVersions = { ok: true; rows: NoteVersionRow[] } | { ok: false }

const VERSION_STATUS: Record<NoteStatus, string> = {
  preliminary: 'Draft',
  final: 'Signed',
  amended: 'Amended',
  'entered-in-error': 'Entered in error',
}

export async function loadNoteVersions(noteId: string): Promise<NoteVersions> {
  try {
    const res = await listNoteVersions(noteId, { limit: 100 })
    if (res.status !== 200) return { ok: false }
    return {
      ok: true,
      rows: res.data.items.map((v) => ({
        version: v.versionId,
        at: clinicDate(v.recordedAt),
        by: v.recordedBy?.displayName ?? null,
        status: VERSION_STATUS[v.status] ?? v.status,
      })),
    }
  } catch {
    return { ok: false }
  }
}

/** A note's saved versions, newest first; `{ ok: false }` when they can't be read. Suspends while loading. */
export function noteVersionsFor(noteId: string): NoteVersions {
  if (!UUID_RE.test(noteId)) return { ok: true, rows: [] }
  return read(`noteversions:${noteId}`, () => loadNoteVersions(noteId))
}

// ---- A patient's appointments ----------------------------------------------------------------
// `appointmentsOf` and `nextOf` (src/shri/logic/schedule.ts) for an API patient: their bookings about
// three months back and three ahead (GET /appointments?patientId=…, 31-day windows, D62). Field mapping, ShriAppointment
// ⇐ AppointmentSummary: at ⇐ startAt; kind ⇐ Teleconsult for a telehealth type, Follow-up for a
// follow-up type, else Review; status ⇐ booked or arrived → Booked (Today on today's date, Not checked in on a day that has passed),
// checked-in → Today, fulfilled → Completed, noshow → Missed, cancelled → Cancelled; clinic ⇐ the
// appointment type's name; with ⇐ the provider; purpose ⇐ the reason for the visit, else the type.
// "What to bring" (prepare) and the room have no place in the summary.

/** A Date's own calendar day (a clinic-time Date gives the clinic's day). */
const ISO_DAY = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function statusOf(a: AppointmentSummary): ShriStatus {
  const day = ISO_DAY(clinicDate(a.startAt))
  const today = ISO_DAY(clinicNow())
  if (a.status === 'fulfilled') return 'Completed'
  if (a.status === 'noshow') return 'Missed'
  if (a.status === 'cancelled') return 'Cancelled'
  if (a.status === 'checked-in') return 'Today'
  // A day that has passed with the visit still booked: nobody recorded a no-show, only that there was no check-in (Vimal), so it is past,
  // not "Also booked" (live test 28 Dec: Dec 24–26 were listed as booked).
  if (day < today) return 'Not checked in'
  return day === today ? 'Today' : 'Booked'
}

function fromAppointment(a: AppointmentSummary): ShriAppointment {
  const type = a.appointmentType.name
  return {
    id: a.id,
    patientId: a.patient.id,
    at: clinicDate(a.startAt),
    kind: /tele/i.test(type) ? 'Teleconsult' : /follow/i.test(type) ? 'Follow-up' : 'Review',
    status: statusOf(a),
    clinic: type,
    with: a.provider.displayName,
    purpose: a.reasonForVisit ?? type,
  }
}

async function loadAppointmentsOf(patientId: string): Promise<ShriAppointment[]> {
  // A range is at most 31 days (D62): six windows, about three months back and three ahead.
  const start = clinicNow()
  start.setDate(start.getDate() - 93)
  const windows = Array.from({ length: 6 }, (_, i) => {
    const from = new Date(start)
    from.setDate(from.getDate() + i * 31)
    const to = new Date(from)
    to.setDate(to.getDate() + 30)
    return { from: ISO_DAY(from), to: ISO_DAY(to) }
  })
  const pages = await Promise.all(
    windows.map(async ({ from, to }) => {
      const items: AppointmentSummary[] = []
      let cursor: string | undefined
      do {
        const res = await listAppointments({ patientId, dateFrom: from, dateTo: to, limit: 100, ...(cursor ? { cursor } : {}) })
        if (res.status !== 200) break
        items.push(...res.data.items)
        cursor = res.data.nextCursor
      } while (cursor && items.length < 300)
      return items
    }),
  )
  return pages.flat().map(fromAppointment).sort((x, y) => x.at.getTime() - y.at.getTime())
}

/** Oldest first: the API's bookings for an API patient, the book's otherwise. */
export function appointmentsOf(book: ShriAppointment[], patientId: string): ShriAppointment[] {
  if (!UUID_RE.test(patientId)) return mockAppointmentsOf(book, patientId)
  return read(`appointments:${patientId}`, () => loadAppointmentsOf(patientId))
}

/** The next thing the patient is booked for: today's first, then the future. */
export function nextOf(book: ShriAppointment[], patientId: string): ShriAppointment | undefined {
  if (!UUID_RE.test(patientId)) return mockNextOf(book, patientId)
  const start = clinicNow()
  start.setHours(0, 0, 0, 0)
  return appointmentsOf(book, patientId).find((a) => isActive(a) && a.at.getTime() >= start.getTime())
}
