import { CalendarClock, ClipboardCheck, Clock, MapPin } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { newIdempotencyKey } from '../../../../api/client'
import type { PortalAppointment, PortalAppointmentCreateReasonCode, PortalBookingFacility, PortalSlot } from '../../../../api/generated/model'
import { Alert, Button, DateOfBirthInput, EmptyState, Field, formatDate, formatTime, Modal, Select, Spinner, todayIn } from '../../../../design-system'
import { cn } from '../../../../design-system/lib/cn'
import { usePortalApi } from '../../api/portalApi'
import { toProblem, useResource } from '../../api/useResource'
import { FailureAlert } from '../../FailureAlert'
import { focusField, keepsKey, type FieldIssue } from '../../failures'
import { portalRedesignOn } from '../../features'
import { ActionBar, ChoiceGroup, FormSection, SummaryCard } from '../../redesign/formKit'
import { Link, useRouter } from '../../router'
import { AsyncPanel, ErrorSummary, formatLongDay, PageHeader } from '../../ui'
import { bookingFailure, limitText, MAX_UPCOMING, upcomingBooked, type BookingFailure } from './bookingFailure'

/*
 * The old "Schedule an appointment" page, on the contract's booking flow (M20): location, then the
 * visit types offered there (each with its length), then the providers for that type, then a date
 * and the free times (`GET /portal/me/slots`). A taken time (`409 booking-conflict`) reads the free
 * times again. Any other refusal is explained by `bookingFailure`. Rescheduling keeps the location and visit type and moves the time (and provider).
 */

/** The contract's fixed reasons (`reasonCode`), with the words the clinic sees for each. */
const REASONS: { code: PortalAppointmentCreateReasonCode; label: string }[] = [
  { code: 'follow-up', label: 'Follow-up visit' },
  { code: 'blood-pressure-check', label: 'Blood pressure check' },
  { code: 'medication-review', label: 'Medication review' },
  { code: 'results-review', label: 'Review of test results' },
  { code: 'ongoing-condition', label: 'Ongoing condition' },
  { code: 'other', label: 'Other' },
]

/** The bookable window: today plus 30 days. */
const WINDOW_DAYS = 30

/** A visit's length as "30 min", or '' when it isn't a real number (never "undefined"). */
export function visitLength(minutes: unknown): string {
  return typeof minutes === 'number' && Number.isFinite(minutes) && minutes > 0 ? `${minutes} min` : ''
}

/** "Follow-up visit (30 min, video)"; the parentheses only hold what is known. */
export function typeLabel(t: { name: string; durationMinutes?: unknown; telehealth?: boolean }): string {
  const parts = [visitLength(t.durationMinutes), t.telehealth ? 'video' : ''].filter(Boolean)
  return parts.length ? `${t.name} (${parts.join(', ')})` : t.name
}

/** The time field's hint: what is still missing, or that the date is outside the window. */
export function timeHint(f: { facilityId: string; appointmentTypeId: string; providerId: string; date: string | null }, today: string, lastDay: string): string | undefined {
  if (!(f.facilityId && f.appointmentTypeId && f.providerId && f.date)) return 'Select a location, type, provider and date first'
  if (f.date < today || f.date > lastDay) return `Choose a date from ${formatDate(today)} to ${formatDate(lastDay)} first`
  return undefined
}

/** Days after `date` (yyyy-mm-dd) up to `last`, at most `n`. */
function nextDays(date: string, last: string, n: number): string[] {
  const out: string[] = []
  const d = new Date(`${date}T12:00:00Z`)
  for (let i = 0; i < n; i++) {
    d.setUTCDate(d.getUTCDate() + 1)
    const iso = d.toISOString().slice(0, 10)
    if (iso > last) break
    out.push(iso)
  }
  return out
}

const REDESIGN = portalRedesignOn()

const FIELD_IDS: Record<keyof Form, string> = { facilityId: 'sc-facility', appointmentTypeId: 'sc-type', reason: 'sc-reason', providerId: 'sc-provider', date: 'sc-date', slot: 'sc-time' }

interface Form {
  facilityId: string
  appointmentTypeId: string
  reason: string
  providerId: string
  date: string | null
  slot: PortalSlot | null
}

