import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { PatientPlans, PlanAction, PlanInput, PlanOutcome, TherapyRights } from '../../../shri-health/therapyPlans'
import type { TherapyPlan } from '../../../../src/api/generated/model'
import { TherapyPlanCard, type TherapyPlanData } from './TherapyPlanCard'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// #635 W10: an MD adds a plan with a medicine and a session as a draft on the visit, starts it,
// holds it with a reason; the list shows status, dates and each line; every state reads in plain
// words. Synthetic data only.
const MD: TherapyRights = { read: true, create: true, changeStatus: true }
const MA: TherapyRights = { read: true, create: false, changeStatus: false }
const ACTIVE: TherapyPlan = {
  id: 't1',
  patientId: 'p1',
  title: 'Knee rehab, 6 weeks',
  status: 'active',
  start: '2026-12-01',
  end: '2027-01-12',
  activities: [
    { id: 'a1', kind: 'medication', medication: { text: 'Naproxen 500 mg tablet' }, dose: '500 mg', route: 'By mouth', frequency: 'Twice a day' },
    { id: 'a2', kind: 'session', description: 'Physical therapy', sessionCount: 12, repeatEvery: { value: 1, unit: 'week' } },
  ],
  createdBy: 'u1',
  createdAt: '2026-12-01T18:00:00Z',
  updatedAt: '2026-12-01T18:00:00Z',
}
const DONE: TherapyPlan = { ...ACTIVE, id: 't2', title: 'Old plan', status: 'completed', end: undefined, activities: [] }

function setup(list: PatientPlans = { kind: 'ok', items: [ACTIVE, DONE] }, answers: PlanOutcome[] = []) {
  const created: Array<[PlanInput, string]> = []
  const changed: Array<[string, PlanAction, string]> = []
  const changeKeys: string[] = []
  const ok = (): PlanOutcome => answers.shift() ?? { kind: 'done', plan: ACTIVE }
  const data: TherapyPlanData = {
    load: () => Promise.resolve(list),
    create: (d, key) => {
      created.push([d, key])
      return Promise.resolve(ok())
    },
    change: (id, action, reason, key) => {
      changed.push([id, action, reason])
      changeKeys.push(key)
      return Promise.resolve(ok())
    },
  }
  return { data, created, changed, changeKeys }
}

async function show(data: TherapyPlanData, rights: TherapyRights, canAdd = true) {
  await act(async () => {
    render(<TherapyPlanCard patientId="p1" encounterId="e1" canAdd={canAdd} rights={rights} data={data} />)
  })
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('TherapyPlanCard', () => {
  it('lists plans with status, U.S. dates and each medicine and session', async () => {
    await show(setup().data, MA)
    const list = screen.getByRole('list', { name: 'Therapy plans for this patient' })
    expect(list.textContent).toContain('Active')
    expect(list.textContent).toContain('Dec 1, 2026 to Jan 12, 2027')
    expect(list.textContent).toContain('Naproxen 500 mg tablet · 500 mg · By mouth · Twice a day')
    expect(list.textContent).toContain('Physical therapy · 12 sessions · every 1 week')
    expect(list.textContent).toContain('no end date')
    expect(screen.queryByRole('button', { name: 'New plan' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Hold/ })).toBeNull()
  })

  it('adds a plan with a medicine and a session as a draft on this visit', async () => {
    const s = setup()
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'New plan' }))
    fireEvent.change(screen.getByLabelText(/Plan title/), { target: { value: 'Knee rehab, 6 weeks' } })
    fireEvent.change(screen.getByLabelText(/First day/), { target: { value: '2026-12-28' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add medicine' }))
    fireEvent.change(screen.getByLabelText(/^Medicine/), { target: { value: 'Naproxen 500 mg tablet' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add session' }))
    fireEvent.change(screen.getByLabelText(/^Session$/), { target: { value: 'Physical therapy' } })
    fireEvent.change(screen.getByLabelText(/^Sessions/), { target: { value: '12' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    })
    const [input] = s.created[0]!
    expect(input).toMatchObject({ patientId: 'p1', encounterId: 'e1', title: 'Knee rehab, 6 weeks', start: '2026-12-28', end: '' })
    expect(input.activities.map((a) => a.kind)).toEqual(['medication', 'session'])
    expect(screen.getByRole('status').textContent).toContain('saved as a draft')
  })

  it('asks for a title and at least one line before saving', async () => {
    const s = setup()
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'New plan' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save as draft' }))
    })
    expect(screen.getByText('Give the plan a title.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Plan title/), { target: { value: 'Knee rehab' } })
    fireEvent.change(screen.getByLabelText(/First day/), { target: { value: '2026-12-28' } })
    expect(screen.getByText('Add at least one medicine or session.')).toBeTruthy()
    expect(s.created).toHaveLength(0)
  })

  it('holds an active plan only with a reason', async () => {
    const s = setup()
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'Hold: Knee rehab, 6 weeks' }))
    const confirm = screen.getAllByRole('button', { name: 'Hold' }).at(-1)!
    expect((confirm as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: 'Knee swelling' } })
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Hold' }).at(-1)!)
    })
    expect(s.changed).toEqual([['t1', 'hold', 'Knee swelling']])
  })

  it('sends a new key after a 412, and the same key after going offline', async () => {
    const s = setup(undefined, [{ kind: 'problem', problem: { kind: 'stale' } }, { kind: 'problem', problem: { kind: 'offline' } }])
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'Hold: Knee rehab, 6 weeks' }))
    fireEvent.change(screen.getByLabelText(/^Reason/), { target: { value: 'Knee swelling' } })
    for (let i = 0; i < 3; i++) {
      await act(async () => {
        fireEvent.click(screen.getAllByRole('button', { name: 'Hold' }).at(-1)!)
      })
    }
    const [first, second, third] = s.changeKeys
    expect(second).not.toBe(first)
    expect(third).toBe(second)
  })

  it('starts a draft plan', async () => {
    const s = setup({ kind: 'ok', items: [{ ...ACTIVE, status: 'draft' }] })
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'Start plan: Knee rehab, 6 weeks' }))
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Start plan' }).at(-1)!)
    })
    expect(s.changed).toEqual([['t1', 'start', '']])
  })

  it('offers no New plan on a signed visit', async () => {
    await show(setup().data, MD, false)
    expect(screen.queryByRole('button', { name: 'New plan' })).toBeNull()
  })

  it('shows the empty, 403 and error states in plain words', async () => {
    await show(setup({ kind: 'ok', items: [] }).data, MD)
    expect(screen.getByText(/No therapy plans for this patient yet/)).toBeTruthy()
    cleanup()
    await show(setup({ kind: 'problem', problem: { kind: 'forbidden' } }).data, MA)
    expect(screen.getByText("Your role can't see therapy plans.")).toBeTruthy()
    cleanup()
    await show(setup({ kind: 'problem', problem: { kind: 'offline' } }).data, MA)
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('has no axe violations with the form open', async () => {
    const { container } = await (async () => {
      let r!: ReturnType<typeof render>
      await act(async () => {
        r = render(<TherapyPlanCard patientId="p1" encounterId="e1" canAdd rights={MD} data={setup().data} />)
      })
      return r
    })()
    fireEvent.click(screen.getByRole('button', { name: 'New plan' }))
    fireEvent.click(screen.getByRole('button', { name: 'Add medicine' }))
    fireEvent.click(screen.getByRole('button', { name: 'Add session' }))
    expect(await axeViolations(container)).toEqual([])
  })
})
