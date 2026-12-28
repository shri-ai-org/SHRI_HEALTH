// W4 (#635): the patient's previous notes in the visit workspace's chart column, from
// `listPatientNotes` (newest first, without their text). Behind VITE_FEATURE_PREVIOUS_NOTES (off by
// default). The list is read once and filtered here by kind, author and visit, so a filter answers
// at once; notes entered in error stay out, as the server leaves them out unless asked. A note's
// text is read with `getNote` only when it is opened.

import { getNote, listPatientNotes } from '../../src/api/generated/endpoints/encounters/encounters'
import type { Note, NoteKind, PatientNote } from '../../src/api/generated/model'
import { forget, read } from './resource'
import { allPages, type ReadList } from './results'

const PAGE = 100

/** The previous-notes list is off unless the build sets VITE_FEATURE_PREVIOUS_NOTES=on. */
export function previousNotesOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_PREVIOUS_NOTES === 'on'
}

/** The filter's words for each kind, in the contract's order. */
export const KIND_LABELS: Record<NoteKind, string> = {
  progress: 'Progress',
  'history-and-physical': 'History and physical',
  procedure: 'Procedure',
  discharge: 'Discharge',
  nursing: 'Nursing',
  outside: 'Outside records',
}

export interface NoteFilter {
  kind?: NoteKind
  authorId?: string
  /** Only this visit's notes (the visit open in the workspace). */
  encounterId?: string
}

export const noFilter = (f: NoteFilter) => !f.kind && !f.authorId && !f.encounterId

export function filterNotes(notes: PatientNote[], f: NoteFilter): PatientNote[] {
  return notes.filter(
    (n) => (!f.kind || n.kind === f.kind) && (!f.authorId || n.author?.id === f.authorId) && (!f.encounterId || n.encounterId === f.encounterId),
  )
}

/** The kinds present in the list, in the contract's order: a filter never offers an empty kind. */
export function kindsOf(notes: PatientNote[]): NoteKind[] {
  const present = new Set(notes.map((n) => n.kind))
  return (Object.keys(KIND_LABELS) as NoteKind[]).filter((k) => present.has(k))
}

/** Each author once, by name. */
export function authorsOf(notes: PatientNote[]): { id: string; name: string }[] {
  const byId = new Map<string, string>()
  for (const n of notes) if (n.author) byId.set(n.author.id, n.author.displayName)
  return [...byId].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, 'en-US'))
}

/** The visit's day (a date without a time, so no zone shift), or the note's last change. */
export function noteDay(n: PatientNote): Date | string {
  if (n.encounterDate) {
    const [y, m, d] = n.encounterDate.split('-').map(Number)
    return new Date(y, m - 1, d)
  }
  return n.signedAt ?? n.updatedAt
}

/** The status words a row shows; a final note shows none. */
export function statusWord(n: PatientNote): string | undefined {
  if (n.status === 'preliminary') return 'Draft'
  if (n.status === 'amended') return 'Amended'
  if (n.cosignStatus === 'pending') return 'Awaiting co-signature'
  return undefined
}

const listKey = (patientId: string) => `patient-notes:${patientId}`
const noteKey = (noteId: string) => `note:${noteId}`

/** The patient's notes, newest first (suspends until read). */
export function usePatientNotes(patientId: string): ReadList<PatientNote> {
  return read(listKey(patientId), () =>
    allPages((cursor) => listPatientNotes(patientId, { limit: PAGE, ...(cursor ? { cursor } : {}) }), (n: PatientNote) => n, 'notes'),
  )
}

/** One note with its sections (suspends until read). */
export function useNoteText(noteId: string): Note {
  return read(noteKey(noteId), async () => {
    const res = await getNote(noteId)
    if (res.status !== 200) throw new Error('The note could not be read')
    return res.data as Note
  })
}

export function refreshPatientNotes(patientId: string): void {
  forget(listKey(patientId))
}

export function refreshNote(noteId: string): void {
  forget(noteKey(noteId))
}
