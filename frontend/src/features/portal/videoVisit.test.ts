import { describe, expect, it } from 'vitest'

import { ApiError } from '../../api/client'
import { CLOSES_AFTER_MS, isJoinableVideoVisit, joinClosed, joinRefusal, joinWindow, nextAskInMs, POLL_MS, REFUSAL_TEXT, videoJoinWindow } from './videoVisit'

const problem = (status: number, code: string) => ({ type: 'about:blank', title: code, status, code }) as never

describe('patient video visit rules (#635 Stage 4)', () => {
  it('opens the join button 10 minutes before the start time', () => {
    const start = '2026-12-24T18:00:00Z'
    const early = joinWindow(start, new Date('2026-12-24T17:49:59Z'))
    expect(early).toEqual({ open: false, opensAt: new Date('2026-12-24T17:50:00Z') })
    expect(joinWindow(start, new Date('2026-12-24T17:50:00Z'))).toEqual({ open: true })
    expect(joinWindow(start, new Date('2026-12-24T18:20:00Z'))).toEqual({ open: true })
  })

  it('keeps waiting every 10 s until the clinician starts', () => {
    const r = joinRefusal(new ApiError(problem(409, 'invalid-state-transition')))
    expect(r).toEqual({ kind: 'waiting' })
    expect(nextAskInMs(r)).toBe(POLL_MS)
    expect(REFUSAL_TEXT[r.kind]).toMatch(/doctor will join shortly/)
  })

  it('a missing consent keeps the patient in the waiting room: the clinician records it (no red dead end)', () => {
    const r = joinRefusal(new ApiError(problem(409, 'consent-required')))
    expect(r).toEqual({ kind: 'consent' })
    expect(nextAskInMs(r)).toBe(POLL_MS)
    expect(REFUSAL_TEXT[r.kind]).toMatch(/stay on this page/)
  })

  it('waits at least as long as Retry-After on 429', () => {
    const now = Date.now()
    const r = joinRefusal(new ApiError(problem(429, 'rate-limited'), new Headers({ 'Retry-After': '30' })), now)
    expect(r).toEqual({ kind: 'slow-down', retryInMs: 30_000 })
    expect(joinRefusal(new ApiError(problem(429, 'rate-limited')), now)).toEqual({ kind: 'slow-down', retryInMs: POLL_MS })
  })

  it('stops on sign-out, not found and unknown failures; retries when offline', () => {
    expect(nextAskInMs(joinRefusal(new ApiError(problem(401, 'session-expired'))))).toBeNull()
    expect(nextAskInMs(joinRefusal(new ApiError(problem(404, 'not-found'))))).toBeNull()
    expect(joinRefusal(new Error('boom'))).toEqual({ kind: 'failed' })
    expect(nextAskInMs(joinRefusal(new ApiError(problem(0, 'network'), new Headers(), true)))).toBe(POLL_MS)
  })
  it('sends a patient whose account may not join to the clinic, not round in circles', () => {
    const refusal = joinRefusal(new ApiError(problem(403, 'permission-denied')))
    expect(refusal).toEqual({ kind: 'not-allowed' })
    expect(nextAskInMs(refusal)).toBeNull()
    expect(REFUSAL_TEXT['not-allowed']).toMatch(/call the clinic/)
    expect(joinRefusal(new ApiError(problem(403, 'csrf-check-failed')))).toEqual({ kind: 'failed' })
  })
  it('reads a plain Problem the same way as an ApiError', () => {
    expect(joinRefusal({ type: 'about:blank', title: 'x', status: 409, code: 'invalid-state-transition' })).toEqual({ kind: 'waiting' })
  })
  it('a booked or checked-in video visit can be joined; an in-person or ended one cannot (Vimal 8022688179)', () => {
    expect(isJoinableVideoVisit({ telehealth: true, status: 'booked' })).toBe(true)
    expect(isJoinableVideoVisit({ telehealth: true, status: 'checked-in' })).toBe(true)
    expect(isJoinableVideoVisit({ telehealth: false, status: 'checked-in' })).toBe(false)
    expect(isJoinableVideoVisit({ telehealth: true, status: 'fulfilled' })).toBe(false)
  })
  it('stops Join 60 minutes after the end, booked or checked in (Vimal 8109903697)', () => {
    const endAt = '2026-12-29T18:00:00Z'
    const at = (ms: number) => new Date(Date.parse(endAt) + ms)
    expect(CLOSES_AFTER_MS).toBe(60 * 60_000)
    for (const status of ['booked', 'checked-in'] as const) {
      expect(isJoinableVideoVisit({ telehealth: true, status, endAt }, at(59 * 60_000))).toBe(true)
      expect(isJoinableVideoVisit({ telehealth: true, status, endAt }, at(60 * 60_000))).toBe(true)
      expect(isJoinableVideoVisit({ telehealth: true, status, endAt }, at(60 * 60_000 + 1))).toBe(false)
    }
    expect(joinClosed({ endAt }, at(61 * 60_000))).toBe(true)
    expect(joinClosed({}, at(61 * 60_000))).toBe(false)
  })

  it('a checked-in video visit opens at once; a booked one waits for the 10 minutes', () => {
    const now = new Date('2026-12-24T16:00:00Z')
    expect(videoJoinWindow({ status: 'checked-in', startAt: '2026-12-24T18:00:00Z' }, now)).toEqual({ open: true })
    expect(videoJoinWindow({ status: 'booked', startAt: '2026-12-24T18:00:00Z' }, now).open).toBe(false)
  })
})
