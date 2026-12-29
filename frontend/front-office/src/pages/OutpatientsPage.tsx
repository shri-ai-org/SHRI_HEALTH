import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import {
  Activity,
  BedDouble,
  CalendarClock,
  CalendarDays,
  CalendarPlus,
  CheckCircle2,
  DoorOpen,
  LogIn,
  MoreHorizontal,
  UserCheck,
  UserX,
  X,
  LogOut,
} from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { AppointmentIllustration } from '../components/ui/illustrations/AppointmentIllustration'
import { Badge } from '../components/ui/Badge'
import { Card } from '../components/ui/Card'
import { Button } from '../components/ui/Button'
import { Alert } from '../components/ui/Alert'
import { StatFilter } from '../components/ui/StatFilter'
import type { StatFilterItem } from '../components/ui/StatFilter'
import { OutpatientList } from '../components/outpatient/OutpatientList'
import { BookingDialog } from '../components/appointment/BookingDialog'
import { PatientsTabs } from '../components/patient/PatientsTabs'
import { useStoreValue } from '../hooks/useStore'
import { useNow } from '../hooks/useNow'
import { useToast } from '../hooks/useToast'
import { useFlow } from '../flows/useFlow'
import { getState } from '../domain/store'
import { getBillsForAppointment, getProviderById } from '../domain/selectors'
import { OUTPATIENT_FILTERS, getOutpatients } from '../domain/outpatientSelectors'
import type { OutpatientFilter, OutpatientRow } from '../domain/outpatientSelectors'
import { markNoShow } from '../domain/actions'
import { CheckInToggle } from '../components/appointment/CheckInToggle'
import { todayKey } from '../domain/time'
import { isServerAppointment, loadAppointments, markNoShowOnServer } from '../../shri-health/scheduling'
import { problemMessage } from '../../shri-health/client'
import { inpatientsOn } from '../../shri-health/indiaFeatures'
import { useMayRoom } from '../../shri-health/rooming'
import { strokeFlowsheetOn } from '../../shri-health/strokeFlowsheet'
import { REAL_API } from '../../shri-health/client'
import { CurrencyIcon } from '../utils/billing'

function readFilter(value: string | null): OutpatientFilter {
  return OUTPATIENT_FILTERS.includes(value as OutpatientFilter) ? (value as OutpatientFilter) : 'today'
}

const EMPTY_TITLE: Record<OutpatientFilter, string> = {
  today: 'No outpatients today',
  'check-in': 'Everyone booked has arrived',
  waiting: 'Nobody is waiting',
  'with-doctor': 'Nobody is with a doctor',
  done: 'Nobody seen yet today',
  upcoming: 'Nothing booked ahead',
}

/**
 * Patients › Outpatients — from booking to the doctor's room: today's bookings
 * at their stage, and the bookings ahead. Each figure is also
 * the filter for the list under it.
 *
 * Call / In room / Complete are the doctor's room's steps — they live here
 * because the desk has to see them; the desk's own step is Check in.
 */
