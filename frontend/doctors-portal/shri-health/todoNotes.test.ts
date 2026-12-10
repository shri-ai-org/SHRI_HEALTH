import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import type { TodoNote } from '../../src/api/generated/model'
import { setFacilityTimeZone } from './format'
import { bySoonestDue, clinicToday, dueText, loadTodoNotes, todoNotesOn, updatedText } from './todoNotes'

// The user's own to-do notes (D128): the flag, the order, the dates and each answer. Synthetic.
const list = vi.hoisted(() => vi.fn())
vi.mock('../../src/api/generated/endpoints/inbox/inbox', () => ({ listTodoNotes: list }))

const note = (id: string, o: Partial<TodoNote> = {}) =>
  ({ id, text: `Note ${id}`, done: false, createdAt: '2026-12-01T17:00:00Z', updatedAt: '2026-12-08T17:05:00Z', version: 1, ...o }) as TodoNote

beforeEach(() => setFacilityTimeZone('America/Los_Angeles'))
afterEach(() => list.mockReset())

describe('todoNotes', () => {
  it('is off unless VITE_FEATURE_TODO_NOTES is on', () => {
    expect(todoNotesOn({})).toBe(false)
    expect(todoNotesOn({ VITE_FEATURE_TODO_NOTES: 'on' })).toBe(true)
  })

  it('puts the soonest due first, notes with no due date last, newest first', () => {
    const notes = [note('a'), note('b', { dueDate: '2026-12-10' as never }), note('c', { dueDate: '2026-12-09' as never }), note('d', { createdAt: '2026-12-02T17:00:00Z' })]
    expect(notes.sort(bySoonestDue).map((n) => n.id)).toEqual(['c', 'b', 'd', 'a'])
  })

  it('reads a due date as written, against the clinic’s today, and times in Pacific, 12-hour', () => {
    expect(clinicToday(new Date(2026, 11, 8, 23, 30))).toBe('2026-12-08')
    expect(dueText(note('a', { dueDate: '2026-12-08' as never }), '2026-12-08')).toBe('Due today')
    expect(dueText(note('a', { dueDate: '2026-12-07' as never }), '2026-12-08')).toBe('Overdue, due Dec 7, 2026')
    expect(dueText(note('a', { dueDate: '2026-12-09' as never }), '2026-12-08')).toBe('Due Dec 9, 2026')
    expect(dueText(note('a'), '2026-12-08')).toBeNull()
    expect(updatedText(note('a'))).toBe('Updated Dec 8, 2026, 9:05 AM')
  })

  it('asks for open notes only and sorts them; says when there are more', async () => {
    list.mockResolvedValue({ status: 200, data: { items: [note('a'), note('b', { dueDate: '2026-12-09' as never })], nextCursor: 'next' } })
    const s = await loadTodoNotes()
    expect(list).toHaveBeenCalledWith({ done: false, limit: 50 })
    expect(s).toEqual({ kind: 'ok', notes: [expect.objectContaining({ id: 'b' }), expect.objectContaining({ id: 'a' })], more: true })
  })

  it('a 403 hides the panel; anything else is an error, never sample notes', async () => {
    list.mockRejectedValueOnce(new ApiError({ type: 'about:blank', title: 'x', status: 403, code: 'permission-denied' } as never, new Headers()))
    expect(await loadTodoNotes()).toEqual({ kind: 'forbidden' })
    list.mockRejectedValueOnce(new ApiError({ type: 'about:blank', title: 'x', status: 500, code: 'x' } as never, new Headers()))
    expect(await loadTodoNotes()).toEqual({ kind: 'error' })
    list.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    expect(await loadTodoNotes()).toEqual({ kind: 'error' })
  })
})
