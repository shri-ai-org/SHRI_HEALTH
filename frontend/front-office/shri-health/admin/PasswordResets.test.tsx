import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../src/api/client'
import { axeViolations } from '../../../src/test/axe'
import { setClinicTimeZone } from '../../src/domain/time'
import { sectionsFor } from './access'
import { PasswordResetsPanel } from './PasswordResetsPage'
import { connected, requestTime, showPasswordResets, type DecisionOutcome, type ListOutcome, type PasswordResetHandlers, type ResetRequestRow } from './passwordResets'

const gen = vi.hoisted(() => ({ list: vi.fn(), approve: vi.fn(), decline: vi.fn() }))
vi.mock('../../../src/api/generated/endpoints/platform/platform', async (actual) => ({
  ...(await actual<object>()),
  listPasswordResetRequests: gen.list,
  approvePasswordResetRequest: gen.approve,
  declinePasswordResetRequest: gen.decline,
}))

// Administration > Password resets (#85): the administrator approves or declines "Forgot password?"
// requests. Plain stand-ins for the handlers; fictional people only.

const STAFF: ResetRequestRow = {
  id: 'r-1',
  displayName: 'Jordan Example',
  realm: 'staff',
  askedWith: { kind: 'username', display: 'jordan.example' },
  requestedAt: '2026-11-19T23:10:00Z',
  expiresAt: '2026-11-20T23:10:00Z',
}
const PATIENT: ResetRequestRow = { id: 'r-2', displayName: 'Casey Sample', realm: 'patient', askedWith: { kind: 'mobile', display: '•••-•••-0142' }, requestedAt: '2026-11-19T18:05:00Z', expiresAt: '2026-11-20T18:05:00Z' }

function handlers(list: ListOutcome | (() => Promise<ListOutcome>), decision: DecisionOutcome = { kind: 'done' }) {
  const calls = { list: 0, approve: [] as string[], decline: [] as Array<[string, string]> }
  const h: PasswordResetHandlers = {
    list: () => {
      calls.list += 1
      return typeof list === 'function' ? list() : Promise.resolve(list)
    },
    approve: (row) => {
      calls.approve.push(row.id)
      return Promise.resolve(decision)
    },
    decline: (row, reason) => {
      calls.decline.push([row.id, reason])
      return Promise.resolve(decision)
    },
  }
  return { h, calls }
}

async function open(h: PasswordResetHandlers, mayDecide = true) {
  await act(async () => {
    render(<PasswordResetsPanel handlers={h} mayDecide={mayDecide} />)
  })
}

async function click(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }))
  })
}

/** A row's Approve or Decline (the table and its phone list both have one; the table's is used). */
async function ask(name: string) {
  await act(async () => {
    fireEvent.click(within(screen.getByRole('table')).getByRole('button', { name }))
  })
}

