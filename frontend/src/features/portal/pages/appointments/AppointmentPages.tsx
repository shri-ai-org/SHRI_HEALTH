import { CalendarPlus, CalendarX, ExternalLink, FileText, MapPin, Video } from 'lucide-react'
import { useRef, useState } from 'react'
import type { PortalAppointment } from '../../../../api/generated/model'
import { Alert, Badge, Button, EmptyState, Field, fieldKey, formatAddressLines, formatTime, isOverLimit, Modal, Textarea, useToast, type Problem } from '../../../../design-system'
import { usePortalApi } from '../../api/portalApi'
import { toProblem, useResource } from '../../api/useResource'
import { FailureAlert } from '../../FailureAlert'
import { failureText, fieldIssues, focusField } from '../../failures'
import { pathEnabled, portalRedesignOn } from '../../features'
import { RedesignAppointmentList } from '../../redesign/RedesignAppointments'
import { FormSection, SummaryCard } from '../../redesign/formKit'
import { isJoinableVideoVisit, joinClosed, videoJoinWindow } from '../../videoVisit'
import { Link, useRouter } from '../../router'
import { AppointmentStatusBadge, AsyncPanel, Card, DefinitionList, formatLongDay, formatShortDate, HeldMarker, matches, PageHeader, Pager, SearchBox, Table, usePaged } from '../../ui'

/* ---------- My Appointments ---------- */

export function AppointmentsPage() {
  const api = usePortalApi()
  const { navigate } = useRouter()
  // The server splits upcoming from past (`when`), in each facility's time.
  const list = useResource(() => Promise.all([api.listAppointments('upcoming'), api.listAppointments('past')]), [])
  return (
    <>
      <PageHeader
        title="My Appointments"
        back={{ to: '/', label: 'Home' }}
        actions={
          <>
            {/* The redesign has no menu entry for the video visits list, so it opens from here. */}
            {portalRedesignOn() && pathEnabled('/video-consult') ? (
              <Button variant="outline" icon={<Video aria-hidden="true" size={16} />} onClick={() => navigate('/video-consult')}>
                Video visits
              </Button>
            ) : null}
            <Button icon={<CalendarPlus aria-hidden="true" size={16} />} onClick={() => navigate('/appointments/schedule')}>
              Add appointment
            </Button>
          </>
        }
      />
      <AsyncPanel resource={list} label="your appointments">
        {([upcoming, past]) =>
          portalRedesignOn() ? (
            <RedesignAppointmentList upcoming={upcoming} past={past} />
          ) : (
          <div className="space-y-8">
            <section aria-labelledby="upcoming-heading">
              <h2 id="upcoming-heading" className="mb-3 text-lg font-semibold text-ink">
                Upcoming Appointments
              </h2>
              {upcoming.length ? <Tiles list={upcoming} /> : <EmptyState title="No upcoming appointments" />}
            </section>
            <section aria-labelledby="past-heading">
              <h2 id="past-heading" className="mb-3 text-lg font-semibold text-ink">
                Past Appointments
              </h2>
              {past.length ? <PastTiles list={[...past].sort((a, b) => b.startAt.localeCompare(a.startAt))} /> : <EmptyState title="No past appointments" />}
            </section>
          </div>
          )
        }
      </AsyncPanel>
    </>
  )
}

function PastTiles({ list }: { list: PortalAppointment[] }) {
  const paged = usePaged(list, 5)
  return (
    <>
      <Tiles list={paged.rows} />
      <Pager {...paged} />
    </>
  )
}

