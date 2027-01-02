import { REAL_API } from '../../shri-health/client'
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { UserRound } from 'lucide-react'
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion'
import { cn } from '../utils/cn'
import { PageHeader } from '../components/layout/PageHeader'
import { Card, CardBody } from '../components/ui/Card'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/EmptyState'
import { PatientHeader } from '../components/patient/PatientHeader'
import { LoadFailed } from '../components/flow/LoadFailed'
import { PatientTimeline } from '../components/patient/PatientTimeline'
import { PatientBillingCard } from '../components/patient/PatientBillingCard'
import { CurrentAdmissionCard } from '../components/patient/CurrentAdmissionCard'
import { AbhaRecordsCard } from '../components/patient/AbhaRecordsCard'
import { BookingDialog } from '../components/appointment/BookingDialog'
import { useStoreValue } from '../hooks/useStore'
import { useNow } from '../hooks/useNow'
import { useCountPatientOpen } from '../hooks/useCountPatientOpen'
import { useFlow } from '../flows/useFlow'
import { getAppointmentById, getPatientById, getToday } from '../domain/selectors'
import { getState } from '../domain/store'
import { cancelAppointment } from '../domain/actions'
import { useToast } from '../hooks/useToast'
import { getPatientHeader, getPatientTimeline } from '../domain/patientSelectors'
import { isApiPatientId, loadPatient } from '../../shri-health/patients'
import { ApiError, problemMessage } from '../../shri-health/client'
import { loadPatientAppointments } from '../../shri-health/scheduling'

/**
 * The patient's hub. Everything the front desk does for a patient starts
 * here — Schedule, Admit or Discharge, Billing — and runs
 * over this page, which is back the moment the task is done. Deliberately
 * non-clinical: identity, contact, money, where they are admitted, and what
 * has happened at the desk.
 */