// jsdom has no ResizeObserver, which the front office's table uses to choose its layout.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', NoResize)
  setClinicTimeZone('America/Los_Angeles')
})
afterEach(() => {
  setClinicTimeZone(null)
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('the list', () => {
  it('shows each request with its sign-in, how it was asked (a mobile masked by the server) and US times in the clinic’s zone', async () => {
    await open(handlers({ kind: 'ok', items: [STAFF, PATIENT] }).h)
    const table = screen.getByRole('table')
    expect(within(table).getByText('Jordan Example')).toBeTruthy()
    expect(within(table).getByText('Staff')).toBeTruthy()
    expect(within(table).getByText('Patient portal')).toBeTruthy()
    expect(within(table).getByText('Username: jordan.example')).toBeTruthy()
    expect(within(table).getByText('Mobile: •••-•••-0142')).toBeTruthy()
    // 23:10 UTC on Nov 19 is 3:10 PM in Los Angeles.
    expect(within(table).getByText('Nov 19, 2026, 3:10 PM')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/\(408\)|555-?0142/)
    expect(await axeViolations()).toEqual([])
  })

  it('says "Reading the requests…" while it reads, and "No requests are waiting." when there are none', async () => {
    await open(handlers(() => new Promise<ListOutcome>(() => undefined)).h)
    expect(screen.getByText('Reading the requests…')).toBeTruthy()
  })

  it('says so when the list is empty', async () => {
    await open(handlers({ kind: 'ok', items: [] }).h)
    expect(screen.getByText('No requests are waiting.')).toBeTruthy()
  })

  it('says the account can’t see them on a 403', async () => {
    await open(handlers({ kind: 'forbidden' }).h)
    expect(screen.getByText("Your account can't see password reset requests.")).toBeTruthy()
  })

  it.each([
    [{ kind: 'error' } as const, "Couldn't read the requests."],
    [{ kind: 'rate-limited' } as const, 'Too many reads. Wait a few minutes, then try again.'],
  ])('says so for %o and reads again on "Try again"', async (outcome, text) => {
    const { h, calls } = handlers(outcome)
    await open(h)
    expect(screen.getByText(text)).toBeTruthy()
    await click('Try again')
    expect(calls.list).toBe(2)
  })
})

describe('approving and declining', () => {
  it('approves only after the confirmation, removes the row and moves focus to the result', async () => {
    const { h, calls } = handlers({ kind: 'ok', items: [STAFF, PATIENT] })
    await open(h)
    await ask('Approve the reset for Jordan Example')
    expect(calls.approve).toEqual([])
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Approve this password reset?')).toBeTruthy()
    await act(async () => {
      fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }))
    })
    expect(calls.approve).toEqual(['r-1'])
    await waitFor(() => expect(screen.queryAllByText('Username: jordan.example')).toEqual([]))
    const result = screen.getByText(/Approved\. Jordan Example will get an email/)
    await waitFor(() => expect(document.activeElement?.contains(result)).toBe(true))
  })

  it('makes no decision when the confirmation is cancelled', async () => {
    const { h, calls } = handlers({ kind: 'ok', items: [STAFF] })
    await open(h)
    await ask('Approve the reset for Jordan Example')
    await act(async () => {
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    })
    expect(calls.approve).toEqual([])
    expect(within(screen.getByRole('table')).getByText('Username: jordan.example')).toBeTruthy()
  })

  it('declines only with a reason from the list', async () => {
    const { h, calls } = handlers({ kind: 'ok', items: [STAFF, PATIENT] })
    await open(h)
    await ask('Decline the reset for Casey Sample')
    const decline = within(screen.getByRole('dialog')).getByRole('button', { name: 'Decline' }) as HTMLButtonElement
    expect(decline.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: 'duplicate' } })
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Decline' }))
    })
    expect(calls.decline).toEqual([['r-2', 'duplicate']])
    expect(screen.getByText(/Declined\. Casey Sample will see/)).toBeTruthy()
  })

  it.each([
    [{ kind: 'forbidden' } as const, "Your account can't approve or decline password resets.", false],
    [{ kind: 'not-found' } as const, 'That request no longer exists. The list has been updated.', true],
    [{ kind: 'conflict' } as const, 'That request was already decided or has expired. The list has been updated.', true],
    [{ kind: 'unavailable' } as const, "The reset email couldn't be sent. The request is still pending; try again in a few minutes.", false],
    [{ kind: 'stale' } as const, 'That request changed after the list was read. The list has been updated; check it and try again.', true],
    [{ kind: 'rate-limited' } as const, 'Too many actions. Wait a few minutes, then try again.', false],
    [{ kind: 'error' } as const, "Couldn't save the decision. Check your connection, then try again.", false],
  ])('says so for %o, and reads the list again only when it changed', async (outcome, text, reload) => {
    const { h, calls } = handlers({ kind: 'ok', items: [STAFF] }, outcome)
    await open(h)
    await ask('Approve the reset for Jordan Example')
    await act(async () => {
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }))
    })
    expect(screen.getByText(text)).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(calls.list).toBe(reload ? 2 : 1)
  })

  it('keeps the decline open with the 422 on the reason field', async () => {
    const { h } = handlers({ kind: 'ok', items: [STAFF] }, { kind: 'invalid' })
    await open(h)
    await ask('Decline the reset for Jordan Example')
    fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: 'other' } })
    await act(async () => {
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Decline' }))
    })
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(screen.getByLabelText(/^Reason/).getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText('Choose a reason from the list, then try again.')).toBeTruthy()
  })

  it('without password-resets:approve the list is read-only: no Approve or Decline', async () => {
    const { h } = handlers({ kind: 'ok', items: [STAFF] })
    await open(h, false)
    expect(within(screen.getByRole('table')).getByText('Username: jordan.example')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Approve the reset|Decline the reset/ })).toBeNull()
  })
})

