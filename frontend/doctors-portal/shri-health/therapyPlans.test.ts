import { describe, expect, it } from 'vitest'

import type { TherapyPlan } from '../../src/api/generated/model'
import { actionsFor, activityProblem, emptyActivity, planProblem, reasonRequired, sortPlans, therapyPlanOn, toActivity } from './therapyPlans'

// #635 W10 rules. Synthetic data only.
const plan = (id: string, status: TherapyPlan['status'], start: string): TherapyPlan => ({ id, patientId: 'p1', title: id, status, start, activities: [], createdBy: 'u1', createdAt: start, updatedAt: start })

describe('therapy plans', () => {
  it('is off unless the flag says on', () => {
    expect(therapyPlanOn({})).toBe(false)
    expect(therapyPlanOn({ VITE_FEATURE_THERAPY_PLAN: 'on' })).toBe(true)
  })

  it('offers the actions the status allows; hold and stop need a reason', () => {
    expect(actionsFor('draft')).toEqual(['start'])
    expect(actionsFor('active')).toEqual(['hold', 'complete', 'stop'])
    expect(actionsFor('on-hold')).toEqual(['resume', 'stop'])
    expect(actionsFor('completed')).toEqual([])
    expect(reasonRequired('hold') && reasonRequired('stop') && !reasonRequired('complete')).toBe(true)
  })

  it('sorts open plans first, newest start first', () => {
    const sorted = sortPlans([plan('old', 'completed', '2026-12-20'), plan('d', 'draft', '2026-12-01'), plan('a', 'active', '2026-11-01'), plan('h', 'on-hold', '2026-12-05')])
    expect(sorted.map((p) => p.id)).toEqual(['a', 'h', 'd', 'old'])
  })

  it('checks the form: title, first day, end after start, a valid line', () => {
    const base = { patientId: 'p1', encounterId: 'e1', title: 'Knee rehab', start: '2026-12-28', end: '', note: '', activities: [{ ...emptyActivity('medication'), name: 'Naproxen' }] }
    expect(planProblem(base)).toBeNull()
    expect(planProblem({ ...base, title: '' })).toBe('Give the plan a title.')
    expect(planProblem({ ...base, start: '' })).toBe('Choose the first day.')
    expect(planProblem({ ...base, end: '2026-12-01' })).toBe('The last day must be on or after the first day.')
    expect(planProblem({ ...base, activities: [] })).toBe('Add at least one medicine or session.')
    expect(activityProblem({ ...emptyActivity('session'), description: 'PT', every: '0' })).toMatch(/Repeat every/)
  })

  it('sends only what was typed', () => {
    expect(toActivity({ ...emptyActivity('medication'), name: ' Naproxen ', dose: '500 mg' })).toEqual({ kind: 'medication', medication: { text: 'Naproxen' }, dose: '500 mg' })
    expect(toActivity({ ...emptyActivity('session'), description: 'PT', sessions: '12', every: '2', unit: 'day' })).toEqual({ kind: 'session', description: 'PT', sessionCount: 12, repeatEvery: { value: 2, unit: 'day' } })
  })
})
