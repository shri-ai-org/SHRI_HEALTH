import { afterEach, describe, expect, it, vi } from 'vitest'

import { followUpChoice, INTERVALS, slotLabel } from './followUpSlots'

const listFollowUpSlots = vi.fn()
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({ listFollowUpSlots: (...a: unknown[]) => listFollowUpSlots(...a) }))

const slot = (startAt: string, overbook = false) => ({ startAt, endAt: startAt, providerId: 'pr', facilityId: 'f', overbook })

afterEach(() => listFollowUpSlots.mockReset())

describe('follow-up slots (#635 Stage 2)', () => {
  it('asks for the interval and preselects the first slot that is not an overbook', async () => {
    listFollowUpSlots.mockResolvedValue({ status: 200, data: { targetDate: '2027-01-04', timeZone: 'America/Los_Angeles', providerId: 'pr', facilityId: 'f',
      items: [slot('2027-01-04T16:00:00Z', true), slot('2027-01-04T17:30:00Z'), slot('2027-01-05T22:15:00Z')] } })
    const c = await followUpChoice('e1', INTERVALS[1]!)
    expect(listFollowUpSlots).toHaveBeenCalledWith('e1', { intervalValue: 2, intervalUnit: 'week', limit: 100 })
    expect(c.picked?.startAt).toBe('2027-01-04T17:30:00Z')
    expect(c.slots).toHaveLength(3)
  })

  it('offers daytime first when the schedule is open round the clock, and the night when that is all there is', async () => {
    const answer = (items: unknown[]) => ({ status: 200, data: { targetDate: 'd', timeZone: 'America/Los_Angeles', providerId: 'pr', facilityId: 'f', items } })
    const night = [slot('2027-01-28T08:00:00Z'), slot('2027-01-28T08:20:00Z')] // midnight and 12:20 AM
    listFollowUpSlots.mockResolvedValueOnce(answer([...night, slot('2027-01-28T15:59:00Z'), slot('2027-01-28T16:00:00Z'), slot('2027-01-29T02:00:00Z')]))
    expect((await followUpChoice('e1', INTERVALS[2]!)).slots.map((s) => s.startAt)).toEqual(['2027-01-28T16:00:00Z'])
    listFollowUpSlots.mockResolvedValueOnce(answer(night))
    expect((await followUpChoice('e1', INTERVALS[2]!)).picked?.startAt).toBe('2027-01-28T08:00:00Z')
  })

  it('has no pick when every slot is an overbook', async () => {
    listFollowUpSlots.mockResolvedValue({ status: 200, data: { targetDate: 'd', timeZone: 'America/Los_Angeles', providerId: 'pr', facilityId: 'f', items: [slot('2027-01-04T16:00:00Z', true)] } })
    expect((await followUpChoice('e1', INTERVALS[0]!)).picked).toBeUndefined()
  })

  it('labels a slot in the facility time zone, US style, 12-hour', () => {
    expect(slotLabel(slot('2027-01-04T17:30:00Z'), 'America/Los_Angeles')).toBe('Mon 01/04/2027 9:30 AM')
    expect(slotLabel(slot('2027-01-05T06:15:00Z'), 'America/Los_Angeles')).toBe('Mon 01/04/2027 10:15 PM')
  })
})
