import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { NurseCommInput, NurseCommOutcome, NurseCommRights, NurseCommView, VisitNurseComms } from '../../../shri-health/nurseCommunications'
import { NurseInstructionsCard, type NurseCommData } from './NurseInstructionsCard'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// #635 W3: an MD writes a STAT instruction for the RN in one press; the RN marks it done (time and
// user on the row); the clinician withdraws with a reason; every state reads in plain words. Synthetic.
const MD: NurseCommRights = { write: true, complete: false, cancel: true }
const RN: NurseCommRights = { write: false, complete: true, cancel: false }
const ACTIVE: NurseCommView = { id: 'n1', instruction: 'Neuro checks every 15 minutes', stat: true, forRole: 'RN', status: 'active', orderedAt: '2026-12-22T18:00:00Z', orderedBy: 'Dr. Lowe58' }
const DONE: NurseCommView = { ...ACTIVE, id: 'n2', stat: false, instruction: 'Repeat vitals', status: 'completed', completedAt: '2026-12-22T19:10:00Z', completedBy: 'RN Kim12' }

function setup(list: VisitNurseComms = { kind: 'ok', items: [ACTIVE, DONE] }, answers: NurseCommOutcome[] = []) {
  const written: Array<[NurseCommInput, string]> = []
  const completed: Array<[string, string]> = []
  const cancelled: Array<[string, string]> = []
  const ok = (): NurseCommOutcome => answers.shift() ?? { kind: 'done', item: ACTIVE }
  const data: NurseCommData = {
    load: () => Promise.resolve(list),
    write: (d, key) => {
      written.push([d, key])
      return Promise.resolve(ok())
    },
    complete: (id, note) => {
      completed.push([id, note])
      return Promise.resolve(ok())
    },
    cancel: (id, reason) => {
      cancelled.push([id, reason])
      return Promise.resolve(ok())
    },
  }
  return { data, written, completed, cancelled }
}

async function show(data: NurseCommData, rights: NurseCommRights) {
  await act(async () => {
    render(<NurseInstructionsCard patientId="p1" encounterId="e1" rights={rights} data={data} />)
  })
}

beforeEach(() => {
  // jsdom has no ResizeObserver or matchMedia, which the dialog and the fields read.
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

describe('NurseInstructionsCard', () => {
  it('writes a STAT instruction for the RN in one press', async () => {
    const s = setup()
    await show(s.data, MD)
    fireEvent.change(screen.getByLabelText(/Instruction for the nursing staff/), { target: { value: 'Neuro checks every 15 minutes' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'STAT' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send to RN' }))
    })
    expect(s.written[0]![0]).toEqual({ patientId: 'p1', encounterId: 'e1', instruction: 'Neuro checks every 15 minutes', stat: true, role: 'RN' })
    expect(screen.getByRole('status').textContent).toContain('Sent to the RN as STAT.')
  })

  it('asks for the instruction before sending, and can send to the MA', async () => {
    const s = setup()
    await show(s.data, MD)
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send to RN' }))
    })
    expect(screen.getByText('Write the instruction.')).toBeTruthy()
    expect(s.written).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: 'For MA' }))
    expect(screen.getByRole('button', { name: 'Send to MA' })).toBeTruthy()
  })

  it('shows STAT, who and when, and done with the time and the user', async () => {
    await show(setup().data, RN)
    const list = screen.getByRole('list', { name: 'Nurse instructions on this visit' })
    expect(list.textContent).toContain('STAT')
    expect(list.textContent).toContain('For the RN')
    expect(list.textContent).toMatch(/Done .*by RN Kim12/)
    expect(screen.queryByLabelText(/Instruction for the nursing staff/)).toBeNull()
  })

  it('lets the RN mark one done with a note', async () => {
    const s = setup()
    await show(s.data, RN)
    fireEvent.click(screen.getByRole('button', { name: 'Mark done: Neuro checks every 15 minutes' }))
    fireEvent.change(screen.getByLabelText(/Note \(optional\)/), { target: { value: 'First check normal' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Mark done' }))
    })
    expect(s.completed).toEqual([['n1', 'First check normal']])
  })

  it('says plainly when someone else must mark it done', async () => {
    const s = setup(undefined, [{ kind: 'problem', problem: { kind: 'forbidden' } }])
    await show(s.data, RN)
    fireEvent.click(screen.getByRole('button', { name: 'Mark done: Neuro checks every 15 minutes' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Mark done' }))
    })
    expect((await screen.findByRole('alert')).textContent).toContain('Only the RN or MA it is for can mark it done.')
  })

  it('needs a reason to withdraw', async () => {
    const s = setup()
    await show(s.data, MD)
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw: Neuro checks every 15 minutes' }))
    expect((screen.getByRole('button', { name: 'Withdraw' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(/Why it is withdrawn/), { target: { value: 'Moved to the ED' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Withdraw' }))
    })
    expect(s.cancelled).toEqual([['n1', 'Moved to the ED']])
  })

  it('reads the empty, 403 and error states in plain words', async () => {
    await show(setup({ kind: 'ok', items: [] }).data, MD)
    expect(screen.getByText('No nurse instructions on this visit yet. Write one above.')).toBeTruthy()
    cleanup()
    await show(setup({ kind: 'problem', problem: { kind: 'forbidden' } }).data, RN)
    expect(screen.getByText("Your role can't see nurse instructions.")).toBeTruthy()
    cleanup()
    await show(setup({ kind: 'problem', problem: { kind: 'offline' } }).data, RN)
    expect(screen.getByRole('alert').textContent).toContain("Couldn't reach the server")
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('has no axe violations', async () => {
    await show(setup().data, MD)
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