export function SchedulePage({ rescheduleId }: { rescheduleId?: string }) {
  const api = usePortalApi()
  const refs = useResource(() => Promise.all([api.listBookingFacilities(), rescheduleId ? api.getAppointment(rescheduleId) : Promise.resolve(null)]), [rescheduleId])
  return (
    <>
      <PageHeader
        title={rescheduleId ? 'Reschedule an appointment' : 'Schedule an appointment'}
        back={rescheduleId ? { to: `/appointments/${rescheduleId}`, label: 'Upcoming Visit Details' } : { to: '/appointments', label: 'My Appointments' }}
      />
      <AsyncPanel resource={refs} label="scheduling options">
        {([facilities, existing]) => <ScheduleForm facilities={facilities} existing={existing} />}
      </AsyncPanel>
    </>
  )
}

function ScheduleForm({ facilities, existing }: { facilities: PortalBookingFacility[]; existing: PortalAppointment | null }) {
  const api = usePortalApi()
  const { navigate } = useRouter()
  const [f, setF] = useState<Form>(() => ({
    facilityId: existing?.facility.id ?? '',
    appointmentTypeId: existing?.appointmentType.id ?? '',
    reason: existing?.reasonCode ?? '',
    providerId: existing?.provider.id ?? '',
    date: existing ? todayIn(existing.timeZone, new Date(existing.startAt)) : '',
    slot: null,
  }))
  const facility = facilities.find((x) => x.id === f.facilityId)
  // Dates and times are the facility's (D40).
  const tz = facility?.timeZone ?? existing?.timeZone ?? facilities[0]?.timeZone ?? 'UTC'
  // When the form opened; the bookable window counts from then.
  const [openedAt] = useState(() => Date.now())
  const today = todayIn(tz, new Date(openedAt))
  const lastDay = todayIn(tz, new Date(openedAt + WINDOW_DAYS * 86_400_000))

  const types = useResource(() => (f.facilityId ? api.listBookingAppointmentTypes(f.facilityId) : Promise.resolve([])), [f.facilityId])
  const providers = useResource(
    () => (f.facilityId && f.appointmentTypeId ? api.listBookingProviders(f.facilityId, f.appointmentTypeId) : Promise.resolve([])),
    [f.facilityId, f.appointmentTypeId],
  )
  // The patient's other visits still ahead: the clinic allows a few online at a time. A failed read hides the notice only.
  const ahead = useResource(() => api.listAppointments('upcoming'), [])
  const aheadCount = ahead.status === 'ready' ? upcomingBooked(ahead.data, openedAt, existing?.id) : 0
  const [errors, setErrors] = useState<FieldIssue[]>([])
  // What the server refused, kept until the patient changes that field.
  const [refused, setRefused] = useState<FieldIssue[]>([])
  // Counts submits, so the summary takes focus once per try and never while the patient is fixing a field.
  const [attempt, setAttempt] = useState(0)
  const [picking, setPicking] = useState(false)
  // Bumped after a booking conflict, so the free times are read again.
  const [slotsVersion, setSlotsVersion] = useState(0)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<BookingFailure['failure']>(null)
  const [booked, setBooked] = useState<PortalAppointment | null>(null)
  // One key per chosen time: a retry of the same booking is the same request (API_STANDARDS §10).
  const [key, setKey] = useState(newIdempotencyKey)
  const set = (patch: Partial<Form>) => {
    setF((x) => ({ ...x, ...patch }))
    setKey(newIdempotencyKey())
    // A new answer clears the server's word on that field, and on the time, which depends on the others.
    const changed = (Object.keys(patch) as Array<keyof Form>).map((k) => FIELD_IDS[k])
    setRefused((list) => list.filter((x) => !changed.includes(x.fieldId) && !(x.fieldId === 'sc-time' && patch.reason === undefined)))
  }
  const shown = [...refused, ...errors.filter((e) => !refused.some((x) => x.fieldId === e.fieldId))]
  const err = (id: string) => shown.find((e) => e.fieldId === id)?.message
  const canPickTime = Boolean(f.facilityId && f.appointmentTypeId && f.providerId && f.date && f.date >= today && f.date <= lastDay)
  const type = types.status === 'ready' ? types.data.find((t) => t.id === f.appointmentTypeId) : undefined

  function validate() {
    const found: FieldIssue[] = []
    if (!f.facilityId) found.push({ fieldId: 'sc-facility', message: 'Select a location' })
    if (!f.appointmentTypeId) found.push({ fieldId: 'sc-type', message: 'Select an appointment type' })
    // A visit being moved keeps its reason, which a visit the clinic booked may not have.
    if (!existing && !f.reason) found.push({ fieldId: 'sc-reason', message: 'Select a reason for visit' })
    if (!f.providerId) found.push({ fieldId: 'sc-provider', message: 'Select a provider' })
    if (!f.date) found.push({ fieldId: 'sc-date', message: 'Enter a valid date as MM/DD/YYYY' })
    else if (f.date < today || f.date > lastDay) found.push({ fieldId: 'sc-date', message: `Choose a date from ${formatDate(today)} to ${formatDate(lastDay)}` })
    if (!f.slot) found.push({ fieldId: 'sc-time', message: 'Select a preferred time' })
    return found
  }

  // After a failed submit, each message goes away as soon as its field is fixed (adjusted during
  // render when the form changes, not in an effect).
  const [checked, setChecked] = useState(f)
  if (checked !== f) {
    setChecked(f)
    if (errors.length > 0) setErrors(validate())
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    const found = validate()
    setErrors(found)
    setRefused([])
    setFailure(null)
    setAttempt((n) => n + 1)
    if (found.length || !f.slot) return
    setBusy(true)
    try {
      setBooked(
        existing
          ? await api.rescheduleAppointment(existing.id, { startAt: f.slot.startAt, ...(f.providerId !== existing.provider.id ? { providerId: f.providerId } : {}) }, key)
          : await api.bookAppointment(
              { facilityId: f.facilityId, appointmentTypeId: f.appointmentTypeId, providerId: f.providerId, startAt: f.slot.startAt, reasonCode: f.reason as PortalAppointmentCreateReasonCode },
              key,
            ),
      )
      window.scrollTo({ top: 0 })
    } catch (error) {
      const p = toProblem(error)
      // The server gives one answer for a time it can't book and for too many visits ahead; the
      // patient's own list, read now, tells which.
      const named = p.errors?.some((x) => x.pointer === '/startAt')
      const upcoming = named ? await api.listAppointments('upcoming').then((list) => upcomingBooked(list, Date.now(), existing?.id), () => null) : null
      const why = bookingFailure(p, { moving: Boolean(existing), upcoming, tooLate: existing?.canReschedule === false })
      if (why.timeGone) {
        setF((x) => ({ ...x, slot: null }))
        setSlotsVersion((v) => v + 1)
      }
      if (!keepsKey(p)) setKey(newIdempotencyKey())
      setRefused(why.fields)
      setFailure(why.failure)
      if (why.fields[0]) focusField(why.fields[0].fieldId)
    } finally {
      setBusy(false)
    }
  }

  if (booked) {
    return (
      <div className="max-w-2xl">
        <Alert tone="success" title={`Appointment is ${existing ? 'rescheduled' : 'scheduled'} successfully on ${formatLongDay(booked.startAt, booked.timeZone)} at ${formatTime(booked.startAt, booked.timeZone)}.`}>
          {booked.provider.displayName}, {booked.telehealth ? 'video visit' : booked.facility.name}.
        </Alert>
        <Button className="mt-4" onClick={() => navigate('/appointments')}>
          OK
        </Button>
      </div>
    )
  }

  const hint = timeHint(f, today, lastDay)
  const facilityName = facility?.name ?? existing?.facility.name
  const provider = providers.status === 'ready' ? providers.data.find((x) => x.id === f.providerId) : undefined
  const reasonLabel = REASONS.find((r) => r.code === f.reason)?.label
  const length = visitLength(type?.durationMinutes)
  const pickSlot = (s: PortalSlot) => {
    set({ slot: s })
    setPicking(false)
  }

  // Each field is built once; the old layout and the redesign only place them differently.
  const intro = (
    <Alert tone="warning" title="If this is a medical emergency, hang up and call 911 or go to the nearest hospital.">
      Appointments requested here are for routine visits. To schedule a different kind of visit, please call the clinic.
    </Alert>
  )
  const seeAppointments = (
    <Link to="/appointments" className="inline-flex min-h-11 items-center font-semibold underline underline-offset-2">
      See your appointments
    </Link>
  )
  const problems = (
    <>
      {aheadCount >= MAX_UPCOMING && !failure ? (
        <Alert tone="info" title={`You already have ${aheadCount} ${existing ? 'other ' : ''}upcoming appointments`}>
          {limitText(Boolean(existing))} {seeAppointments}
        </Alert>
      ) : null}
      <ErrorSummary errors={shown} focusKey={attempt} />
      {failure ? (
        <FailureAlert key={attempt} title={failure.title}>
          {failure.text} {failure.seeAppointments ? seeAppointments : null}
        </FailureAlert>
      ) : null}
    </>
  )
  const facilityField = (
    <Field id="sc-facility" label="Select a location" required error={err('sc-facility')} {...(existing ? { hint: 'To change the location, cancel and book a new appointment' } : {})}>
      {(p) => (
        <Select {...p} disabled={Boolean(existing)} value={f.facilityId} onChange={(e) => set({ facilityId: e.target.value, appointmentTypeId: '', providerId: '', slot: null })}>
          <option value="">Select an option</option>
          {facilities.map((fa) => (
            <option key={fa.id} value={fa.id}>
              {fa.name}
            </option>
          ))}
        </Select>
      )}
    </Field>
  )
  const typeOptions = types.status === 'ready' ? types.data.map((t) => ({ value: t.id, label: typeLabel(t) })) : existing ? [{ value: existing.appointmentType.id, label: existing.appointmentType.name }] : []
  const typeHint = f.facilityId ? undefined : 'Select a location first'
  const typeField =
    REDESIGN && types.status === 'ready' && typeOptions.length > 0 && typeOptions.length <= 6 ? (
      <ChoiceGroup id="sc-type" label="Select appointment type" required error={err('sc-type')} options={typeOptions} value={f.appointmentTypeId} onChange={(v) => set({ appointmentTypeId: v, providerId: '', slot: null })} disabled={Boolean(existing)} />
    ) : (
      <Field id="sc-type" label="Select appointment type" {...(typeHint ? { hint: typeHint } : {})} required error={err('sc-type')}>
        {(p) => (
          <Select {...p} disabled={Boolean(existing) || !f.facilityId || types.status !== 'ready'} value={f.appointmentTypeId} onChange={(e) => set({ appointmentTypeId: e.target.value, providerId: '', slot: null })}>
            <option value="">{types.status === 'loading' && f.facilityId ? 'Loading appointment types…' : 'Select an option'}</option>
            {typeOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        )}
      </Field>
    )
  const reasonField = REDESIGN ? (
    <ChoiceGroup id="sc-reason" label="Select reason for visit" required={!existing} error={err('sc-reason')} options={REASONS.map((r) => ({ value: r.code, label: r.label }))} value={f.reason} onChange={(v) => set({ reason: v })} disabled={Boolean(existing)} />
  ) : (
    <Field id="sc-reason" label="Select reason for visit" required={!existing} error={err('sc-reason')}>
      {(p) => (
        <Select {...p} disabled={Boolean(existing)} value={f.reason} onChange={(e) => set({ reason: e.target.value })}>
          <option value="">Select an option</option>
          {REASONS.map((r) => (
            <option key={r.code} value={r.code}>
              {r.label}
            </option>
          ))}
        </Select>
      )}
    </Field>
  )
  const providerField = (
    <Field id="sc-provider" label="Your providers" {...(f.appointmentTypeId ? {} : { hint: 'Select an appointment type first' })} required error={err('sc-provider')}>
      {(p) => (
        <Select {...p} disabled={!f.appointmentTypeId || providers.status !== 'ready'} value={f.providerId} onChange={(e) => set({ providerId: e.target.value, slot: null })}>
          <option value="">{providers.status === 'loading' && f.appointmentTypeId ? 'Loading providers…' : 'Select an option'}</option>
          {providers.status === 'ready'
            ? providers.data.map((pr) => (
                <option key={pr.id} value={pr.id}>
                  {pr.displayName}
                  {pr.specialty ? `, ${pr.specialty}` : ''}
                </option>
              ))
            : null}
        </Select>
      )}
    </Field>
  )
  const dateField = (
    <Field id="sc-date" label="Appointment preferred date" hint={`MM/DD/YYYY, up to ${formatDate(lastDay)}`} required error={err('sc-date')}>
      {(p) => <DateOfBirthInput {...p} id="sc-date" label="Appointment date" min={today} max={lastDay} autoComplete="off" value={f.date ?? ''} onValueChange={(v) => set({ date: v, slot: null })} />}
    </Field>
  )
  const timeField = (
    <Field id="sc-time" label="Preferred time" {...(hint ? { hint } : {})} required error={err('sc-time')}>
      {(p) => (
        <button
          {...p}
          // aria-required is not valid on a button; the label already says "(required)".
          aria-required={undefined}
          type="button"
          disabled={!canPickTime}
          onClick={() => setPicking(true)}
          className="flex min-h-11 w-full items-center gap-2 rounded-lg border border-border bg-surface-1 px-3.5 text-left text-sm text-ink hover:border-border-strong disabled:opacity-60 aria-invalid:border-critical-fg"
        >
          <Clock aria-hidden="true" size={16} className="text-ink-subtle" />
          {f.slot ? formatTime(f.slot.startAt, tz) : 'Time'}
        </button>
      )}
    </Field>
  )
  const lengthLine = (
    <p className="text-sm text-ink-muted">
      {length ? `This visit takes ${length.replace(' min', ' minutes')}. ` : ''}Please fill in all required fields and select Schedule to request your appointment.
    </p>
  )
  const actions = (
    <>
      <Button variant="outline" onClick={() => navigate(existing ? `/appointments/${existing.id}` : '/appointments')}>
        Cancel
      </Button>
      <Button type="submit" size="lg" loading={busy}>
        Schedule
      </Button>
    </>
  )
  const picker =
    picking && f.date ? (
      <SlotPicker date={f.date} facilityId={f.facilityId} appointmentTypeId={f.appointmentTypeId} providerId={f.providerId} version={slotsVersion} timeZone={tz} lastDay={lastDay} selected={f.slot} onPick={pickSlot} onDate={(d) => set({ date: d, slot: null })} onClose={() => setPicking(false)} />
    ) : null

  if (!REDESIGN) {
    return (
      <form noValidate onSubmit={submit} className="max-w-3xl space-y-5 rounded-2xl border border-(--accent-line) bg-surface-1 p-5 shadow-card sm:p-6">
        {intro}
        {problems}
        <div className="grid gap-4 sm:grid-cols-2">
          {facilityField}
          {typeField}
          {reasonField}
          {providerField}
          {dateField}
          {timeField}
        </div>
        {lengthLine}
        <div className="flex flex-col-reverse gap-3 border-t border-border-soft pt-5 sm:flex-row sm:justify-end">{actions}</div>
        {picker}
      </form>
    )
  }

  return (
    <form noValidate onSubmit={submit} className="rd-form grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="min-w-0 space-y-5">
        {intro}
        {problems}
        <div className="rounded-xl border border-(--rd-line) bg-(--rd-card) p-4 sm:p-6">
          <FormSection step={1} icon={MapPin} tone="teal" title="Where and who">
            {facilityField}
            {typeField}
            {reasonField}
            {providerField}
          </FormSection>
          <FormSection step={2} icon={CalendarClock} tone="violet" title="When">
            <div className="grid gap-5 sm:grid-cols-2">
              {dateField}
              {timeField}
            </div>
            {canPickTime && f.date ? (
              <div className="rounded-xl border border-(--rd-line) p-4">
                <SlotList date={f.date} facilityId={f.facilityId} appointmentTypeId={f.appointmentTypeId} providerId={f.providerId} version={slotsVersion} timeZone={tz} lastDay={lastDay} selected={f.slot} onPick={pickSlot} onDate={(d) => set({ date: d, slot: null })} />
              </div>
            ) : null}
          </FormSection>
          <FormSection step={3} icon={ClipboardCheck} tone="blue" title="Confirm">
            {lengthLine}
          </FormSection>
          <ActionBar>{actions}</ActionBar>
        </div>
      </div>
      <SummaryCard
        title="Your appointment"
        rows={[
          { term: 'Location', value: facilityName ?? 'Not chosen yet' },
          { term: 'Type', value: type ? typeLabel(type) : existing ? existing.appointmentType.name : 'Not chosen yet' },
          { term: 'Reason', value: reasonLabel ?? (existing ? (existing.reasonForVisit ?? 'Set by your clinic') : 'Not chosen yet') },
          { term: 'Provider', value: provider?.displayName ?? 'Not chosen yet' },
          { term: 'Date and time', value: f.slot ? `${formatLongDay(f.slot.startAt, tz)} at ${formatTime(f.slot.startAt, tz)}` : f.date ? `${formatDate(f.date)}, time not chosen` : 'Not chosen yet' },
          ...(length ? [{ term: 'Length', value: length }] : []),
        ]}
      />
      {picker}
    </form>
  )
}

/** The free times for one day: Morning (AM) and Afternoon (PM), or the next day that has some. */
function SlotList({
  date,
  facilityId,
  appointmentTypeId,
  providerId,
  version,
  timeZone,
  lastDay,
  selected,
  onPick,
  onDate,
}: {
  date: string
  facilityId: string
  appointmentTypeId: string
  providerId: string
  version: number
  timeZone: string
  lastDay: string
  selected: PortalSlot | null
  onPick: (s: PortalSlot) => void
  onDate: (date: string) => void
}) {
  const api = usePortalApi()
  const slots = useResource(() => api.listSlots({ date, facilityId, appointmentTypeId, providerId }), [date, facilityId, appointmentTypeId, providerId, version])
  const heading = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', weekday: 'long', month: 'long', day: '2-digit', year: 'numeric' }).format(new Date(`${date}T12:00:00Z`))
  return (
    <>
      <p className="mb-4 font-medium text-ink">{heading}</p>
      {slots.status === 'loading' ? (
        <Spinner label="Finding open times" />
      ) : (
        <AsyncPanel resource={slots} label="open times">
          {(open) => {
            if (!open.length) return <NoSlots date={date} facilityId={facilityId} appointmentTypeId={appointmentTypeId} providerId={providerId} lastDay={lastDay} onDate={onDate} />
            const hour = (s: PortalSlot) => Number(new Intl.DateTimeFormat('en-US', { timeZone, hour: 'numeric', hour12: false }).format(new Date(s.startAt)))
            const groups = [
              { title: 'Morning (AM)', items: open.filter((s) => hour(s) < 12) },
              { title: 'Afternoon (PM)', items: open.filter((s) => hour(s) >= 12) },
            ]
            return (
              <div className="space-y-5">
                {groups.map((g) => (
                  <section key={g.title} aria-label={g.title}>
                    <h3 className="mb-2 text-sm font-semibold text-ink">{g.title}</h3>
                    {g.items.length ? (
                      <div className="grid grid-cols-3 gap-2 sm:grid-cols-5">
                        {g.items.map((s) => {
                          const on = selected?.startAt === s.startAt
                          return (
                            <button
                              key={s.startAt}
                              type="button"
                              aria-pressed={on}
                              onClick={() => onPick(s)}
                              className={cn('min-h-11 rounded-lg border px-2 text-sm font-semibold', on ? 'border-primary-600 bg-primary-600 text-on-primary' : 'border-border bg-surface-1 text-ink hover:border-primary-500')}
                            >
                              {formatTime(s.startAt, timeZone, { withZone: false })}
                            </button>
                          )
                        })}
                      </div>
                    ) : (
                      <p className="text-sm text-ink-muted">No slots available.</p>
                    )}
                  </section>
                ))}
              </div>
            )
          }}
        </AsyncPanel>
      )}
    </>
  )
}

/** No free times that day: the old "No slots available / Try another date", plus the next day that has some (up to a week on). */
function NoSlots({ date, facilityId, appointmentTypeId, providerId, lastDay, onDate }: { date: string; facilityId: string; appointmentTypeId: string; providerId: string; lastDay: string; onDate: (date: string) => void }) {
  const api = usePortalApi()
  const next = useResource(async () => {
    for (const d of nextDays(date, lastDay, 7)) {
      if ((await api.listSlots({ date: d, facilityId, appointmentTypeId, providerId })).length) return d
    }
    return null
  }, [date, facilityId, appointmentTypeId, providerId, lastDay])
  const short = (d: string) => new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' }).format(new Date(`${d}T12:00:00Z`))
  return (
    <div className="space-y-3">
      <EmptyState title="No slots available" description="Try another date." />
      {next.status === 'ready' && next.data ? (
        <p className="text-center text-sm text-ink-muted">
          No times on {short(date)}. Next available: {short(next.data)}.{' '}
          <Button variant="outline" size="sm" className="ml-1" onClick={() => onDate(next.data as string)}>
            Show {short(next.data)}
          </Button>
        </p>
      ) : null}
    </div>
  )
}

/** The old "Select preferred timing" overlay, around the same list. */
function SlotPicker(props: Parameters<typeof SlotList>[0] & { onClose: () => void }) {
  const { onClose, ...list } = props
  return (
    <Modal open size="lg" title="Select preferred timing" onClose={onClose}>
      <SlotList {...list} />
    </Modal>
  )
}
