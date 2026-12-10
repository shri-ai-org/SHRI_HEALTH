import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { axeViolations } from '../../src/test/axe'
import { setFacilityTimeZone } from './format'
import { TodoNotes } from '../src/shri/myday/TodoNotes'

// The To-do panel on My Day (src/shri/myday/TodoNotes.tsx; here because the portal's test list
// runs shri-health's .ts tests, not src/shri/myday's) with VITE_FEATURE_TODO_NOTES (D128): the user's own open notes from
// the API, read-only, no Delete; loading, empty, error and 403. Flag off: the browser's notes. Synthetic.
const list = vi.hoisted(() => vi.fn())
vi.mock('../../src/api/generated/endpoints/inbox/inbox', () => ({ listTodoNotes: list }))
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
  vi.unstubAllEnvs()
})

describe('TodoNotes with VITE_FEATURE_TODO_NOTES=on', () => {
  beforeEach(() => vi.stubEnv('VITE_FEATURE_TODO_NOTES', 'on'))

  it('lists the open notes, soonest due first, read-only with no Delete', async () => {
    list.mockResolvedValue({ status: 200, data: { items: NOTES } })
    await show()
    const rows = screen.getByRole('list', { name: 'To-do notes' }).querySelectorAll('li')
    expect([...rows].map((r) => r.textContent)).toEqual([
      expect.stringContaining('Sign the refill drafts'),
      expect.stringContaining('Call the lab about the A1c'),
    ])
    expect(rows[0]!.textContent).toContain('Due Dec 9, 2026 · Updated Dec 8, 2026, 10:30 AM')
    expect(screen.queryByRole('button', { name: /Delete/ })).toBeNull()
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.queryByRole('button', { name: /to-do note/ })).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('says when there are none', async () => {
    list.mockResolvedValue({ status: 200, data: { items: [] } })
    await show()
    expect(screen.getByText('No open to-do notes.')).toBeTruthy()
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

describe('TodoNotes with the flag off', () => {
  it('keeps the browser’s notes and never calls the API', async () => {
    await show()
    expect(screen.getByRole('button', { name: 'Type a to-do note' })).toBeTruthy()
    expect(list).not.toHaveBeenCalled()
  })
})
