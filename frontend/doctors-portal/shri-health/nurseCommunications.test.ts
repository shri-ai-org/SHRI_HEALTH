import { describe, expect, it } from 'vitest'

import type { NurseCommunication } from '../../src/api/generated/model'
import { assigneeFor, nurseCommOn, nurseCommRights, sortForVisit, textProblem, toNurseView } from './nurseCommunications'

// #635 W3: the flag, the rights per permission, the row view, the order on the visit. Synthetic only.
const BASE: NurseCommunication = {
  id: 'n1',
  patientId: 'p1',
  encounterId: 'e1',
  instruction: 'Neuro checks',
  priority: 'routine',
  assignee: { type: 'role', id: '9f0a1b2c-3d4e-4f5a-8b6c-7d8e9f0a1b2c', code: 'RN' },
  status: 'active',
  orderedAt: '2026-12-22T18:00:00Z',
  orderedBy: { id: 'u1', displayName: 'Dr. Lowe58' },
  inboxItemId: 'i1',
} as NurseCommunication

describe('nurseCommunications', () => {
  it('is off unless the flag is on', () => {
    expect(nurseCommOn({})).toBe(false)
    expect(nurseCommOn({ VITE_FEATURE_NURSE_COMMUNICATION: 'on' })).toBe(true)
  })

  it('maps permissions to what the screen offers', () => {
    expect(nurseCommRights((p) => p === 'nurse-communications:create' || p === 'orders:cancel')).toEqual({ write: true, complete: false, cancel: true })
    expect(nurseCommRights((p) => p === 'nurse-communications:complete')).toEqual({ write: false, complete: true, cancel: false })
  })

  it('sends the role by its code, never an ID', () => {
    expect(assigneeFor('MA')).toEqual({ type: 'role', code: 'MA' })
  })

  it('checks free text', () => {
    expect(textProblem('  ', 10, 'Write it.')).toBe('Write it.')
    expect(textProblem('ab', 10, null)).toBe('At least 3 characters.')
    expect(textProblem('a'.repeat(11), 10, null)).toBe('At most 10 characters.')
    expect(textProblem('fine', 10, null)).toBeNull()
  })

  it('puts open STAT first, then open newest first, then the rest', () => {
    const v = (over: Partial<NurseCommunication>) => toNurseView({ ...BASE, ...over })
    const sorted = sortForVisit([
      v({ id: 'done', status: 'completed', orderedAt: '2026-12-22T20:00:00Z', completedBy: { id: 'u2', displayName: 'RN Kim12' } }),
      v({ id: 'old', orderedAt: '2026-12-22T17:00:00Z' }),
      v({ id: 'new', orderedAt: '2026-12-22T19:00:00Z' }),
      v({ id: 'stat', priority: 'stat', orderedAt: '2026-12-22T16:00:00Z' }),
    ])
    expect(sorted.map((n) => n.id)).toEqual(['stat', 'new', 'old', 'done'])
    expect(sorted[3]!.completedBy).toBe('RN Kim12')
    expect(sorted[0]!.forRole).toBe('RN')
  })
})
