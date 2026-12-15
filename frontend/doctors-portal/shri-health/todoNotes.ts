// SHRI_HEALTH data layer: the signed-in user's own to-do notes on My Day (D128; listTodoNotes,
// GET /me/todo-notes, permission todo-notes:read). Open notes, soonest due first; a note is
// added (createTodoNote, todo-notes:create) and marked done or open again (updateTodoNote with
// the note's version as If-Match, todo-notes:update). Behind VITE_FEATURE_TODO_NOTES (off by
// default); with it off the panel keeps its in-browser notes. Generated client only; a failed
// read shows an error, never sample notes.
import { useCallback, useEffect, useState } from 'react'

import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { createTodoNote, listTodoNotes, updateTodoNote } from '../../src/api/generated/endpoints/inbox/inbox'
import type { TodoNote, TodoNoteList } from '../../src/api/generated/model'
import { clinicDate, clinicNow } from './format'

/** The server-backed panel is off unless the build sets VITE_FEATURE_TODO_NOTES=on. */
export function todoNotesOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_TODO_NOTES === 'on'
}

const PAGE = 50

export type TodoNotesState =
  | { kind: 'loading' }
  | { kind: 'ok'; notes: TodoNote[]; more: boolean }
  | { kind: 'forbidden' } // 403: the panel is hidden
  | { kind: 'error' }

/** A due date as the API sends it (YYYY-MM-DD), whatever the generated type says. */
const dueOf = (n: TodoNote): string | undefined => (n.dueDate ? String(n.dueDate).slice(0, 10) : undefined)

/** Soonest due first; notes with no due date after them, newest first. */
export function bySoonestDue(a: TodoNote, b: TodoNote): number {
  const da = dueOf(a)
  const db = dueOf(b)
  if (da !== db) return da === undefined ? 1 : db === undefined ? -1 : da.localeCompare(db)
  return b.createdAt.localeCompare(a.createdAt)
}

/** Today in the clinic's calendar (the facility's zone, D40), as YYYY-MM-DD. */
export function clinicToday(now: Date = clinicNow()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

/** "Due today", "Overdue, due Dec 7, 2026" or "Due Dec 9, 2026": a date-only value read as written. */
export function dueText(n: TodoNote, today: string = clinicToday()): string | null {
  const due = dueOf(n)
  if (!due) return null
  if (due === today) return 'Due today'
  const [y, m, d] = due.split('-').map(Number)
  const day = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(Date.UTC(y!, m! - 1, d!)))
  return due < today ? `Overdue, due ${day}` : `Due ${day}`
}

/** When the note last changed, in the clinic's time, 12-hour: "Updated Dec 8, 2026, 9:05 AM". */
export function updatedText(n: TodoNote): string {
  const at = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', hour12: true }).format(clinicDate(n.updatedAt))
  return `Updated ${at}`
}

/** The read: open notes only, sorted; a 403 hides the panel, anything else is an error. */
export async function loadTodoNotes(): Promise<TodoNotesState> {
  try {
    const res = await listTodoNotes({ done: false, limit: PAGE })
    const list = res.data as TodoNoteList
    const notes = list.items.filter((n) => !n.done).sort(bySoonestDue)
    return { kind: 'ok', notes, more: Boolean(list.nextCursor) }
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) return { kind: 'forbidden' }
    return { kind: 'error' }
  }
}

/** Adds a note with the given words (trimmed); the saved note, or null when the save failed. */
export async function addTodoNote(text: string): Promise<TodoNote | null> {
  try {
    const res = await createTodoNote({ text: text.trim() }, { 'Idempotency-Key': newIdempotencyKey() })
    return res.data as TodoNote
  } catch {
    return null
  }
}

/** Marks a note done or open again; the changed note, or null when the change failed. */
export async function setTodoNoteDone(note: TodoNote, done: boolean): Promise<TodoNote | null> {
  try {
    const res = await updateTodoNote(note.id, { done }, { 'If-Match': note.version })
    return res.data as TodoNote
  } catch {
    return null
  }
}

/** Open notes first (soonest due first), done notes below them. */
export function openFirst(notes: TodoNote[]): TodoNote[] {
  return [...notes.filter((n) => !n.done).sort(bySoonestDue), ...notes.filter((n) => n.done)]
}

/** The panel's state, a way to read again (the error's Try again), and a way to put a saved
 *  note in the list: a new one at the top of the open notes, a changed one in its place. */
export function useTodoNotes(load: () => Promise<TodoNotesState> = loadTodoNotes) {
  const [state, setState] = useState<TodoNotesState>({ kind: 'loading' })
  const reload = useCallback(() => {
    setState({ kind: 'loading' })
    let live = true
    void load().then((s) => live && setState(s))
    return () => {
      live = false
    }
  }, [load])
  useEffect(() => reload(), [reload])
  const put = useCallback((note: TodoNote) => {
    setState((s) => {
      if (s.kind !== 'ok') return s
      const known = s.notes.some((n) => n.id === note.id)
      const notes = known ? s.notes.map((n) => (n.id === note.id ? note : n)) : [note, ...s.notes]
      return { ...s, notes: known ? openFirst(notes) : notes }
    })
  }, [])
  return { state, reload, put }
}
