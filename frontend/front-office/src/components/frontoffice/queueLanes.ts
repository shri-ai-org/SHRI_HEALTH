import type { OutpatientRow } from '../../domain/outpatientSelectors'
import { statusOf } from '../outpatient/OutpatientList'
import type { Family } from '../v2/families'

/**
 * The redesign's queue board (VITE_FEATURE_FO_REDESIGN): today's outpatients in one lane per
 * status. The lanes use the status words already on main (OutpatientList.statusOf, rooming after
 * #914); nothing new is counted, and no status value or transition changes. Upcoming days, no-shows
 * and cancellations stay out of the board (the list below still shows them).
 */
export type LaneKey = 'check-in' | 'waiting' | 'ready' | 'in-room' | 'done'

export const LANES: readonly { key: LaneKey; title: string; family: Family; empty: string }[] = [
  { key: 'check-in', title: 'To check in', family: 'warn', empty: 'No one to check in.' },
  { key: 'waiting', title: 'Waiting for consultation', family: 'waiting', empty: 'No one is waiting.' },
  { key: 'ready', title: 'Ready for clinician', family: 'clinical', empty: 'No one is ready yet.' },
  { key: 'in-room', title: 'In room', family: 'clinical', empty: 'No one is in a room.' },
  { key: 'done', title: 'Completed', family: 'done', empty: 'No visits completed yet.' },
]

export function laneOf(row: OutpatientRow): LaneKey | null {
  switch (row.stage) {
    case 'to-check-in':
      return 'check-in'
    case 'waiting':
      return statusOf(row).label === 'Ready for clinician' ? 'ready' : 'waiting'
    case 'called':
    case 'in-room':
      return 'in-room'
    case 'done':
      return statusOf(row).label === 'Completed' ? 'done' : null
    default:
      return null
  }
}

export function lanesFor(rows: readonly OutpatientRow[]): Record<LaneKey, OutpatientRow[]> {
  const lanes: Record<LaneKey, OutpatientRow[]> = { 'check-in': [], waiting: [], ready: [], 'in-room': [], done: [] }
  for (const row of rows) {
    const lane = laneOf(row)
    if (lane) lanes[lane].push(row)
  }
  return lanes
}
