import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'

import { endVideo, recordTelehealthConsent, roomOf, startAndJoin, videoRefusal } from './videoVisit'

// The clinician's video visit (D134; #635 Stage 4): start then join, the refusals in words, and
// ending with the visit's version (a 412 reads it again once). Plain stand-ins for the generated
// client; the room, token and IDs are made up.
const problem = (status: number, code: string) =>
  new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const visit = { id: 'vv1', appointmentId: 'a1', encounterId: 'e1', status: 'waiting', startedAt: '2026-12-21T09:00:00Z', startedBy: { id: 'u1', name: 'Dr Test' } }
const join = { domain: 'video.example.test', roomName: 'r4nd0mR00m', token: 'not-a-real-token', expiresAt: '2026-12-21T09:02:00Z', role: 'moderator' }
const withEtag = (data: unknown, etag: string) => ({ status: 200, data, headers: new Headers({ ETag: etag }) })

const calls = { start: [] as unknown[][], join: [] as unknown[], end: [] as unknown[][], get: [] as unknown[] }
let startAnswer: () => Promise<unknown>
let joinAnswer: () => Promise<unknown>
let endAnswers: Array<() => Promise<unknown>>
const consents: unknown[][] = []
vi.mock('../../src/api/generated/endpoints/patients/patients', () => ({
  recordConsent: (...a: unknown[]) => {
    consents.push(a)
    return Promise.resolve({ status: 201, data: {}, headers: new Headers() })
  },
}))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', () => ({
  startVideoVisit: (...a: unknown[]) => {
    calls.start.push(a)
    return startAnswer()
  },
  joinVideoVisit: (id: unknown) => {
    calls.join.push(id)
    return joinAnswer()
  },
  endVideoVisit: (...a: unknown[]) => {
    calls.end.push(a)
    return (endAnswers.shift() ?? (() => Promise.resolve(withEtag({ ...visit, status: 'ended' }, '"3"'))))()
  },
  getVideoVisit: (id: unknown) => {
    calls.get.push(id)
    return Promise.resolve(withEtag({ ...visit, status: 'in-progress' }, '"2"'))
  },
}))

beforeEach(() => {
  calls.start = []
  calls.join = []
  calls.end = []
  calls.get = []
  startAnswer = () => Promise.resolve(withEtag(visit, '"1"'))
  joinAnswer = () => Promise.resolve({ status: 200, data: join, headers: new Headers() })
  endAnswers = []
})

describe('starting a video visit', () => {
  it('starts, then joins the room it started, with an idempotency key', async () => {
    const result = await startAndJoin('a1')
    expect(result.ok).toBe(true)
    if (!result.ok) return
    expect(calls.start[0][0]).toBe('a1')
    expect((calls.start[0][1] as Record<string, string>)['Idempotency-Key']).toMatch(/[0-9a-f-]{36}/)
    expect(calls.join).toEqual(['vv1'])
    expect(result.value.started.version).toBe('"1"')
  })

  it('records the patient’s verbal telehealth consent, now, with an idempotency key', async () => {
    consents.length = 0
    const at = new Date('2026-12-24T10:30:00Z')
    expect(await recordTelehealthConsent('p1', at)).toEqual({ ok: true, value: undefined })
    expect(consents).toHaveLength(1)
    const [patientId, body, headers] = consents[0] as [string, Record<string, unknown>, Record<string, string>]
    expect(patientId).toBe('p1')
    expect(body).toEqual({ kind: 'telehealth', decision: 'permit', signatureMethod: 'verbal', signedAt: '2026-12-24T10:30:00.000Z' })
    expect(headers['Idempotency-Key']).toBeTruthy()
  })

  it('a missing telehealth consent says what to do, and nothing is joined', async () => {
    startAnswer = () => Promise.reject(problem(409, 'consent-required'))
    const result = await startAndJoin('a1')
    expect(result).toMatchObject({ ok: false, reason: 'consent-required' })
    if (!result.ok) expect(result.message).toMatch(/telehealth consent/)
    expect(calls.join).toEqual([])
  })

  it('a server without video visits says so', async () => {
    startAnswer = () => Promise.reject(problem(503, 'service-unavailable'))
    expect(await startAndJoin('a1')).toMatchObject({ ok: false, reason: 'unavailable' })
  })

  it('a refused join after a start is reported as the join’s reason', async () => {
    joinAnswer = () => Promise.reject(problem(409, 'invalid-state-transition'))
    expect(await startAndJoin('a1')).toMatchObject({ ok: false, reason: 'ended' })
  })
})

describe('the refusals in words', () => {
  it.each([
    [403, 'permission-denied', 'not-allowed'],
    [403, 'break-glass-required', 'not-allowed'],
    [404, 'not-found', 'ended'],
    [429, 'rate-limited', 'busy'],
    [500, 'internal-error', 'failed'],
  ])('%s %s is %s', (status, code, reason) => {
    expect(videoRefusal(problem(status, code)).reason).toBe(reason)
  })

  it('an unknown error is a plain failure', () => {
    expect(videoRefusal(new Error('x'))).toEqual({ reason: 'failed', message: 'That didn’t go through. Try again.' })
  })
})

describe('ending a video visit', () => {
  const started = { visit: visit as never, version: '"1"' }

  it('ends with the version it was started at', async () => {
    const result = await endVideo('a1', started)
    expect(result).toMatchObject({ ok: true, value: { status: 'ended' } })
    expect((calls.end[0][1] as Record<string, string>)['If-Match']).toBe('"1"')
    expect(calls.get).toEqual([])
  })

  it('after the patient joined (412), reads the visit again and ends with its new version', async () => {
    endAnswers = [() => Promise.reject(problem(412, 'precondition-failed'))]
    const result = await endVideo('a1', started)
    expect(result.ok).toBe(true)
    expect(calls.get).toEqual(['a1'])
    expect((calls.end[1][1] as Record<string, string>)['If-Match']).toBe('"2"')
  })

  it('another refusal is reported, with no second try', async () => {
    endAnswers = [() => Promise.reject(problem(409, 'invalid-state-transition'))]
    expect(await endVideo('a1', started)).toMatchObject({ ok: false, reason: 'ended' })
    expect(calls.end).toHaveLength(1)
  })
})

it('the video client gets the host, the room and the token, and nothing else', () => {
  expect(roomOf(join as never)).toEqual({ domain: 'video.example.test', room: 'r4nd0mR00m', jwt: 'not-a-real-token' })
})
