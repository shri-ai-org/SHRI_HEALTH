import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Slot } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { FollowUpCard } from './FollowUpCard'

const listFollowUpSlots = vi.fn()
vi.mock('../../../../src/api/generated/endpoints/encounters/encounters', () => ({ listFollowUpSlots: (...a: unknown[]) => listFollowUpSlots(...a) }))

const slot = (startAt: string, overbook = false) => ({ startAt, endAt: startAt, providerId: 'pr', facilityId: 'f', overbook })
const ok = (items: Slot[]) => ({ status: 200, data: { targetDate: '2027-01-04', timeZone: 'America/Los_Angeles', providerId: 'pr', facilityId: 'f', items } })
let last: Slot | undefined

function Host({ signed = false }: { signed?: boolean }) {
  const [picked, setPicked] = useState<Slot | undefined>()
  last = picked
  return <FollowUpCard encounterId="e1" picked={picked} onPick={setPicked} readOnly={signed} />
}

afterEach(() => { cleanup(); listFollowUpSlots.mockReset(); last = undefined })

describe('FollowUpCard (#635 Stage 2)', () => {
  it('asks for 2 wks, preselects the first free time, and lets the doctor pick another', async () => {
    listFollowUpSlots.mockResolvedValue(ok([slot('2027-01-04T16:00:00Z', true), slot('2027-01-04T17:30:00Z'), slot('2027-01-05T22:15:00Z')]))
    render(<Host />)
    fireEvent.click(screen.getByRole('button', { name: '2 wks' }))
    expect(await screen.findByRole('radio', { name: 'Mon 01/04/2027 9:30 AM' })).toHaveProperty('ariaChecked', 'true')
    expect(last?.startAt).toBe('2027-01-04T17:30:00Z')
    fireEvent.click(screen.getByRole('radio', { name: 'Tue 01/05/2027 2:15 PM' }))
    expect(last?.startAt).toBe('2027-01-05T22:15:00Z')
    expect(screen.getByText('Booked when you sign')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('says when there are no free times, and offers Try again on a failure', async () => {
    listFollowUpSlots.mockResolvedValueOnce(ok([]))
    render(<Host />)
    fireEvent.click(screen.getByRole('button', { name: '1 wk' }))
    expect(await screen.findByText(/No free times around 1 wk/)).toBeTruthy()
    listFollowUpSlots.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(ok([slot('2027-01-04T17:30:00Z')]))
    fireEvent.click(screen.getByRole('button', { name: '1 mo' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('radio', { name: 'Mon 01/04/2027 9:30 AM' })).toBeTruthy()
  })

  it('says when the follow-up is once the visit is signed', async () => {
    listFollowUpSlots.mockResolvedValue(ok([slot('2027-01-04T17:30:00Z')]))
    const { rerender } = render(<Host />)
    fireEvent.click(screen.getByRole('button', { name: '2 wks' }))
    await screen.findByRole('radio')
    rerender(<Host signed />)
    expect(screen.getByText(/Booked for Mon 01\/04\/2027 9:30 AM/)).toBeTruthy()
  })

  it('books nothing more on a signed visit', async () => {
    render(<FollowUpCard encounterId="e1" picked={undefined} onPick={() => undefined} readOnly />)
    expect(screen.getByText(/This visit is signed/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: '2 wks' })).toBeNull()
    expect(await axeViolations()).toEqual([])
  })
})
