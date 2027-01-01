import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useLayoutEffect } from 'react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiFetch, setCsrfToken } from './client'
import { SessionProvider, resetAutoSignInForTests, useSession } from './session'

const minutes = (n: number) => new Date(Date.now() + n * 60_000).toISOString()

function session(idleInMinutes: number, csrfToken = 'tok') {
  return {
    user: { id: 'u1', name: { given: ['Test'], family: 'User' }, roles: ['FD'] },
    organization: { id: 'o1', name: 'Test Clinic' },
    csrfToken,
    idleExpiresAt: minutes(idleInMinutes),
    expiresAt: minutes(600),
  }
}

const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
const problem = (status: number, code: string) =>
  new Response(JSON.stringify({ type: 'about:blank', title: code, status, code }), {
    status,
    headers: { 'Content-Type': 'application/problem+json' },
  })

/**
 * A fake server: answers by "METHOD /path". Each route takes a list of responses (made fresh per
 * call); the last one repeats. Unknown routes fail the test.
 */
function serve(routes: Record<string, Array<() => Response>>) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url}`
    const list = routes[key]
    if (!list) throw new Error(`unexpected ${key}`)
    const next = list.length > 1 ? list.shift()! : list[0]!
    return next()
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    calls: () => fetchMock.mock.calls.map(([url, init]) => `${(init as RequestInit | undefined)?.method ?? 'GET'} ${url as string}`),
    init: (key: string) => {
      const found = fetchMock.mock.calls.find(([url, init]) => `${(init as RequestInit | undefined)?.method ?? 'GET'} ${url as string}` === key)
      return found?.[1] as RequestInit | undefined
    },
  }
}

/**
 * Renders the provider signed in and waits until its wake-up listeners are attached: they are added
 * in an effect after the signed-in render, so the text alone can show before they listen.
 */
async function renderSignedIn() {
  const listen = vi.spyOn(window, 'addEventListener')
  render(<SessionProvider><Who /></SessionProvider>)
  expect(await screen.findByText('Signed in at Test Clinic')).toBeInTheDocument()
  await waitFor(() => expect(listen.mock.calls.some(([type]) => type === 'visibilitychange')).toBe(true))
  await act(async () => {})
  listen.mockRestore()
}

function Who() {
  const { state } = useSession()
  return <p>{state.status === 'signed-in' ? `Signed in at ${state.session.organization.name}` : state.status}</p>
}

let assign: ReturnType<typeof vi.fn>
beforeEach(() => {
  setCsrfToken(null)
  window.sessionStorage.clear()
  resetAutoSignInForTests()
  assign = vi.fn()
  vi.stubGlobal('location', { ...window.location, assign })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('SessionProvider', () => {
  it('reads the session once when the tab comes back after a minute away, not after a moment (#635 0.2)', async () => {
    const server = serve({ 'GET /api/v1/auth/session': [() => ok(session(30))] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByText('Signed in at Test Clinic')).toBeInTheDocument()
    const reads = () => server.calls().filter((c) => c === 'GET /api/v1/auth/session').length
    const start = Date.now()
    const clock = vi.spyOn(Date, 'now')

    clock.mockReturnValue(start)
    fireEvent.blur(window) // another window, for a few seconds
    clock.mockReturnValue(start + 5_000)
    fireEvent.focus(window)
    await new Promise((r) => setTimeout(r, 20))
    expect(reads()).toBe(1)

    clock.mockReturnValue(start + 10_000)
    fireEvent.blur(window) // away for two minutes
    clock.mockReturnValue(start + 130_000)
    fireEvent.focus(window)
    await waitFor(() => expect(reads()).toBe(2))
    fireEvent.focus(screen.getByText('Signed in at Test Clinic')) // focus inside the page: nothing more
    await new Promise((r) => setTimeout(r, 20))
    expect(reads()).toBe(2)
    clock.mockRestore()
  })

  it('warns 2 minutes before the idle limit (#635 Plan v2 0.2)', async () => {
    const body = { ...session(30), idleExpiresAt: new Date(Date.now() + 100_000).toISOString() }
    serve({ 'GET /api/v1/auth/session': [() => ok(body)] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByRole('alertdialog', { name: 'Are you still there?' }, { timeout: 3000 })).toBeInTheDocument()
  })

  it('reads the session once when a hidden tab is shown again after a minute', async () => {
    const server = serve({ 'GET /api/v1/auth/session': [() => ok(session(30))] })
    await renderSignedIn()
    const reads = () => server.calls().filter((c) => c === 'GET /api/v1/auth/session').length
    const start = Date.now()
    const clock = vi.spyOn(Date, 'now')
    const hidden = vi.spyOn(document, 'hidden', 'get')
    clock.mockReturnValue(start)
    hidden.mockReturnValue(true)
    fireEvent(document, new Event('visibilitychange', { bubbles: true }))
    clock.mockReturnValue(start + 90_000)
    hidden.mockReturnValue(false)
    fireEvent(document, new Event('visibilitychange', { bubbles: true }))
    await waitFor(() => expect(reads()).toBe(2))
    hidden.mockRestore()
    clock.mockRestore()
  })

  it('reads the session and shows the app', async () => {
    const server = serve({ 'GET /api/v1/auth/session': [() => ok(session(15))] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByText('Signed in at Test Clinic')).toBeInTheDocument()
    expect(server.calls()).toEqual(['GET /api/v1/auth/session'])
  })

  it('reports activity to the server with the session refresh, at most once a minute (D129)', async () => {
    const server = serve({
      'GET /api/v1/auth/session': [() => ok(session(10))],
      'POST /api/v1/auth/refresh': [() => ok(session(10))],
    })
    render(<SessionProvider reloadDelayMs={60 * 60_000}><Who /></SessionProvider>)
    await screen.findByText('Signed in at Test Clinic')
    // Activity until the keep-alive is listening (on a slow CI runner it may attach after the
    // first paint); however many events, the throttle sends one refresh in the first minute.
    const refreshes = () => server.calls().filter((c) => c === 'POST /api/v1/auth/refresh')
    await waitFor(() => {
      fireEvent.mouseMove(window)
      fireEvent.keyDown(window)
      fireEvent.scroll(window)
      expect(refreshes().length).toBeGreaterThan(0)
    }, { timeout: 3000 })
    expect(refreshes()).toHaveLength(1)
  })

  it('goes straight to the sign-in form when nobody is signed in, with no prompt of its own', async () => {
    serve({ 'GET /api/v1/auth/session': [() => problem(401, 'unauthenticated')] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByRole('status')).toHaveTextContent('Taking you to sign in…')
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/login'))
    expect(assign).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('heading', { name: 'Sign in to Shri-AI Health' })).not.toBeInTheDocument()
  })

  it('redirects again when the browser comes back still signed out once', async () => {
    serve({ 'GET /api/v1/auth/session': [() => problem(401, 'unauthenticated')] })
    // One trip from this tab a moment ago, back still signed out.
    window.sessionStorage.setItem('shri.session.signInTries', `1:${Date.now() - 5_000}`)
    render(<SessionProvider><Who /></SessionProvider>)
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/login'))
    expect(window.sessionStorage.getItem('shri.session.signInTries')).toMatch(/^2:/)
  })

  it('stops redirecting after two returns in a row and shows one line whose link starts again', async () => {
    serve({ 'GET /api/v1/auth/session': [() => problem(401, 'unauthenticated')] })
    window.sessionStorage.setItem('shri.session.signInTries', `2:${Date.now() - 5_000}`)
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByText(/Sign-in didn’t complete\./)).toBeInTheDocument()
    expect(screen.queryByRole('heading')).not.toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('link', { name: 'Try again' }))
    expect(assign).toHaveBeenCalledWith('/api/v1/auth/login')
    // The link starts a new count: one trip.
    expect(window.sessionStorage.getItem('shri.session.signInTries')).toMatch(/^1:/)
  })

  it('starts a new count when the last trip was more than a minute ago', async () => {
    serve({ 'GET /api/v1/auth/session': [() => problem(401, 'unauthenticated')] })
    window.sessionStorage.setItem('shri.session.signInTries', `2:${Date.now() - 120_000}`)
    render(<SessionProvider><Who /></SessionProvider>)
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/login'))
  })

  it('keeps redirecting in a browser without sessionStorage (each trip stops at the sign-in form)', async () => {
    serve({ 'GET /api/v1/auth/session': [() => problem(401, 'unauthenticated')] })
    const blocked = () => {
      throw new DOMException('blocked', 'SecurityError')
    }
    vi.stubGlobal('sessionStorage', { getItem: blocked, setItem: blocked, removeItem: blocked, clear: blocked })
    render(<SessionProvider><Who /></SessionProvider>)
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/login'))
    expect(screen.queryByText(/Sign-in didn’t complete/)).not.toBeInTheDocument()
  })

  it('offers a retry when the first read fails with a server error, then signs in when it answers', async () => {
    const server = serve({ 'GET /api/v1/auth/session': [() => problem(503, 'service-unavailable'), () => ok(session(15))] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByRole('heading', { name: 'Can’t reach Shri-AI Health' })).toBeInTheDocument()
    expect(screen.queryByText('Signed in at Test Clinic')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Signed in at Test Clinic')).toBeInTheDocument()
    expect(server.calls()).toEqual(['GET /api/v1/auth/session', 'GET /api/v1/auth/session'])
    expect(assign).not.toHaveBeenCalled()
  })

  it('offers a retry after a network error, says so when it fails again, and never redirects while the server is unreachable', async () => {
    serve({
      'GET /api/v1/auth/session': [
        () => {
          throw new TypeError('Failed to fetch')
        },
        () => {
          throw new TypeError('Failed to fetch')
        },
        () => problem(401, 'unauthenticated'),
      ],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText(/Still no answer/)).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    // The server answered: nobody is signed in, so the tab goes to the sign-in form.
    expect(await screen.findByRole('status')).toHaveTextContent('Taking you to sign in…')
    await waitFor(() => expect(assign).toHaveBeenCalledTimes(1))
  })

  it('re-reads the session before warning, then "Stay signed in" calls POST /auth/refresh', async () => {
    const oneMinuteLeft = session(1, 'tok-a')
    const server = serve({
      // First read and the check inside the warning window both say 1 minute left.
      'GET /api/v1/auth/session': [() => ok(oneMinuteLeft)],
      'POST /api/v1/auth/refresh': [() => ok(session(15, 'tok-a'))],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    await userEvent.click(await screen.findByRole('button', { name: 'Stay signed in' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(server.calls().filter((c) => c === 'GET /api/v1/auth/session').length).toBeGreaterThanOrEqual(2)
    expect(new Headers(server.init('POST /api/v1/auth/refresh')?.headers).get('X-CSRF-Token')).toBe('tok-a')
  })

  it('does not warn when another tab has kept the session alive', async () => {
    serve({ 'GET /api/v1/auth/session': [() => ok(session(1)), () => ok(session(15))] })
    render(<SessionProvider><Who /></SessionProvider>)
    await screen.findByText('Signed in at Test Clinic')
    // The check inside the warning window got the later time from the server.
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50))
    })
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByText('Signed in at Test Clinic')).toBeInTheDocument()
  })

  it('stays signed in at expiry when the server gives a later idleExpiresAt', async () => {
    // Locally the idle time has already passed; the server says another tab extended it.
    serve({ 'GET /api/v1/auth/session': [() => ok(session(-0.1)), () => ok(session(15))] })
    render(<SessionProvider><Who /></SessionProvider>)
    await screen.findByText('Signed in at Test Clinic')
    await act(async () => {
      await new Promise((r) => setTimeout(r, 1200))
    })
    expect(screen.getByText('Signed in at Test Clinic')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'You were signed out' })).not.toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
  })

  it('ends the session at expiry when the server says so, without starting a new login', async () => {
    serve({ 'GET /api/v1/auth/session': [() => ok(session(-0.1)), () => problem(401, 'session-expired')] })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByRole('heading', { name: 'You were signed out' })).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
  })

  it('draws the signed-out page on its own card, whatever the app’s stylesheet (#635 0.3)', async () => {
    serve({ 'GET /api/v1/auth/session': [() => ok(session(-0.1)), () => problem(401, 'session-expired')] })
    render(<SessionProvider><Who /></SessionProvider>)
    const heading = await screen.findByRole('heading', { name: 'You were signed out' })
    // The card's and the button's colours are sessionPages.css's own (sessionPages.test.ts checks them).
    expect(heading).toHaveClass('shri-ended-title')
    expect(heading.parentElement).toHaveClass('shri-ended-card')
    expect(screen.getByRole('button', { name: 'Sign in' })).toHaveClass('shri-ended-button')
  })

  it('times the warning by the server clock when the browser clock is behind', async () => {
    // Server time is 14.5 minutes ahead; its idleExpiresAt is 15 minutes from browser time,
    // so by the server's clock only 30 seconds are left and the warning is due.
    const serverDate = () => new Date(Date.now() + 14.5 * 60_000).toUTCString()
    const body = session(15)
    serve({
      'GET /api/v1/auth/session': [
        () => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json', Date: serverDate() } }),
      ],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    expect(await screen.findByRole('alertdialog', { name: 'Are you still there?' }, { timeout: 3000 })).toBeInTheDocument()
  })

  it('re-reads the session after a user request, so the warning follows the server', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = serve({
      'GET /api/v1/auth/session': [() => ok(session(15))],
      'GET /api/v1/booking/providers': [() => ok({ items: [] })],
      'GET /api/v1/pharmacies': [() => ok({ items: [] })],
    })
    render(<SessionProvider reloadDelayMs={500}><Who /></SessionProvider>)
    await screen.findByText('Signed in at Test Clinic')
    await act(async () => {
      await apiFetch('/booking/providers')
      await apiFetch('/pharmacies')
      vi.advanceTimersByTime(600)
    })
    await waitFor(() => expect(server.calls().filter((u) => u === 'GET /api/v1/auth/session')).toHaveLength(2))
  })

  it('signs out through POST /auth/logout, then goes straight to the sign-in form', async () => {
    const oneMinuteLeft = session(1)
    const server = serve({
      'GET /api/v1/auth/session': [() => ok(oneMinuteLeft)],
      'POST /api/v1/auth/logout': [() => new Response(null, { status: 204 })],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/login'))
    expect(server.calls()).toContain('POST /api/v1/auth/logout')
    expect(assign).toHaveBeenCalledTimes(1)
  })

  it('still signs this tab out when the logout call fails', async () => {
    const oneMinuteLeft = session(1)
    serve({
      'GET /api/v1/auth/session': [() => ok(oneMinuteLeft)],
      'POST /api/v1/auth/logout': [() => problem(500, 'internal-error')],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'You have signed out' })).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
  })

  it('ends the session when a background call gets 401', async () => {
    serve({
      'GET /api/v1/auth/session': [() => ok(session(15))],
      'GET /api/v1/events/poll': [() => problem(401, 'session-expired')],
    })
    render(<SessionProvider><Who /></SessionProvider>)
    await screen.findByText('Signed in at Test Clinic')
    await act(async () => {
      await apiFetch('/events/poll', { background: true }).catch(() => {})
    })
    expect(await screen.findByRole('heading', { name: 'You were signed out' })).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
  })

  it('ends the session for a 401 that arrives right after sign-in, before effects have run', async () => {
    serve({
      'GET /api/v1/auth/session': [() => ok(session(15))],
      'GET /api/v1/events/poll': [() => problem(401, 'session-expired')],
    })
    // A screen that calls the API as soon as it is shown signed in. Its layout effect runs before
    // the provider's passive effects, so the 401 lands in the gap the flaky test hit by chance.
    function PollOnSignIn() {
      const { state } = useSession()
      useLayoutEffect(() => {
        if (state.status === 'signed-in') void apiFetch('/events/poll', { background: true }).catch(() => {})
      }, [state.status])
      return <Who />
    }
    render(<SessionProvider><PollOnSignIn /></SessionProvider>)
    expect(await screen.findByRole('heading', { name: 'You were signed out' })).toBeInTheDocument()
  })
})
