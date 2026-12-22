/**
 * The consultation page's follow-up card (#635 Stage 2; Vimal 7884123226 point 4): interval chips
 * (1 wk, 2 wks, 1 mo, 3 mo) that ask for the next free slots of this visit's clinician, the first
 * free one picked, all shown in the facility's own time (D40). Booking stays with Sign & finish.
 */
import { listFollowUpSlots } from '../../src/api/generated/endpoints/encounters/encounters'
import type { ListFollowUpSlotsIntervalUnit, Slot } from '../../src/api/generated/model'

export interface Interval {
  key: string
  label: string
  value: number
  unit: ListFollowUpSlotsIntervalUnit
}

export const INTERVALS: readonly Interval[] = [
  { key: '1w', label: '1 wk', value: 1, unit: 'week' },
  { key: '2w', label: '2 wks', value: 2, unit: 'week' },
  { key: '1m', label: '1 mo', value: 1, unit: 'month' },
  { key: '3m', label: '3 mo', value: 3, unit: 'month' },
]

export interface FollowUpChoice {
  targetDate: string
  timeZone: string
  slots: Slot[]
  /** The first slot that isn't an overbook; preselected so one click books it at Sign & finish. */
  picked?: Slot
}

export async function followUpChoice(encounterId: string, interval: Interval, limit = 3): Promise<FollowUpChoice> {
  const res = await listFollowUpSlots(encounterId, { intervalValue: interval.value, intervalUnit: interval.unit, limit })
  if (res.status !== 200) throw new Error('The follow-up times could not be read')
  const { targetDate, timeZone, items } = res.data
  return { targetDate, timeZone, slots: items, picked: items.find((s) => !s.overbook) }
}

/** "Mon 01/04/2027 9:00 AM" in the facility's time zone. */
export function slotLabel(slot: Slot, timeZone: string): string {
  const at = new Date(slot.startAt)
  const day = new Intl.DateTimeFormat('en-US', { timeZone, weekday: 'short' }).format(at)
  const date = new Intl.DateTimeFormat('en-US', { timeZone, month: '2-digit', day: '2-digit', year: 'numeric' }).format(at)
  const time = new Intl.DateTimeFormat('en-US', { timeZone, hour: 'numeric', minute: '2-digit', hour12: true }).format(at)
  return `${day} ${date} ${time}`
}
