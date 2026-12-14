import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { axeViolations } from '../../src/test/axe'
import { NOTICE } from '../src/shri/logic/speech'
import { setFacilityTimeZone } from './format'
import { TodoNotes } from '../src/shri/myday/TodoNotes'

// The To-do panel on My Day (src/shri/myday/TodoNotes.tsx; here because the portal's test list
// runs shri-health's .ts tests, not src/shri/myday's) with VITE_FEATURE_TODO_NOTES (D128): the user's own open notes from
// the API, no Delete; loading, empty, error and 403; adding (typed or dictated) and ticking done, by role. Flag off: the browser's notes. Synthetic.
const list = vi.hoisted(() => vi.fn())
const create = vi.hoisted(() => vi.fn())
const update = vi.hoisted(() => vi.fn())
vi.mock('../../src/api/generated/endpoints/inbox/inbox', () => ({ listTodoNotes: list, createTodoNote: create, updateTodoNote: update }))
// The role's permissions (GET /me); every one held unless a test takes some away.
const held = vi.hoisted(() => ({ perms: new Set(['todo-notes:read', 'todo-notes:create', 'todo-notes:update']) }))
vi.mock('./opd', async (actual) => ({ ...(await actual<object>()), hasPermission: (p: string) => held.perms.has(p) }))
vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))
// My Day's own data (the flag-off path's browser notes) needs the session; none here.
vi.mock('../src/shri/myday/useMyDay', () => ({ useMyDay: () => ({ todos: [] }) }))

const NOTES = [
  { id: 'n1', text: 'Call the lab about the A1c', done: false, createdAt: '2026-12-01T17:00:00Z', updatedAt: '2026-12-08T17:05:00Z', version: 1 },
  { id: 'n2', text: 'Sign the refill drafts', dueDate: '2026-12-09', done: false, createdAt: '2026-12-02T17:00:00Z', updatedAt: '2026-12-08T18:30:00Z', version: 2 },
]
const denied = () => new ApiError({ type: 'about:blank', title: 'x', status: 403, code: 'permission-denied' } as never, new Headers())

async function show() {
  await act(async () => {
    render(createElement(TodoNotes))
  })
}

// The notes' due dates are fixed, so "today" is too: without it the labels change with the
// calendar ("Due today" on 9 Dec).
beforeEach(() => {
  setFacilityTimeZone('America/Los_Angeles')
  vi.useFakeTimers({ toFake: ['Date'], now: Date.parse('2026-12-03T17:00:00Z') })
})
afterEach(() => {
  vi.useRealTimers()
  cleanup()
  list.mockReset()
  create.mockReset()
  update.mockReset()
  held.perms = new Set(['todo-notes:read', 'todo-notes:create', 'todo-notes:update'])
  vi.unstubAllEnvs()
})

describe('TodoNotes with VITE_FEATURE_TODO_NOTES=on', () => {
  beforeEach(() => vi.stubEnv('VITE_FEATURE_TODO_NOTES', 'on'))

  it('lists the open notes, soonest due first, with no Delete', async () => {
    list.mockResolvedValue({ status: 200, data: { items: NOTES } })
    await show()
    const rows = screen.getByRole('list', { name: 'To-do notes' }).querySelectorAll('li')
    expect([...rows].map((r) => r.textContent)).toEqual([
      expect.stringContaining('Sign the refill drafts'),
      expect.stringContaining('Call the lab about the A1c'),
    ])
    expect(rows[0]!.textContent).toContain('Due Dec 9, 2026 · Updated Dec 8, 2026, 10:30 AM')
    expect(screen.queryByRole('button', { name: /Delete/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Add to-do' })).toBeTruthy()
    expect(screen.getAllByRole('checkbox')).toHaveLength(2)
    expect(await axeViolations()).toEqual([])
  })

  it('says when there are none', async () => {
    list.mockResolvedValue({ status: 200, data: { items: [] } })
    await show()
    expect(screen.getByText('No open to-do notes. Use + to add one.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Add to-do' })).toBeTruthy()
  })

  it('shows loading, then an error with Try again, never sample notes', async () => {
    let fail!: (e: unknown) => void
    list.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)))
    await show()
    expect(screen.getByRole('status').textContent).toBe('Loading your to-do notes…')
    await act(async () => fail(new TypeError('Failed to fetch')))
    expect(screen.getByRole('alert').textContent).toContain('Couldn’t load your to-do notes.')
    expect(screen.queryByRole('list')).toBeNull()
    list.mockResolvedValueOnce({ status: 200, data: { items: NOTES } })
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Try again' })))
    expect(list).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('list', { name: 'To-do notes' })).toBeTruthy()
  })

  it('hides the panel on a 403', async () => {
    list.mockRejectedValue(denied())
    await show()
    expect(screen.queryByRole('heading', { name: 'To-do' })).toBeNull()
  })
})