describe('who sees the section', () => {
  const ADM = new Set(['roles:read', 'password-resets:read', 'password-resets:approve'])

  it('is off unless VITE_FEATURE_PASSWORD_HELP=on, even with the permission', () => {
    expect(sectionsFor(ADM).map((s) => s.path)).toEqual(['users'])
    vi.stubEnv('VITE_FEATURE_PASSWORD_HELP', 'on')
    expect(sectionsFor(ADM).map((s) => s.path)).toEqual(['users', 'password-resets'])
  })

  it('needs password-resets:read with the switch on (no development preview in tests)', () => {
    vi.stubEnv('VITE_FEATURE_PASSWORD_HELP', 'on')
    expect(showPasswordResets(new Set(['roles:read']))).toBe(false)
    expect(showPasswordResets(new Set(['password-resets:approve']))).toBe(false)
    expect(showPasswordResets(new Set(['password-resets:read']))).toBe(true)
  })

  it('shows the development preview only on a development server with its own switch', () => {
    expect(showPasswordResets(new Set(), { VITE_FEATURE_PASSWORD_HELP: 'on', DEV: true, VITE_PASSWORD_HELP_PREVIEW: 'on' })).toBe(true)
    expect(showPasswordResets(new Set(), { VITE_FEATURE_PASSWORD_HELP: 'on', DEV: false, VITE_PASSWORD_HELP_PREVIEW: 'on' })).toBe(false)
    expect(showPasswordResets(new Set(), { VITE_FEATURE_PASSWORD_HELP: 'on', DEV: true })).toBe(false)
  })

})

describe('the real calls (#459)', () => {
  const problem = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
  it('reads the pending list as rows', async () => {
    gen.list.mockResolvedValueOnce({ data: { items: [{ id: 'r-9', realm: 'patient', accountDisplayName: 'Casey Sample', requestedWith: { kind: 'mobile', display: '•••-•••-0142' }, requestedAt: '2026-11-19T18:05:00Z', expiresAt: '2026-11-20T18:05:00Z', status: 'pending' }] } })
    expect(await connected.list()).toEqual({ kind: 'ok', items: [{ id: 'r-9', displayName: 'Casey Sample', realm: 'patient', askedWith: { kind: 'mobile', display: '•••-•••-0142' }, requestedAt: '2026-11-19T18:05:00Z', expiresAt: '2026-11-20T18:05:00Z' }] })
    expect(gen.list.mock.calls[0][0]).toEqual({ status: 'pending', limit: 100 })
  })
  it('declines with the reason code and an Idempotency-Key; each refusal is its own outcome', async () => {
    gen.decline.mockResolvedValueOnce({ data: {} })
    expect(await connected.decline(STAFF, 'duplicate')).toEqual({ kind: 'done' })
    expect(gen.decline.mock.calls[0][0]).toBe('r-1')
    expect(gen.decline.mock.calls[0][1]).toEqual({ reasonCode: 'duplicate' })
    expect(gen.decline.mock.calls[0][2]['Idempotency-Key']).toBeTruthy()
    gen.approve.mockRejectedValueOnce(problem(503, 'service-unavailable'))
    expect(await connected.approve(STAFF)).toEqual({ kind: 'unavailable' })
    gen.approve.mockRejectedValueOnce(problem(409, 'invalid-state-transition'))
    expect(await connected.approve(STAFF)).toEqual({ kind: 'conflict' })
    gen.list.mockRejectedValueOnce(problem(403, 'permission-denied'))
    expect(await connected.list()).toEqual({ kind: 'forbidden' })
  })
})

describe('times with no clinic zone from the API', () => {
  afterEach(() => setClinicTimeZone(null))
  it('fall back to America/Los_Angeles in 12-hour US format, never the computer’s zone', async () => {
    setClinicTimeZone(null)
    expect(requestTime('2026-11-19T23:10:00Z')).toBe('Nov 19, 2026, 3:10 PM')
    expect(requestTime('2026-07-04T19:05:00Z')).toBe('Jul 4, 2026, 12:05 PM')
    const { h } = handlers({ kind: 'ok', items: [STAFF] })
    await open(h)
    expect(within(screen.getByRole('table')).getByText('Nov 19, 2026, 3:10 PM')).toBeTruthy()
  })
})