/** The old date tiles: month and year, big day number, weekday and time, provider and location. */
function Tiles({ list }: { list: PortalAppointment[] }) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {list.map((a) => {
        const tz = a.timeZone
        const part = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-US', { timeZone: tz, ...o }).format(new Date(a.startAt))
        // A past visit opens its summary once there is one (available or held, D86).
        const to = a.status !== 'booked' && a.visitSummaryId ? `/visit-summaries/${a.visitSummaryId}` : `/appointments/${a.id}`
        return (
          <li key={a.id}>
            <Link to={to} className="flex h-full items-center gap-4 rounded-2xl border border-(--accent-line) bg-surface-1 p-3 shadow-card hover:border-primary-200 hover:shadow-card-lg">
              <span aria-hidden="true" className="flex w-20 shrink-0 flex-col items-center rounded-lg bg-primary-50 py-2 text-primary-700">
                <span className="text-xs font-semibold">{part({ month: 'short', year: 'numeric' })}</span>
                <span className="text-3xl leading-none font-bold">{part({ day: '2-digit' })}</span>
                <span className="text-xs">
                  {part({ weekday: 'short' })} {formatTime(a.startAt, tz, { withZone: false })}
                </span>
              </span>
              <span className="min-w-0 flex-1">
                <span className="sr-only">{`${part({ weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })} at ${formatTime(a.startAt, tz)}. `}</span>
                <span className="block text-sm font-semibold text-ink">{a.provider.displayName}</span>
                <span className="mt-0.5 flex items-center gap-1 text-sm text-ink-muted">
                  {a.telehealth ? <Video aria-hidden="true" size={14} /> : <MapPin aria-hidden="true" size={14} />}
                  {a.telehealth ? 'Video visit' : a.facility.name}
                </span>
                <span className="mt-1 block">
                  <AppointmentStatusBadge status={a.status} />
                </span>
                {a.status !== 'booked' && a.visitSummaryId ? (
                  <span className="mt-1 flex items-center gap-1 text-sm text-primary-700">
                    <FileText aria-hidden="true" size={14} />
                    Visit summary
                  </span>
                ) : null}
              </span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

/* ---------- Upcoming Visit Details ---------- */

const CANCEL_REASON_LIMIT = 500

export function UpcomingAppointmentPage({ appointmentId }: { appointmentId: string }) {
  const api = usePortalApi()
  const appt = useResource(() => api.getAppointment(appointmentId), [appointmentId])
  const { navigate } = useRouter()
  const [cancelling, setCancelling] = useState(false)

  return (
    <>
      <PageHeader title="Upcoming Visit Details" back={{ to: '/appointments', label: 'My Appointments' }} />
      <AsyncPanel resource={appt} label="this appointment">
        {(a) => {
          const tz = a.timeZone
          const when = `${formatLongDay(a.startAt, tz)}, ${new Intl.DateTimeFormat('en-US', { timeZone: tz, year: 'numeric' }).format(new Date(a.startAt))}, ${formatTime(a.startAt, tz)}`
          return (
            <div className="max-w-3xl space-y-4">
              {a.status !== 'booked' && !isJoinableVideoVisit(a) ? <Alert tone="info" title="This appointment is no longer upcoming." /> : null}
              <Card>
                <DefinitionList
                  items={[
                    { term: 'Provider', value: a.provider.displayName },
                    { term: 'Appointment Date and Time', value: when },
                    { term: 'Appointment Type', value: a.appointmentType.name },
                    { term: 'Reason for Visit', value: a.reasonForVisit ?? '—' },
                    {
                      term: 'Address',
                      value: a.telehealth ? (
                        'Video visit'
                      ) : (
                        <>
                          <span className="block">{a.facility.name}</span>
                          {(a.facility.address ? formatAddressLines(a.facility.address) : []).map((l) => (
                            <span key={l} className="block">
                              {l}
                            </span>
                          ))}
                        </>
                      ),
                    },
                    ...(a.patientInstruction ? [{ term: 'Instructions', value: a.patientInstruction }] : []),
                    { term: 'Status', value: <AppointmentStatusBadge status={a.status} /> },
                  ]}
                />
                {isJoinableVideoVisit(a) && pathEnabled('/video-visit') ? <JoinVideo appointment={a} /> : null}
                {a.status === 'booked' && (a.canReschedule || a.canCancel) ? (
                  <div className="mt-5 flex flex-wrap gap-2 border-t border-border-soft pt-4">
                    {a.canReschedule ? (
                      <Button variant="outline" icon={<CalendarPlus aria-hidden="true" size={16} />} onClick={() => navigate(`/appointments/${a.id}/reschedule`)}>
                        Reschedule Appointment
                      </Button>
                    ) : null}
                    {a.canCancel ? (
                      <Button variant="outline" icon={<CalendarX aria-hidden="true" size={16} />} onClick={() => setCancelling(true)}>
                        Cancel Appointment
                      </Button>
                    ) : null}
                  </div>
                ) : null}
                {a.status === 'booked' && !a.canCancel && !a.canReschedule ? (
                  <p className="mt-4 text-sm text-ink-muted">To change this appointment, please call the clinic.</p>
                ) : null}
              </Card>
              <p className="text-sm text-ink-muted">
                If you must cancel, please do so as far in advance as possible. This helps us offer the time to other patients who are waiting for an appointment.
              </p>
              {cancelling ? <CancelDialog appointment={a} when={when} onClose={() => setCancelling(false)} /> : null}
            </div>
          )
        }}
      </AsyncPanel>
    </>
  )
}

const CANCEL_REASON_ID = 'cancel-reason'

/** Why a visit couldn't be canceled online, and what to do. */
function cancelFailure(p: Problem): string {
  if (p.status === 409 && p.code !== 'idempotency-request-in-progress') return 'This appointment was already canceled, or it has started. Go back to your appointments to see it.'
  const named = (p.errors ?? []).map(fieldKey)
  if (named.includes('/startAt')) return "It's too late to cancel this appointment online. Please call the clinic."
  if (named.includes('appointmentId')) return "Your clinic scheduled this visit as a follow-up, so it can't be canceled online. Please call the clinic."
  if (p.status === 422) return "This appointment can't be canceled online. Please call the clinic."
  return failureText(p)
}

/** Cancelling needs a reason (M20); the practice sees it, and it may be too late to cancel online. */
function CancelDialog({ appointment, when, onClose }: { appointment: PortalAppointment; when: string; onClose: () => void }) {
  const api = usePortalApi()
  const { navigate } = useRouter()
  const toast = useToast()
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const reasonRef = useRef<HTMLTextAreaElement>(null)

  async function cancel() {
    const text = reason.trim()
    if (!text) return setError('Tell us why you are canceling.')
    if (isOverLimit(text, CANCEL_REASON_LIMIT)) return setError(`Shorten the reason to ${CANCEL_REASON_LIMIT} characters or fewer.`)
    setError(null)
    setFailure(null)
    setBusy(true)
    try {
      await api.cancelAppointment(appointment.id, text)
      toast.show('Your appointment is canceled')
      navigate('/appointments')
    } catch (err) {
      const p = toProblem(err)
      const [field] = fieldIssues(p, { '/reasonText': { fieldId: CANCEL_REASON_ID, message: { 'too-long': `Shorten the reason to ${CANCEL_REASON_LIMIT} characters or fewer.` } } })
      if (field) {
        setError(field.message)
        focusField(field.fieldId)
      } else setFailure(cancelFailure(p))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open
      title="Cancel this appointment?"
      onClose={onClose}
      initialFocus={reasonRef}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Keep appointment
          </Button>
          <Button variant="danger" loading={busy} onClick={() => void cancel()}>
            Cancel appointment
          </Button>
        </>
      }
    >
      {portalRedesignOn() ? (
        // The redesign's form kit: the same words and field, as a short summary and one step.
        <div className="rd-form space-y-4">
          {failure ? <FailureAlert title="Couldn't cancel">{failure}</FailureAlert> : null}
          <SummaryCard
            title="The appointment"
            rows={[
              { term: 'When', value: when },
              { term: 'Provider', value: appointment.provider.displayName },
              { term: 'Where', value: appointment.telehealth ? 'Video visit' : appointment.facility.name },
            ]}
            footer={`Your appointment on ${when} with ${appointment.provider.displayName} will be canceled.`}
          />
          <FormSection icon={CalendarX} tone="rose" title="Why you're canceling">
            <Field id={CANCEL_REASON_ID} label="Reason for canceling" required error={error ?? undefined}>
              {(p) => <Textarea {...p} ref={reasonRef} value={reason} limit={CANCEL_REASON_LIMIT} onChange={(e) => setReason(e.target.value)} />}
            </Field>
          </FormSection>
        </div>
      ) : (
        <div className="space-y-3">
          {failure ? <FailureAlert title="Couldn't cancel">{failure}</FailureAlert> : null}
          <p>
            Your appointment on {when} with {appointment.provider.displayName} will be canceled.
          </p>
          <Field id={CANCEL_REASON_ID} label="Reason for canceling" required error={error ?? undefined}>
            {(p) => <Textarea {...p} ref={reasonRef} value={reason} limit={CANCEL_REASON_LIMIT} onChange={(e) => setReason(e.target.value)} />}
          </Field>
        </div>
      )}
    </Modal>
  )
}

/* ---------- Visit Summary ---------- */

export function VisitSummaryPage({ visitSummaryId }: { visitSummaryId: string }) {
  const api = usePortalApi()
  const summary = useResource(() => api.getVisitSummary(visitSummaryId), [visitSummaryId])
  const [opening, setOpening] = useState(false)
  const [failure, setFailure] = useState<{ title: string; text: string; tone: 'info' | 'critical' } | null>(null)

  /** True when the summary itself now reads as not found (removed since the page opened). */
  async function summaryGone(): Promise<boolean> {
    try {
      await api.getVisitSummary(visitSummaryId)
      return false
    } catch (err) {
      return toProblem(err).status === 404
    }
  }

  async function open() {
    setOpening(true)
    setFailure(null)
    try {
      // A short-lived, single-use link, asked for again on every click, opened at once and never kept
      // (D86). Same tab: the file comes as an attachment, so the browser downloads it and stays on
      // this page (a new tab would be left empty; Anand's review of #420).
      const { url } = await api.getVisitSummaryDownloadUrl(visitSummaryId)
      window.location.assign(url)
    } catch (err) {
      const problem = toProblem(err)
      // A 404 is either no download yet (the link isn't served) or a summary that is gone: the
      // API says not-found for both, so read the summary again to tell them apart.
      const removed = problem.status === 404 && (await summaryGone())
      setFailure(
        problem.status === 404 && !removed
          ? { tone: 'info', title: "This summary can't be downloaded yet", text: 'Ask your clinic for a copy of your visit summary.' }
          : { tone: 'critical', title: "Couldn't open the visit summary", text: failureText(problem) },
      )
    } finally {
      setOpening(false)
    }
  }

  return (
    <>
      <PageHeader title="Visit Summary" back={{ to: '/appointments', label: 'My Appointments' }} />
      <AsyncPanel resource={summary} label="the visit summary">
        {(s) => (
          <div className="max-w-3xl space-y-4">
            {failure ? (
              <Alert tone={failure.tone} title={failure.title}>
                {failure.text}
              </Alert>
            ) : null}
            <Card>
              <DefinitionList
                items={[
                  { term: 'Visit Date', value: formatShortDate(s.visitDate) },
                  ...(s.providerDisplayName ? [{ term: 'Provider', value: s.providerDisplayName }] : []),
                  ...(s.facilityName ? [{ term: 'Location', value: s.facilityName }] : []),
                  { term: 'Summary', value: s.releaseStatus === 'held' ? <HeldMarker what="visit summary" /> : <Badge tone="success">Available</Badge> },
                ]}
              />
              {s.releaseStatus === 'available' ? (
                <div className="mt-5 border-t border-border-soft pt-4">
                  <Button loading={opening} icon={<ExternalLink aria-hidden="true" size={16} />} onClick={() => void open()}>
                    Open visit summary
                  </Button>
                </div>
              ) : null}
            </Card>
          </div>
        )}
      </AsyncPanel>
    </>
  )
}

/** Join video visit on the visit's details: a button from 10 minutes before the start, until then the time it opens. */
export function JoinVideo({ appointment: a }: { appointment: PortalAppointment }) {
  const { navigate } = useRouter()
  const [now] = useState(() => new Date())
  const win = videoJoinWindow(a, now)
  return (
    <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-border-soft pt-4">
      {win.open ? (
        <Button icon={<Video aria-hidden="true" size={16} />} onClick={() => navigate(`/video-visit/${a.id}`)}>
          Join video visit
        </Button>
      ) : (
        <p className="text-sm text-ink-muted">You can join this video visit from {formatTime(win.opensAt.toISOString(), a.timeZone)} on {formatLongDay(a.startAt, a.timeZone)}, 10 minutes before the start.</p>
      )}
    </div>
  )
}

/* ---------- Video Consult (hidden unless PORTAL_FEATURES.video) ---------- */

/** The patient's video visits, each with Join from 10 minutes before the start (#635 Stage 4). */
export function VideoConsultPage() {
  const api = usePortalApi()
  const { navigate } = useRouter()
  const list = useResource(() => api.listAppointments('upcoming'), [])
  const [q, setQ] = useState('')
  // When the page opened; the Join button appears for visits already open then.
  const [now] = useState(() => new Date())
  const roomOpen = (a: PortalAppointment) => videoJoinWindow(a, now).open && !joinClosed(a, now)

  return (
    <>
      <PageHeader
        title="Video Consulting"
        description="HIPAA-compliant video consulting at your convenience. For a medical emergency, call 911."
        back={{ to: '/', label: 'Home' }}
        actions={
          <Link to="/appointments/schedule" className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-border bg-surface-1 px-4 text-sm font-semibold text-ink hover:bg-surface-2">
            <CalendarPlus aria-hidden="true" size={16} /> Schedule a video visit
          </Link>
        }
      />
      <h2 className="mb-3 text-lg font-semibold text-ink">Upcoming Video Visits</h2>
      <div className="mb-3">
        <SearchBox value={q} onChange={setQ} />
      </div>
      <AsyncPanel resource={list} label="video visits">
        {(all) => {
          const rows = all.filter((a) => isJoinableVideoVisit(a, now)).filter((a) => matches(q, a.provider.displayName, a.reasonForVisit, a.appointmentType.name))
          return (
            <Table
              caption="Upcoming video visits"
              empty="No video appointments in the list"
              rows={rows}
              rowKey={(a) => a.id}
              columns={[
                { header: 'Date & Time', rowHeader: true, cell: (a) => `${formatLongDay(a.startAt, a.timeZone)}, ${formatTime(a.startAt, a.timeZone)}` },
                { header: 'Description', cell: (a) => a.reasonForVisit ?? a.appointmentType.name },
                { header: 'Appointment with', cell: (a) => a.provider.displayName },
                { header: 'Status', cell: (a) => (roomOpen(a) ? <Badge tone="success">Room open</Badge> : <Badge tone="primary">Scheduled</Badge>) },
                {
                  header: 'Instruction',
                  cell: (a) =>
                    roomOpen(a) ? (
                      <Button size="sm" icon={<Video aria-hidden="true" size={16} />} onClick={() => navigate(`/video-visit/${a.id}`)}>
                        Join
                      </Button>
                    ) : (
                      <span className="text-sm text-ink-muted">{a.patientInstruction ? `${a.patientInstruction} ` : ''}The Join button appears 10 minutes before the start.</span>
                    ),
                },
              ]}
            />
          )
        }}
      </AsyncPanel>
      <p className="mt-4 text-sm text-ink-muted">Video visits need a phone, tablet or computer with a camera, microphone and a good internet connection.</p>
    </>
  )
}
