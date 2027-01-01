import type { PortalAppointment, PortalLabResult, PortalMedication, PortalMessageThreadSummary } from '../../../api/generated/model'
import { isJoinableVideoVisit } from '../videoVisit'

/*
 * The redesign's counts, from data the portal already reads. None of them claims more than the API
 * says: results have no "seen" flag, so they are "recent" (filed in the last 30 days), and message
 * threads have no unread flag, so a thread "waits for you" when the care team wrote last.
 */

export const RECENT_DAYS = 30
const DAY = 24 * 60 * 60 * 1000

/** When a result was filed: issued, else taken. */
export function filedAt(r: PortalLabResult): string | undefined {
  return r.issuedAt ?? r.effectiveAt
}

/** Released results filed in the last `days` days, newest first. */
export function recentResults(results: PortalLabResult[], now: Date, days = RECENT_DAYS): PortalLabResult[] {
  const from = now.getTime() - days * DAY
  return results
    .filter((r) => r.releaseStatus === 'available')
    .filter((r) => {
      const at = filedAt(r)
      return at !== undefined && Date.parse(at) >= from && Date.parse(at) <= now.getTime()
    })
    .sort((a, b) => (filedAt(b) ?? '').localeCompare(filedAt(a) ?? ''))
}

/** Open conversations where the care team wrote last. */
export function repliesWaiting(threads: PortalMessageThreadSummary[]): PortalMessageThreadSummary[] {
  return threads.filter((t) => t.status === 'open' && t.lastMessageFrom === 'clinic').sort((a, b) => b.lastMessageAt.localeCompare(a.lastMessageAt))
}

export function activeMedications(meds: PortalMedication[]): PortalMedication[] {
  return meds.filter((m) => m.status === 'active')
}

/**
 * Booked (or checked-in video) appointments from now on, soonest first. A video visit the patient
 * can still join stays past its end, until joining closes (60 minutes after), so a dropped call
 * keeps its way back in.
 */
export function nextAppointments(upcoming: PortalAppointment[], now: Date): PortalAppointment[] {
  return upcoming
    .filter((a) => isJoinableVideoVisit(a, now) || (a.status === 'booked' && Date.parse(a.endAt) >= now.getTime()))
    .sort((a, b) => a.startAt.localeCompare(b.startAt))
}

/** Within the next seven days. */
export function thisWeek(list: PortalAppointment[], now: Date): PortalAppointment[] {
  return list.filter((a) => Date.parse(a.startAt) < now.getTime() + 7 * DAY)
}

/** Results filed per week over the last `weeks` weeks, oldest first (the tile's dotted trend). */
export function weeklyCounts(results: PortalLabResult[], now: Date, weeks = 8): number[] {
  const counts = Array.from({ length: weeks }, () => 0)
  for (const r of results) {
    if (r.releaseStatus !== 'available') continue
    const at = filedAt(r)
    if (!at) continue
    const ago = Math.floor((now.getTime() - Date.parse(at)) / (7 * DAY))
    if (ago >= 0 && ago < weeks) counts[weeks - 1 - ago] = (counts[weeks - 1 - ago] ?? 0) + 1
  }
  return counts
}

/** "Good morning" by the device's hour. */
export function greeting(now: Date): string {
  const h = now.getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export function firstName(displayName: string): string {
  return displayName.trim().split(/\s+/)[0] ?? displayName
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

/**
 * The one plain line under the greeting, from the parts that loaded, in a compact form so it never
 * wraps to leave one word alone: "2 visits this week · 2 recent results · 1 reply waiting".
 */
export function summarySentence(parts: { appointmentsThisWeek?: number; recentResults?: number; replies?: number; failed?: boolean }): string {
  const said: string[] = []
  if (parts.appointmentsThisWeek) said.push(plural(parts.appointmentsThisWeek, 'visit this week', 'visits this week'))
  if (parts.recentResults) said.push(plural(parts.recentResults, 'recent result', 'recent results'))
  if (parts.replies) said.push(plural(parts.replies, 'reply waiting', 'replies waiting'))
  if (said.length === 0) return parts.failed ? "Some of your information couldn't load. Try again in a moment." : 'Nothing needs your attention right now.'
  return said.join(' · ')
}