export function PatientProfilePage() {
  const { uhid } = useParams<{ uhid: string }>()
  const navigate = useNavigate()
  const { openFlow } = useFlow()
  const { notify } = useToast()
  const now = useNow(60000)
  const today = useStoreValue(getToday)

  const patient = useStoreValue(getPatientById, uhid ?? '')
  // A SHRI_HEALTH patient: the full record (registration time, phone, email, address), not only the
  // search summary the page may have been opened from (SCREEN_PORT gap 45).
  // Its read on a cold open: loading, refused for a restricted chart (D107 leaves the desk only
  // check-in, check-out and declining a follow-up), or failed.
  const [readState, setReadState] = useState<{ uhid: string; state: 'loading' | 'restricted' | 'failed' | 'done'; message?: string } | null>(null)
  // A failed read of the bookings is said as such, never shown as a patient with no visits.
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [historyTry, setHistoryTry] = useState(0)
  useEffect(() => {
    if (uhid && isApiPatientId(uhid)) {
      setReadState({ uhid, state: 'loading' })
      loadPatient(uhid)
        .then(() => setReadState({ uhid, state: 'done' }))
        .catch((err: unknown) =>
          setReadState(
            err instanceof ApiError && err.problem.code === 'break-glass-required'
              ? { uhid, state: 'restricted' }
              : { uhid, state: err instanceof ApiError && err.status === 404 ? 'done' : 'failed', message: problemMessage(err) },
          ),
        )
    }
  }, [uhid])
  // Its bookings too: the Visit History, from listPatientAppointments.
  useEffect(() => {
    if (!uhid || !isApiPatientId(uhid)) return
    let live = true
    setHistoryError(null)
    void loadPatientAppointments(uhid).catch((err: unknown) => live && setHistoryError(problemMessage(err)))
    return () => {
      live = false
    }
  }, [uhid, historyTry])
  useCountPatientOpen(patient?.patientId)
  const header = useStoreValue(getPatientHeader, uhid ?? '', now)
  const timeline = useStoreValue(getPatientTimeline, uhid ?? '')
  // The paid booking whose cancel dialog is open (who can't make it decides any refund).
  const [cancelling, setCancelling] = useState<string | null>(null)
  // Payment History is shown on demand; the timeline has the page to itself otherwise.
  const [paymentsOpen, setPaymentsOpen] = useState(false)

  // Nothing paid yet, so nothing to refund: cancelled at once, its bill withdrawn.
  function cancelUnpaid(appointmentId: string) {
    try {
      cancelAppointment({ appointmentId, by: 'Patient', note: 'Cancelled at the desk before payment' })
      notify('Appointment cancelled')
    } catch (err) {
      notify(err instanceof Error ? err.message : String(err), { tone: 'error' })
    }
  }

  const read = readState?.uhid === uhid ? readState : null
  if (read?.state === 'restricted' || (!patient && read && read.state !== 'done')) {
    const restricted = read.state === 'restricted'
    return (
      <div>
        <PageHeader title={restricted ? 'Restricted chart' : read.state === 'loading' ? 'Patient' : 'Patient not opened'} />
        <div className="mt-5 sm:mt-6">
          <Card accentTone="teal" className="max-w-xl">
            <CardBody>
              <EmptyState
                icon={UserRound}
                title={restricted ? 'Restricted chart: the care team can open it' : read.state === 'loading' ? 'Opening the patient…' : 'The patient could not be opened'}
                description={
                  restricted
                    ? 'Check-in and check-out still work from Outpatients.'
                    : read.state === 'failed'
                      ? read.message
                      : undefined
                }
                action={read.state === 'loading' ? undefined : <Button size="sm" onClick={() => navigate('/patients')}>Patients</Button>}
              />
            </CardBody>
          </Card>
        </div>
      </div>
    )
  }

  if (!patient) {
    return (
      <div>
        <PageHeader title="Patient not found" />
        <div className="mt-5 sm:mt-6">
          <Card accentTone="teal" className="max-w-xl">
            <CardBody>
              <EmptyState
                icon={UserRound}
                title="No such patient"
                action={<Button size="sm" onClick={() => navigate('/patients')}>Patients</Button>}
              />
            </CardBody>
          </Card>
        </div>
      </div>
    )
  }


  // ABHA is India's health ID: its records card is never shown with the SHRI_HEALTH API (D11).
  const hasAbha = !REAL_API && Boolean(patient.abhaId)
  const twoColumns = paymentsOpen || hasAbha

  return (
    <div>
      <PatientHeader
        patient={patient}
        summary={header}
        actions={{
          schedule: () => openFlow('schedule', { uhid: patient.patientId }),
          admit: () => openFlow('admit', { uhid: patient.patientId }),
          discharge: () => openFlow('discharge', { uhid: patient.patientId }),
          togglePayments: () => setPaymentsOpen((open) => !open),
          insurance: () => navigate(`/patients/${patient.patientId}/insurance`),
        }}
        paymentsOpen={paymentsOpen}
      />

      {/* The timeline (with the admission, when there is one) sits in the centre. Payment History
          opens on demand from the header: the timeline slides left and the bills open on the right. */}
      {/* The timeline (with the admission, when there is one) on the left. On the right: the ABHA
          records, when an ABHA is linked — and Payment History, opened from the header, above them,
          pushing the records down; closing it brings them back up. With neither, the timeline is centred. */}
      <LayoutGroup>
        <div className={cn('mt-4 grid grid-cols-1 items-start gap-6 sm:mt-5', twoColumns && 'xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]')}>
          <motion.div layout transition={{ duration: 0.28, ease: 'easeOut' }} className={cn('flex min-w-0 flex-col gap-6', !twoColumns && 'mx-auto w-full max-w-4xl')}>
            {header.admission ? <CurrentAdmissionCard admission={header.admission} now={now} /> : null}
            {historyError ? (
              <LoadFailed what="This patient's bookings" message={historyError} onRetry={() => setHistoryTry((n) => n + 1)} />
            ) : null}
            <PatientTimeline
              timeline={timeline}
              today={today}
              onReschedule={(appointmentId, unpaid) =>
                // Unpaid: simply pick another time — the new booking replaces this one. Paid: the reschedule flow.
                unpaid
                  ? openFlow('schedule', { uhid: patient.patientId, dept: getAppointmentById(getState(), appointmentId)?.department, appointment: appointmentId })
                  : openFlow('reschedule', { appointment: appointmentId })
              }
              onCancel={(appointmentId, unpaid) => (unpaid ? cancelUnpaid(appointmentId) : setCancelling(appointmentId))}
            />
          </motion.div>
          {twoColumns ? (
            <div className="flex min-w-0 flex-col gap-6">
              <AnimatePresence initial={false}>
                {paymentsOpen ? (
                  <motion.div
                    key="payments"
                    layout
                    className="min-w-0"
                    initial={{ opacity: 0, x: 40 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: 40 }}
                    transition={{ duration: 0.25, ease: 'easeOut' }}
                  >
                    <PatientBillingCard patientId={patient.patientId} due={header.payment.due} onClose={() => setPaymentsOpen(false)} />
                  </motion.div>
                ) : null}
              </AnimatePresence>
              {/* Simulated ABHA records — only for a patient with an ABHA linked; keyed so another patient starts afresh. */}
              {hasAbha ? (
                <motion.div layout transition={{ duration: 0.28, ease: 'easeOut' }} className="min-w-0">
                  <AbhaRecordsCard key={patient.patientId} patient={patient} today={today} />
                </motion.div>
              ) : null}
            </div>
          ) : null}
        </div>
      </LayoutGroup>

      {cancelling ? (
        <BookingDialog
          key={cancelling}
          appointmentId={cancelling}
          startWith="cancel"
          onClose={() => setCancelling(null)}
          onReschedule={(appointmentId) => {
            setCancelling(null)
            openFlow('reschedule', { appointment: appointmentId })
          }}
        />
      ) : null}
    </div>
  )
}
