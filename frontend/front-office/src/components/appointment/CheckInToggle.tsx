import { useRef, useState } from 'react'
import { Check, LogIn, Video } from 'lucide-react'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { useStoreValue } from '../../hooks/useStore'
import { useToast } from '../../hooks/useToast'
import { checkInAppointment, undoCheckIn } from '../../domain/actions'
import { checkInOnServer, isServerAppointment, loadAppointments, serverQueueStatus, undoCheckInOnServer } from '../../../shri-health/scheduling'
import { ApiError, newIdempotencyKey, problemMessage } from '../../../shri-health/client'
import { useCheckInRights } from '../../../shri-health/checkInRights'
import { todayKey } from '../../domain/time'
import type { Appointment } from '../../types/appointment'
import type { AppState } from '../../types/store'

function tokenStatusOf(state: AppState, visitId: string): string | null {
  return state.queueTokens.find((t) => t.visitId === visitId)?.status ?? null
}

/**
 * Check in, and take it back: a booking still to arrive shows "Check in";
 * once checked in it stays as a pressed "Checked in" that a second click
 * undoes — for a mistaken check-in — until the doctor calls the patient.
 * The medical assistant checks in too but never undoes (D139): for them the checked-in state is a
 * plain status; the other clinicians see no Check in (D67).
 */
export function CheckInToggle({
  appointment,
  patientName,
  pressedLabel,
}: {
  appointment: Appointment
  patientName?: string
  /** What the checked-in state reads as — "Waiting" where the list shows status. */
  pressedLabel?: string
}) {
  const { notify } = useToast()
  const tokenStatus = useStoreValue(tokenStatusOf, appointment.visitId ?? '')
  const tele = appointment.mode === 'Teleconsult'
  const rights = useCheckInRights()

  // A SHRI_HEALTH booking is checked in (or back) on the server first; Care Entry's own check-in
  // then adds the visit and the token, which the contract does not have.
  const server = isServerAppointment(appointment.appointmentId)
  const [busy, setBusy] = useState(false)
  // Kept while the same check-in is retried, so the server does it only once.
  const checkInKey = useRef<string | null>(null)

  async function run(action: () => string | undefined, done: string, before?: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    try {
      if (before) await before()
      const detail = action()
      notify(done, { detail })
    } catch (err) {
      notify('Could not do that', { tone: 'error', detail: problemMessage(err) })
      // 409: another desk changed this visit first; read today's bookings again so the row shows it.
      if (err instanceof ApiError && err.status === 409) void loadAppointments(todayKey(), 1).catch(() => undefined)
    } finally {
      setBusy(false)
    }
  }

  if (appointment.status === 'Confirmed') {
    // Where the list shows status (pressedLabel), the button was the status too: say it in words.
    if (!rights.checkIn) return pressedLabel ? <Badge tone="neutral" size="sm">Not arrived</Badge> : null
    return (
      <Button
        size="sm"
        disabled={busy}
        onClick={() =>
          void run(
            () => {
              const result = checkInAppointment(appointment.appointmentId)
              checkInKey.current = null
              return [`Queue no. ${result.tokenNumber}`, patientName].filter(Boolean).join(' · ')
            },
            tele ? 'Joined' : 'Checked in',
            server ? () => checkInOnServer(appointment.appointmentId, (checkInKey.current ??= newIdempotencyKey())) : undefined,
          )
        }
      >
        {tele ? <Video className="h-3.5 w-3.5" strokeWidth={1.75} /> : <LogIn className="h-3.5 w-3.5" strokeWidth={1.75} />}
        {tele ? 'Mark joined' : 'Check in'}
      </Button>
    )
  }

  // A server booking is "Waiting" by its server visit status, whichever desk or tab checked it in (gap 73).
  const queueStatus = server ? serverQueueStatus(appointment) : appointment.status === 'Checked-in' ? tokenStatus : null
  if (queueStatus === 'Waiting') {
    if (!rights.undo) {
      return (
        <Badge tone="stable" size="sm">
          {pressedLabel ?? (tele ? 'Joined' : 'Checked in')}
        </Badge>
      )
    }
    return (
      <Button
        size="sm"
        variant="secondary"
        aria-pressed
        title="Checked in by mistake? Click again to undo"
        disabled={busy}
        onClick={() =>
          void run(
            () => {
              // Checked in on another page there is no local visit to take back: read the day again instead.
              if (appointment.visitId) undoCheckIn(appointment.appointmentId)
              else void loadAppointments(todayKey(), 1).catch(() => undefined)
              return patientName ? `${patientName} · back to "to check in"` : 'Back to "to check in"'
            },
            'Check-in undone',
            // The contract asks why; this button is only for a check-in pressed by mistake.
            server ? () => undoCheckInOnServer(appointment.appointmentId, 'Checked in by mistake') : undefined,
          )
        }
      >
        <Check className="h-3.5 w-3.5" strokeWidth={2} />
        {pressedLabel ?? (tele ? 'Joined' : 'Checked in')}
      </Button>
    )
  }

  return null
}
