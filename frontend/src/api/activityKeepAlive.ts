import { useEffect, useRef } from 'react'

/**
 * Activity keep-alive (D129): any mouse movement, key press, click, scroll or touch in the app
 * counts as activity, and is reported to the server at most once a minute through the session's
 * own refresh, which moves the idle timer like any user request. Activity at the start of a minute
 * is reported at once; more activity in that minute is reported when the minute is up, so the last
 * minute before the warning still counts.
 *
 * The time of the last report is shared by every tab of the app (`localStorage`, a time only), so
 * activity in several tabs still sends one report a minute, and a tab never waits on a minute
 * that another tab has already reported (#635 Plan v2 0.2).
 *
 * Inside the warning window (the last `warnBeforeMs` before `idleExpiresAt`) nothing is reported:
 * only "Stay signed in" keeps the session then, so a stray mouse movement never hides the warning.
 */
export const KEEP_ALIVE_EVERY_MS = 60_000

/** Where the tabs share the time of the last report: a number only, no user or patient data. */
export const KEEP_ALIVE_KEY = 'shri.session.keepAliveAt'

function sharedLastSent(): number {
  try {
    const value = Number(window.localStorage.getItem(KEEP_ALIVE_KEY))
    return Number.isFinite(value) && value > 0 ? value : -Infinity
  } catch {
    return -Infinity // no storage (private mode): each tab keeps its own minute
  }
}

function shareLastSent(at: number): void {
  try {
    window.localStorage.setItem(KEEP_ALIVE_KEY, String(at))
  } catch {
    // no storage: nothing to share
  }
}

const EVENTS = ['mousemove', 'mousedown', 'click', 'keydown', 'wheel', 'scroll', 'touchstart', 'pointerdown'] as const

export interface ActivityKeepAlive {
  /** The current session's idle limit, or `null` when nobody is signed in (nothing is reported). */
  idleExpiresAt: string | null
  /** How long before `idleExpiresAt` the warning shows. */
  warnBeforeMs: number
  /** Extends the idle timer (`POST /auth/refresh` or `POST /portal/auth/refresh`). Failures are ignored here: a session that ended is caught by the session's own checks. */
  refresh: () => Promise<unknown>
  now?: () => number
}

export function useActivityKeepAlive({ idleExpiresAt, warnBeforeMs, refresh, now = Date.now }: ActivityKeepAlive): void {
  // The latest values, read by the listeners without re-adding them on every session change.
  const latest = useRef({ idleExpiresAt, warnBeforeMs, refresh, now })
  useEffect(() => {
    latest.current = { idleExpiresAt, warnBeforeMs, refresh, now }
  })
  const signedIn = idleExpiresAt !== null

  useEffect(() => {
    if (!signedIn) return
    let lastSent = -Infinity
    let pending = false
    let timer: number | undefined

    const inWarning = () => {
      const { idleExpiresAt: idle, warnBeforeMs: warn, now: clock } = latest.current
      return idle === null || Date.parse(idle) - clock() <= warn
    }
    const send = () => {
      pending = false
      if (inWarning()) return
      lastSent = Date.now()
      shareLastSent(lastSent)
      void latest.current.refresh().catch(() => undefined)
    }
    const onActivity = () => {
      if (inWarning()) return
      const wait = Math.max(lastSent, sharedLastSent()) + KEEP_ALIVE_EVERY_MS - Date.now()
      if (wait <= 0) return send()
      if (pending) return
      pending = true
      timer = window.setTimeout(send, wait)
    }

    for (const e of EVENTS) window.addEventListener(e, onActivity, { capture: true, passive: true })
    return () => {
      for (const e of EVENTS) window.removeEventListener(e, onActivity, { capture: true })
      window.clearTimeout(timer)
    }
  }, [signedIn])
}
