import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { SignableDraft, SignProblem } from '../../../shri-health/refillSign'
import { SignDraft } from './SignDraft'

// The refill draft's sign flow in the "Draft, not signed" panel. The data layer is passed in.

afterEach(cleanup)
const ok = { ok: true as const, value: {} }
const HIGH = { id: 'a1', kind: 'allergy', severity: 'high', message: 'Allergy to a related drug.', overrideRequired: true }
const base = { id: 'rx1', alerts: [], dosageText: '1 tablet daily', quantity: { value: 30 }, pharmacyId: 'ph1' }

function api(states: object[], signResult: { ok: true; value: unknown } | { ok: false; problem: SignProblem } = ok) {
  let i = 0
  const calls: string[] = []
  return {
    calls,
    a: {
      read: vi.fn(async () => ({ ok: true as const, value: { etag: `"${i}"`, rx: { ...base, ...states[Math.min(i++, states.length - 1)] } } as unknown as SignableDraft })),
      pharmacy: vi.fn(async (_d: SignableDraft, id: string) => (calls.push(`pharmacy:${id}`), ok)),
      check: vi.fn(async () => (calls.push('check'), ok)),
      override: vi.fn(async (id: string, reason: string) => (calls.push(`override:${id}:${reason}`), ok)),
      sign: vi.fn(async (d: SignableDraft, key?: string) => (calls.push(`sign:${d.etag}:${Boolean(key)}`), signResult)),
      search: vi.fn(async () => [{ id: 'ph9', name: 'Example Pharmacy', detail: 'San Jose, CA' }]),
    },
  }
}

async function click(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }))
  })
}

describe('SignDraft', () => {
  it('runs the check, needs an override with a reason, then signs; passes axe', async () => {
    const t = api([{}, { safetyCheckedAt: 'x', alerts: [HIGH] }, { safetyCheckedAt: 'x', alerts: [{ ...HIGH, override: { reason: 'r' } }] }])
    const onSigned = vi.fn()
    await act(async () => {
      render(<SignDraft prescriptionId="rx1" onSigned={onSigned} api={t.a} prescriber />)
    })
    expect((screen.getByRole('button', { name: 'Sign and send' }) as HTMLButtonElement).disabled).toBe(true)
    await click('Run the safety check')
    expect(screen.getByText('Allergy to a related drug.')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Override' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Reason for overriding'), { target: { value: 'Tolerated before' } })
    expect(await axeViolations()).toEqual([])
    await click('Override')
    await click('Sign and send')
    expect(t.calls).toEqual(['check', 'override:a1:Tolerated before', 'sign:"2":true'])
    expect(onSigned).toHaveBeenCalled()
  })

  it('asks for a pharmacy when the draft has none', async () => {
    const t = api([{ pharmacyId: undefined }, {}])
    await act(async () => {
      render(<SignDraft prescriptionId="rx1" onSigned={() => undefined} api={t.a} prescriber />)
    })
    expect(screen.getByText('Choose a pharmacy before signing.')).toBeTruthy()
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Pharmacy'), { target: { value: 'Example' } })
    })
    await click(/Example Pharmacy/)
    expect(t.calls).toEqual(['pharmacy:ph9'])
  })

  it('says a stale check in words, and "Restricted chart" on a break-glass 403', async () => {
    const stale = api([{ safetyCheckedAt: 'x' }], { ok: false, problem: { kind: 'rules', reasons: ['Run the safety check again: the draft changed since it was last checked.'] } })
    await act(async () => {
      render(<SignDraft prescriptionId="rx1" onSigned={() => undefined} api={stale.a} prescriber />)
    })
    expect(screen.getByText('No safety alerts on this version of the draft.')).toBeTruthy()
    await click('Sign and send')
    expect(screen.getByText('Run the safety check again: the draft changed since it was last checked.')).toBeTruthy()
    cleanup()
    const sealed = api([{ safetyCheckedAt: 'x' }], { ok: false, problem: { kind: 'restricted' } })
    await act(async () => {
      render(<SignDraft prescriptionId="rx1" onSigned={() => undefined} api={sealed.a} prescriber />)
    })
    await click('Sign and send')
    expect(screen.getByText(/^Restricted chart\./)).toBeTruthy()
  })

  it('is not shown to other roles, and goes away on a permission 403', async () => {
    const t = api([{ safetyCheckedAt: 'x' }], { ok: false, problem: { kind: 'forbidden' } })
    const { unmount } = render(<SignDraft prescriptionId="rx1" onSigned={() => undefined} api={t.a} prescriber={false} />)
    expect(screen.queryByRole('heading', { name: 'Review and sign' })).toBeNull()
    expect(t.a.read).not.toHaveBeenCalled()
    unmount()
    await act(async () => {
      render(<SignDraft prescriptionId="rx1" onSigned={() => undefined} api={t.a} prescriber />)
    })
    await click('Sign and send')
    expect(screen.queryByRole('heading', { name: 'Review and sign' })).toBeNull()
  })
})