describe('Adding and ticking to-do notes (VITE_FEATURE_TODO_NOTES=on)', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_FEATURE_TODO_NOTES', 'on')
    list.mockResolvedValue({ status: 200, data: { items: NOTES } })
  })
  const box = () => screen.getByRole('textbox', { name: 'New to-do' }) as HTMLInputElement
  const NEW = { id: 'n3', text: 'Order the knee X-ray', done: false, createdAt: '2026-12-03T17:00:00Z', updatedAt: '2026-12-03T17:00:00Z', version: 'W/"1"' }

  async function openRow() {
    await show()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Add to-do' })))
  }

  it('+ opens one row with the focus in the box; Enter saves and the note goes on top', async () => {
    await openRow()
    expect(document.activeElement).toBe(box())
    expect(screen.queryByRole('button', { name: 'Add to-do' })).toBeNull()
    create.mockResolvedValue({ status: 201, data: NEW })
    fireEvent.change(box(), { target: { value: '  Order the knee X-ray ' } })
    await act(async () => fireEvent.submit(box().form!))
    expect(create).toHaveBeenCalledWith({ text: 'Order the knee X-ray' }, { 'Idempotency-Key': expect.any(String) })
    const rows = screen.getByRole('list', { name: 'To-do notes' }).querySelectorAll('li')
    expect(rows[0]!.textContent).toContain('Order the knee X-ray')
    expect(screen.queryByRole('textbox', { name: 'New to-do' })).toBeNull()
    expect(screen.getByText('To-do added.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('Cancel and Escape close the row without saving', async () => {
    await openRow()
    fireEvent.change(box(), { target: { value: 'Not this one' } })
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Cancel' })))
    expect(screen.queryByRole('textbox', { name: 'New to-do' })).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Add to-do' }))
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Add to-do' })))
    await act(async () => fireEvent.keyDown(box(), { key: 'Escape' }))
    expect(screen.queryByRole('textbox', { name: 'New to-do' })).toBeNull()
    expect(create).not.toHaveBeenCalled()
  })

  it('does not save empty words, and says so', async () => {
    await openRow()
    fireEvent.change(box(), { target: { value: '   ' } })
    await act(async () => fireEvent.submit(box().form!))
    expect(create).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toBe('Type or dictate the to-do first.')
    expect(box()).toBeTruthy()
  })

  it('keeps the words when the save fails', async () => {
    await openRow()
    create.mockRejectedValue(new TypeError('Failed to fetch'))
    fireEvent.change(box(), { target: { value: 'Call the pharmacy' } })
    await act(async () => fireEvent.submit(box().form!))
    expect(box().value).toBe('Call the pharmacy')
    expect(screen.getByText('Couldn’t save the to-do. Try again.')).toBeTruthy()
  })

  it('has no mic without VITE_FEATURE_DICTATION_FIELDS', async () => {
    await openRow()
    expect(screen.queryByRole('button', { name: /Dictate/ })).toBeNull()
  })

  it('with the flag, the mic says why where the browser can’t turn speech into text', async () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    Object.assign(window, { SpeechRecognition: undefined, webkitSpeechRecognition: undefined, isSecureContext: true })
    await openRow()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Dictate into to-do' }))
      await Promise.resolve()
    })
    expect(await screen.findByText(NOTICE.unsupported)).toBeTruthy()
    expect(create).not.toHaveBeenCalled()
  })

  it('the tick marks a note done: struck through, below the open ones', async () => {
    await show()
    update.mockResolvedValue({ status: 200, data: { ...NOTES[1], done: true, version: 'W/"3"' } })
    await act(async () => fireEvent.click(screen.getByRole('checkbox', { name: 'Mark as done: Sign the refill drafts' })))
    expect(update).toHaveBeenCalledWith('n2', { done: true }, { 'If-Match': 2 })
    const rows = screen.getByRole('list', { name: 'To-do notes' }).querySelectorAll('li')
    expect(rows[1]!.textContent).toContain('Sign the refill drafts')
    expect(rows[1]!.querySelector('.line-through')).toBeTruthy()
    expect(screen.getByRole('checkbox', { name: 'Mark as not done: Sign the refill drafts' }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByText('Marked done.')).toBeTruthy()
  })

  it('a role without the permissions sees no +, no mic and no tick', async () => {
    held.perms = new Set(['todo-notes:read'])
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    await show()
    expect(screen.getByRole('list', { name: 'To-do notes' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Add to-do' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Dictate/ })).toBeNull()
    expect(screen.queryByRole('checkbox')).toBeNull()
  })
})

describe('TodoNotes with the flag off', () => {
  it('keeps the browser’s notes and never calls the API', async () => {
    await show()
    expect(screen.getByRole('button', { name: 'Type a to-do note' })).toBeTruthy()
    expect(list).not.toHaveBeenCalled()
  })
})
