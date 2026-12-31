import type { PortalLabResult, PortalMessageThreadSummary } from '../../../api/generated/model'
import { recentResults, repliesWaiting, summarySentence, weeklyCounts } from './counts'

// Synthetic data only.
const now = new Date('2026-12-31T18:00:00Z')
const lab = (id: string, issuedAt: string, releaseStatus: 'available' | 'held' = 'available') => ({ id, releaseStatus, issuedAt }) as PortalLabResult
const thread = (id: string, status: 'open' | 'closed', lastMessageFrom: 'clinic' | 'patient') => ({ id, subject: id, status, lastMessageFrom, createdAt: '2026-12-01T00:00:00Z', lastMessageAt: '2026-12-30T00:00:00Z' }) as PortalMessageThreadSummary

describe('redesign counts', () => {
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
