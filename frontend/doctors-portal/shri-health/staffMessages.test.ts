import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { actionOutcome, keepsKey, loadMessages, markDone, patientNameOf, readProblem, sendReply, staffMessagesOn } from './staffMessages'

// The staff Messages screen's data layer (#475, #476, #846). Plain stand-ins for the generated
// client, so a refusal can reject. Synthetic only.
const calls: { list: unknown[]; reply: unknown[]; complete: unknown[] } = { list: [], reply: [], complete: [] }
let listAnswers: Array<() => Promise<unknown>> = []
let replyAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 201, data: {} })
vi.mock('../../src/api/generated/endpoints/inbox/inbox', () => ({
  listInboxItems: (params: unknown) => {
    calls.list.push(params)
    return (listAnswers.shift() ?? (() => Promise.resolve({ status: 200, data: { items: [] } })))()
  },
  getInboxItem: () => Promise.reject(new Error('unused')),
  replyToInboxItem: (...args: unknown[]) => {
    calls.reply.push(args)
    return replyAnswer()
  },
  completeInboxItem: (...args: unknown[]) => {
    calls.complete.push(args)
    return Promise.resolve({ status: 200, data: {} })
  },
}))

const problem = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const item = (over: object = {}) => ({ id: 'i1', itemType: 'patient-message', status: 'open', priority: 'routine', title: 'Question about my dose', restricted: false, createdAt: '2026-12-27T17:00:00Z', patient: { id: 'p1', name: { given: ['Test'], family: 'Patient' } }, ...over })

beforeEach(() => {
  calls.list = []
  calls.reply = []
  calls.complete = []
  listAnswers = []
  replyAnswer = () => Promise.resolve({ status: 201, data: {} })
})

describe('staff messages', () => {
  it('is off unless the build turns it on', () => {
    expect(staffMessagesOn({})).toBe(false)
    expect(staffMessagesOn({ VITE_FEATURE_STAFF_MESSAGES: 'on' })).toBe(true)
  })

  it('reads open patient messages and nurse instructions, every page, oldest first', async () => {
    listAnswers = [
      () => Promise.resolve({ status: 200, data: { items: [item({ id: 'b', createdAt: '2026-12-27T18:00:00Z' })], nextCursor: 'c2' } }),
      () => Promise.resolve({ status: 200, data: { items: [item({ id: 'a', itemType: 'nurse-communication' }), item({ id: 'x', itemType: 'cosign' })] } }),
    ]
    expect((await loadMessages()).map((i) => i.id)).toEqual(['a', 'b'])
    expect(calls.list[0]).toEqual({ view: 'assigned', itemType: ['patient-message', 'nurse-communication'], status: ['open', 'in-progress', 'on-hold'], limit: 100 })
    expect(calls.list[1]).toMatchObject({ cursor: 'c2' })
  })

  it('shows no name for a restricted chart', () => {
    expect(patientNameOf(item() as never)).toBe('Test Patient')
    expect(patientNameOf(item({ restricted: true }) as never)).toBeUndefined()
  })

  it('sends a reply to the patient with its key, and keeps the key only when the server never answered', async () => {
    expect(await sendReply('i1', '  See you Monday.  ', true, 'k1')).toEqual({ kind: 'done' })
    expect(calls.reply[0]).toEqual(['i1', { text: 'See you Monday.', toPatient: true }, { 'Idempotency-Key': 'k1' }])
    replyAnswer = () => Promise.reject(problem(409, 'conflict'))
    const conflict = await sendReply('i1', 'Again', false, 'k2')
    expect(conflict).toEqual({ kind: 'conflict' })
    expect(keepsKey(conflict as never)).toBe(false)
    expect(keepsKey({ kind: 'error' })).toBe(true)
  })

  it('marks a patient message done', async () => {
    expect(await markDone('i1')).toEqual({ kind: 'done' })
    expect(calls.complete[0]).toEqual(['i1', {}])
  })

  it('tells restricted from permission denied', () => {
    expect(readProblem(problem(403, 'break-glass-required'))).toBe('restricted')
    expect(readProblem(problem(403, 'permission-denied'))).toBe('forbidden')
    expect(readProblem(problem(404, 'not-found'))).toBe('not-found')
    expect(actionOutcome(problem(403, 'break-glass-required'))).toEqual({ kind: 'restricted' })
    expect(actionOutcome(problem(422, 'validation-failed'))).toEqual({ kind: 'invalid' })
  })
})
