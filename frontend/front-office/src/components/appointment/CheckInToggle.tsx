import { useRef, useState } from 'react'
import { Check, LogIn, Video, Undo2 } from 'lucide-react'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { useStoreValue } from '../../hooks/useStore'
import { useToast } from '../../hooks/useToast'
import { checkInAppointment, undoCheckIn } from '../../domain/actions'
import { checkInOnServer, isServerAppointment, loadAppointments, needsSelfPayChoice, serverQueueStatus, undoCheckInOnServer } from '../../../shri-health/scheduling'
import { ApiError, newIdempotencyKey, problemMessage } from '../../../shri-health/client'
import { useCheckInRights } from '../../../shri-health/checkInRights'
import { todayKey } from '../../domain/time'
import type { Appointment } from '../../types/appointment'
import type { AppState } from '../../types/store'
import type { ButtonVariant } from '../ui/Button'
import { foRedesignOn } from '../../../shri-health/foRedesign'

const V2 = foRedesignOn()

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
  variant,
  size = 'sm',
}: {
  appointment: Appointment
  patientName?: string
  /** What the checked-in state reads as — "Waiting" where the list shows status. */
  pressedLabel?: string
  /** The Check in button's look (the redesign marks only the next row's as primary). */
  variant?: ButtonVariant
  /** The Check in button's size (the redesign's Next patient card uses a large one). */
  size?: 'sm' | 'lg'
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
  // No insurance on file: the server refused the check-in until the desk chooses self-pay.
  const [askSelfPay, setAskSelfPay] = useState(false)

  async function run(action: () => string | undefined, done: string, before?: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    try {
      if (before) await before()
      const detail = action()
      notify(done, { detail })
    } catch (err) {
      if (needsSelfPayChoice(err)) {
        // The server replays a stored 422 for the same key, so a retry after adding insurance needs a new one.
        checkInKey.current = null
        setAskSelfPay(true)
        return
      }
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
    const checkIn = (selfPay: boolean) =>
      void run(
        () => {
          const result = checkInAppointment(appointment.appointmentId)
          checkInKey.current = null
          // With insurance the server queued the eligibility check (D15); say so with the queue number.
          return [`Queue no. ${result.tokenNumber}`, patientName, server && !selfPay ? 'Insurance check started' : selfPay ? 'Self-pay' : null].filter(Boolean).join(' · ')
        },
        tele ? 'Joined' : 'Checked in',
        // Self-pay is a different request, so it gets its own Idempotency-Key.
        server ? () => checkInOnServer(appointment.appointmentId, selfPay ? newIdempotencyKey() : (checkInKey.current ??= newIdempotencyKey()), { selfPay }) : undefined,
      )
    return (
      <>
        <Button size={size} variant={variant} disabled={busy} onClick={() => checkIn(false)} className={V2 && variant === 'ghost' ? 'min-h-11! text-sm! font-semibold' : undefined}>
          {tele ? <Video className="h-3.5 w-3.5" strokeWidth={1.75} /> : <LogIn className="h-3.5 w-3.5" strokeWidth={1.75} />}
          {tele ? 'Mark joined' : 'Check in'}
        </Button>
        <Modal
          open={askSelfPay}
          onClose={() => setAskSelfPay(false)}
          title="Check in as self-pay?"
          footer={
            <>
              <Button size="sm" variant="secondary" onClick={() => setAskSelfPay(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                disabled={busy}
                onClick={() => {
                  setAskSelfPay(false)
                  checkIn(true)
                }}
              >
                Check in as self-pay
              </Button>
            </>
          }
        >
          <p className="text-sm text-ink">{patientName ? `${patientName} has` : 'This patient has'} no active insurance on file. Check in as self-pay, or cancel and add the insurance first.</p>
        </Modal>
      </>
    )
  }

  // A server booking is "Waiting" by its server visit status, whichever desk or tab checked it in (gap 73).
  const queueStatus = server ? serverQueueStatus(appointment) : appointment.status === 'Checked-in' ? tokenStatus : null
  if (queueStatus === 'Waiting') {
    if (!rights.undo) {
      // The redesign: the row's own status already says it, so no second badge here.
      if (V2 && pressedLabel) return null
      return (
        <Badge tone="stable" size="sm">
          {pressedLabel ?? (tele ? 'Joined' : 'Checked in')}
        </Badge>
      )
    }
    return (
      <Button
        size="sm"
        // The redesign names the control by what it does (undo a mistaken check-in), as a quiet
        // text action; main shows it as the pressed state of Check in.
        variant={V2 ? 'ghost' : 'secondary'}
        aria-pressed={V2 ? undefined : true}
        className={V2 ? 'min-h-11! text-sm! font-semibold' : undefined}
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
        {V2 ? <Undo2 className="h-3.5 w-3.5" strokeWidth={2} /> : <Check className="h-3.5 w-3.5" strokeWidth={2} />}
        {V2 ? 'Undo check-in' : (pressedLabel ?? (tele ? 'Joined' : 'Checked in'))}
      </Button>
    )
  }

  return null
}
