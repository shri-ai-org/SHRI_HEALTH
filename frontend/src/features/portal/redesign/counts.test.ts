import type { PortalAppointment, PortalLabResult, PortalMessageThreadSummary } from '../../../api/generated/model'
import { nextAppointments, recentResults, repliesWaiting, summarySentence, weeklyCounts } from './counts'

// Synthetic data only.
const now = new Date('2026-12-31T18:00:00Z')
const lab = (id: string, issuedAt: string, releaseStatus: 'available' | 'held' = 'available') => ({ id, releaseStatus, issuedAt }) as PortalLabResult
const thread = (id: string, status: 'open' | 'closed', lastMessageFrom: 'clinic' | 'patient') => ({ id, subject: id, status, lastMessageFrom, createdAt: '2026-12-01T00:00:00Z', lastMessageAt: '2026-12-30T00:00:00Z' }) as PortalMessageThreadSummary

const appt = (id: string, status: string, telehealth: boolean, endAt: string) => ({ id, status, telehealth, startAt: '2026-12-31T17:00:00Z', endAt }) as PortalAppointment

describe('redesign counts', () => {
  it('keeps a joinable video visit past its end until joining closes, and drops ended in-person visits', () => {
    const list = [appt('video-over', 'booked', true, '2026-12-31T17:30:00Z'), appt('checked-in', 'checked-in', true, '2026-12-31T17:30:00Z'), appt('video-closed', 'booked', true, '2026-12-31T16:30:00Z'), appt('office-over', 'booked', false, '2026-12-31T17:30:00Z')]
    expect(nextAppointments(list, now).map((a) => a.id)).toEqual(['video-over', 'checked-in'])
  })

  it('counts only released results filed in the last 30 days, newest first', () => {
    const list = [lab('old', '2026-11-20T00:00:00Z'), lab('held', '2026-12-29T00:00:00Z', 'held'), lab('a', '2026-12-20T00:00:00Z'), lab('b', '2026-12-30T00:00:00Z')]
    expect(recentResults(list, now).map((r) => r.id)).toEqual(['b', 'a'])
  })

  it('counts open conversations where the care team wrote last (there is no unread flag)', () => {
    expect(repliesWaiting([thread('a', 'open', 'clinic'), thread('b', 'open', 'patient'), thread('c', 'closed', 'clinic')]).map((t) => t.id)).toEqual(['a'])
  })

  it('puts results into weekly buckets, oldest first', () => {
    expect(weeklyCounts([lab('a', '2026-12-30T00:00:00Z'), lab('b', '2026-12-29T00:00:00Z'), lab('c', '2026-12-20T00:00:00Z')], now, 3)).toEqual([0, 1, 2])
  })

  it('says one plain sentence from what loaded, and never "nothing" after a failure', () => {
    expect(summarySentence({ appointmentsThisWeek: 1, recentResults: 2, replies: 1 })).toBe('1 visit this week · 2 recent results · 1 reply waiting')
    expect(summarySentence({ appointmentsThisWeek: 0, recentResults: 0, replies: 0 })).toBe('Nothing needs your attention right now.')
    expect(summarySentence({ failed: true })).toBe("Some of your information couldn't load. Try again in a moment.")
  })
})

describe('Visit summaries request', () => {
  it('reaches an appointment list that is already open, and is still there for the next one', async () => {
    const { onPastRequested, openPastNext, takePastNext } = await import('./pastTab')
    let heard = 0
    const stop = onPastRequested(() => (heard += 1))
    openPastNext()
    stop()
    expect(heard).toBe(1)
    expect(takePastNext()).toBe(true)
    expect(takePastNext()).toBe(false)
  })
})
