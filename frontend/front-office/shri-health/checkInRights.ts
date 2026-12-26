// Who may check a patient in at the desk, and who may take a check-in back (D139, #635 section B
// item 1). The server decides (appointments:check-in for FD, MA and ADM; undo-check-in for FD and
// ADM only); the screen only hides what would be refused. The other clinicians stay read-only on
// appointments (D67), so they see the visit's state but no button.
import { useSession } from '../../src/api/session'

export interface CheckInRights {
  /** "Check in" on a booking that hasn't arrived. */
  checkIn: boolean
  /** The pressed "Checked in" that a second click undoes, for a check-in made by mistake. */
  undo: boolean
}

const CHECK_IN = new Set(['FD', 'MA', 'ADM'])
const UNDO = new Set(['FD', 'ADM'])

export function checkInRightsFor(roles: readonly string[]): CheckInRights {
  return { checkIn: roles.some((r) => CHECK_IN.has(r)), undo: roles.some((r) => UNDO.has(r)) }
}

/** The signed-in user's rights. Before a session is read (the sample desk), the desk's own. */
export function useCheckInRights(): CheckInRights {
  const { state } = useSession()
  if (state.status !== 'signed-in') return { checkIn: true, undo: true }
  return checkInRightsFor(state.session.user.roles)
}