export function OutpatientsPage() {
  const mayRoom = useMayRoom()
  const location = useLocation()
  const navigate = useNavigate()
  const now = useNow(15000)
  const { notify } = useToast()
  const { openFlow } = useFlow()
  const [error, setError] = useState<string | null>(null)
  // The booking whose reschedule-or-cancel dialog is open.
  const [dialog, setDialog] = useState<{ appointmentId: string; startWith: 'choose' | 'cancel' } | null>(null)

  const query = new URLSearchParams(location.search)
  const filter = readFilter(query.get('filter'))
  const providerId = query.get('provider') ?? ''
  const provider = useStoreValue(getProviderById, providerId)
  const today = todayKey(new Date(now))
  const { rows, counts } = useStoreValue(getOutpatients, now, filter, false, providerId)

  const [loadError, setLoadError] = useState<string | null>(null)
  // Today's SHRI_HEALTH bookings, read again on each tick of the clock (15 s), so a booking or
  // check-in made at another desk shows here too.
  useEffect(() => {
    let live = true
    loadAppointments(today, 1)
      .then(() => live && setLoadError(null))
      .catch((err: unknown) => live && setLoadError(problemMessage(err)))
    return () => {
      live = false
    }
  }, [today, now])

  // Filters are views of this page, not places — they don't fill history.
  function setParam(key: string, value: string | null) {
    const next = new URLSearchParams(location.search)
    if (value === null) next.delete(key)
    else next.set(key, value)
    navigate({ search: `?${next.toString()}` }, { replace: true })
  }

  async function run(action: () => void, done: string, detail?: string, before?: () => Promise<void>) {
    setError(null)
    try {
      if (before) await before()
      action()
      notify(done, { detail })
    } catch (err) {
      const message = problemMessage(err)
      setError(message)
      notify('Could not do that', { tone: 'error', detail: message })
    }
  }

  function actionsFor(row: OutpatientRow) {
    const name = row.patient?.name
    // Admit (India's inpatient flow): hidden with the SHRI_HEALTH API (US display change, 2026-11-04).
    const checkOutButton = (appointmentId: string) => (
      <Button size="sm" variant="secondary" onClick={() => openFlow('checkout', { appointment: appointmentId })}>
        <LogOut className="h-3.5 w-3.5" strokeWidth={1.75} />
        Check out
      </Button>
    )
    // The stroke flowsheet at any step of an open visit and as often as needed: checked in, roomed or
    // with the provider, until check-out (Vimal, 22 Dec, #635 section B item 2; the server refuses
    // after check-out). Rooming isn't required.
    const flowsheetButton = (appointmentId: string) =>
      mayRoom && strokeFlowsheetOn() ? (
        <Button size="sm" variant="secondary" onClick={() => openFlow('stroke-flowsheet', { appointment: appointmentId })}>
          <Activity className="h-3.5 w-3.5" strokeWidth={1.75} />
          Stroke flowsheet
        </Button>
      ) : null
    const admit = row.patient && inpatientsOn() ? (
      <Button size="sm" variant="secondary" onClick={() => openFlow('admit', { uhid: row.patient!.patientId })}>
        <BedDouble className="h-3.5 w-3.5" strokeWidth={1.75} />
        Admit
      </Button>
    ) : null
    const token = row.token
    switch (row.stage) {
      case 'to-check-in': {
        const appointment = row.appointment!
        if (appointment.status !== 'Confirmed') {
          const bill = getBillsForAppointment(getState(), appointment.appointmentId)[0]
          // Paid at the billing counter; check-in opens once it is received.
          return bill ? (
            <Button size="sm" variant="secondary" onClick={() => navigate(`/payments/${bill.paymentId}`)}>
              <CurrencyIcon className="h-3.5 w-3.5" strokeWidth={1.75} />
              View bill
            </Button>
          ) : null
        }
        return (
          <>
            {row.canMarkNoShow ? (
              <Button size="sm" variant="secondary" onClick={() =>
                  void run(
                    () => markNoShow(appointment.appointmentId),
                    'Marked as no-show',
                    `${name} · fee kept`,
                    isServerAppointment(appointment.appointmentId) ? () => markNoShowOnServer(appointment.appointmentId) : undefined,
                  )
                }>
                <UserX className="h-3.5 w-3.5" strokeWidth={1.75} />
                No-show
              </Button>
            ) : null}
            <CheckInToggle appointment={appointment} patientName={name} />
            <Button
              size="sm"
              variant="ghost"
              aria-label={`Reschedule or cancel ${name ?? 'this booking'}`}
              title="Reschedule or cancel"
              onClick={() => setDialog({ appointmentId: appointment.appointmentId, startWith: 'choose' })}
            >
              <MoreHorizontal className="h-4 w-4" strokeWidth={1.75} />
            </Button>
          </>
        )
      }
      case 'waiting':
        // SHRI_HEALTH: a server booking checked in anywhere is waiting here too (its place comes from
        // the server, gap 73); the medical assistant rooms it from this row (demo step 6).
        if (REAL_API && row.appointment && isServerAppointment(row.appointment.appointmentId)) {
          const appointmentId = row.appointment.appointmentId
          // Roomed: waiting for the doctor in a room, so no undo and no second rooming (gap 78).
          // Check-out opens from here too: no screen records "with provider" (the doctor goes
          // straight to the visit), and the API checks out any checked-in visit (D98), so the desk
          // must not wait for a step nobody records (demo run check, 13 Nov).
          if (row.appointment.serverVisitStatus === 'roomed') {
            return (
              <>
                <Badge tone="teal" className="px-2">
                  Ready for clinician
                </Badge>
                {flowsheetButton(appointmentId)}
                {checkOutButton(appointmentId)}
              </>
            )
          }
          return (
            <>
              <CheckInToggle appointment={row.appointment} patientName={name} />
              {mayRoom ? (
                <Button size="sm" onClick={() => openFlow('rooming', { appointment: appointmentId })}>
                  <DoorOpen className="h-3.5 w-3.5" strokeWidth={1.75} />
                  Room patient
                </Button>
              ) : null}
              {flowsheetButton(appointmentId)}
            </>
          )
        }
        return token ? (
          <>
            {admit}
            {/* A mistaken check-in can be taken back until the patient is called. */}
            {row.appointment ? <CheckInToggle appointment={row.appointment} patientName={name} /> : null}
          </>
        ) : null
      case 'called':
        return admit
      case 'in-room':
        // On the server a visit is "done" only once checked out (VisitStatus has no "ready" state),
        // so check-out opens from the room (SCREEN_PORT gap 53).
        if (REAL_API) {
          return row.appointment ? (
            <>
              {flowsheetButton(row.appointment.appointmentId)}
              {checkOutButton(row.appointment.appointmentId)}
            </>
          ) : null
        }
        return token ? <>{admit}</> : null
      case 'done':
        // Admission is usually advised in the doctor's room.
        return token?.status === 'Completed' || row.appointment?.status === 'Completed' ? (
          <>
            {admit}
            {/* Check-out (D98): the follow-up, the after-visit summary, then Check out. */}
            {row.appointment && !REAL_API ? checkOutButton(row.appointment.appointmentId) : null}
          </>
        ) : null
      case 'upcoming':
        return row.appointment ? (
          <>
            <Button size="sm" variant="secondary" onClick={() => openFlow('reschedule', { appointment: row.appointment!.appointmentId })}>
              <CalendarClock className="h-3.5 w-3.5" strokeWidth={1.75} />
              Reschedule
            </Button>
            <Button size="sm" variant="ghost" className="text-critical-fg" onClick={() => setDialog({ appointmentId: row.appointment!.appointmentId, startWith: 'cancel' })}>
              Cancel
            </Button>
          </>
        ) : null
    }
  }

  const items: StatFilterItem<OutpatientFilter>[] = [
    { key: 'today', label: 'Today', value: counts.today, tone: 'info', icon: CalendarClock },
    { key: 'check-in', label: 'To check in', value: counts['check-in'], tone: 'warning', icon: LogIn },
    { key: 'waiting', label: 'Waiting for consultation', value: counts.waiting, tone: 'purple', icon: UserCheck },
    { key: 'with-doctor', label: 'With doctor', value: counts['with-doctor'], tone: 'teal', icon: DoorOpen },
    { key: 'done', label: 'Done today', value: counts.done, tone: 'stable', icon: CheckCircle2 },
    { key: 'upcoming', label: 'Upcoming', value: counts.upcoming, tone: 'indigo', icon: CalendarDays },
  ]

  return (
    <div>
      <PageHeader
        title="Patients"
        illustration={<AppointmentIllustration className="h-8 w-8" />}
        illustrationTone="info"
        tabs={<PatientsTabs />}
        actions={
          <Button size="sm" onClick={() => openFlow('schedule')}>
            <CalendarPlus className="h-3.5 w-3.5" strokeWidth={1.75} />
            Schedule Appointment
          </Button>
        }
      />

      <div className="flex flex-col gap-5 mt-4 sm:mt-5">
        <StatFilter
          label="Show outpatients"
          items={items}
          selected={filter}
          onSelect={(next) => setParam('filter', next)}
          columns="sm:grid-cols-3 xl:grid-cols-6"
        />

        <div className="flex flex-wrap items-center gap-2">
          {provider ? (
            <span className="inline-flex min-h-11 max-w-full items-center gap-1 rounded-full border border-primary-600 bg-primary-50 pl-3.5 pr-0.5 text-sm font-semibold text-primary-text">
              {provider.name}
              <button
                type="button"
                onClick={() => setParam('provider', null)}
                aria-label={`Show every doctor, not only ${provider.name}`}
                className="focus-ring tap-target shrink-0 rounded-full hover:bg-surface-2"
              >
                <X className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
              </button>
            </span>
          ) : null}
        </div>

        {error ? <Alert tone="warning">{error}</Alert> : null}
        {loadError ? <Alert tone="warning">{`Today's bookings could not be read from the server: ${loadError}`}</Alert> : null}

        <Card accentTone="info">
          <OutpatientList
            rows={rows}
            today={today}
            onOpenPatient={(patientId) => navigate(`/patients/${patientId}`)}
            renderActions={actionsFor}
            emptyTitle={EMPTY_TITLE[filter]}
          />
        </Card>
      </div>

      {dialog ? (
        <BookingDialog
          key={`${dialog.appointmentId}|${dialog.startWith}`}
          appointmentId={dialog.appointmentId}
          startWith={dialog.startWith}
          onClose={() => setDialog(null)}
          onReschedule={(appointmentId) => {
            // The dialog closes before the flow opens over the page.
            setDialog(null)
            openFlow('reschedule', { appointment: appointmentId })
          }}
        />
      ) : null}
    </div>
  )
}
