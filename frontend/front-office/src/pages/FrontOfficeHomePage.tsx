import { useEffect, useState } from 'react'
import type { CSSProperties, ElementType } from 'react'
import {
  AlertTriangle,
  BedDouble,
  CalendarClock,
  CircleAlert,
  CircleDot,
  Info,
  Clock,
  LogIn,
  Undo2,
  UserCheck,
  UserPlus,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { AbhaScanButton } from '../components/patient/AbhaScanButton'
import { PageHeader } from '../components/layout/PageHeader'
import { Button } from '../components/ui/Button'
import { Badge } from '../components/ui/Badge'
import { Card, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { StatCard } from '../components/frontoffice/StatCard'
import { figureRowClass } from '../utils/figure'
import { AppointmentsTable } from '../components/appointment/AppointmentsTable'
import { useStoreValue } from '../hooks/useStore'
import { getTodayTrends } from '../domain/reportSelectors'
import { useNow } from '../hooks/useNow'
import { useToast } from '../hooks/useToast'
import { useFlow } from '../flows/useFlow'
import { TodoCard } from '../components/todo/TodoCard'
import { getAppointmentsForDate, getBillingOverview, getNeedsAttention, getQueueView } from '../domain/selectors'
import { getOutpatients } from '../domain/outpatientSelectors'
import type { NeedsAttentionItem } from '../domain/selectors'
import { getInpatientRows } from '../domain/admissionSelectors'
import { markNoShow, returnGuestPass } from '../domain/actions'
import { CheckInToggle } from '../components/appointment/CheckInToggle'
import { CurrencyIcon, formatMoney } from '../utils/billing'
import { appointmentStatusLabel } from '../utils/appointment'
import { TONE_VAR } from '../utils/tone'
import { Alert } from '../components/ui/Alert'
import { isServerAppointment, loadAppointments, markNoShowOnServer } from '../../shri-health/scheduling'
import { problemMessage } from '../../shri-health/client'
import { inpatientsOn } from '../../shri-health/indiaFeatures'
import { REAL_API } from '../../shri-health/client'
import { foRedesignOn } from '../../shri-health/foRedesign'
import { AttentionItem, Card as FoCard, CardTitle, MoreMenu, SegmentedFilter } from '../components/v2'
import type { Family } from '../components/v2/families'
import { useCurrentUser } from '../../shri-health/user'
import { cn } from '../utils/cn'
import { LANES, lanesFor, type LaneKey } from '../components/frontoffice/queueLanes'
import { OutpatientList, doctorTint, lateSeverity, statusOf } from '../components/outpatient/OutpatientList'
import type { OutpatientRow } from '../domain/outpatientSelectors'
import { formatTime, getClinicTimeZone, minutesOfDay, todayKey } from '../domain/time'
import { initialsOf } from '../utils/format'

const ATTENTION_ICON: Record<NeedsAttentionItem['tone'], ElementType> = {
  critical: CircleAlert,
  warning: AlertTriangle,
  info: Info,
  neutral: CircleDot,
}

const ATTENTION_ROWS = 6

/** The redesign shows the 4 most urgent attention items in its rail. */
const ATTENTION_ROWS_V2 = 4

/** The redesign (VITE_FEATURE_FO_REDESIGN, off by default). */
const V2 = foRedesignOn()

/** Needs attention by kind: a failed payment coral, a patient waiting for the doctor lavender,
 *  anything else amber (a possible duplicate). */
function attentionFamily(item: NeedsAttentionItem): Family {
  if (item.tone === 'critical') return 'critical'
  if (item.action?.kind === 'open' && item.action.to.includes('filter=waiting')) return 'waiting'
  return item.tone === 'warning' ? 'warn' : 'neutral'
}

function greeting(now: number): string {
  // Only in the facility's own time zone; without it, a plain welcome.
  if (!getClinicTimeZone()) return 'Welcome'
  const hour = Math.floor(minutesOfDay(now) / 60)
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
}

/** The metric cards' three looks: navy (white 15.3:1, label 8.5:1), lavender and amber (number
 *  6.9:1 and 6.8:1, label 5.2:1 and 5.4:1). No borders, no gradients. The bar's track and fill. */
const METRIC: Record<'navy' | 'lavender' | 'amber', { card: string; chip: string; label: string; value: string; track: string; fill: string }> = {
  navy: { card: 'bg-[var(--fo-navy)]', chip: 'bg-white/10 text-white', label: 'text-[var(--fo-on-navy-label)]', value: 'text-white', track: 'bg-white/15', fill: 'bg-white' },
  lavender: { card: 'bg-[var(--fo-tint-lavender)]', chip: 'bg-[var(--fo-white)] text-[var(--fo-waiting-fg)]', label: 'text-[var(--fo-muted)]', value: 'text-[var(--fo-waiting-fg)]', track: 'bg-[var(--fo-white)]', fill: 'bg-[var(--fo-waiting-accent)]' },
  amber: { card: 'bg-[var(--fo-tint-amber)]', chip: 'bg-[var(--fo-white)] text-[var(--fo-warn-fg)]', label: 'text-[var(--fo-muted)]', value: 'text-[var(--fo-warn-fg)]', track: 'bg-[var(--fo-white)]', fill: 'bg-[var(--fo-warn-accent)]' },
}

/** One of today's figures as a card, all three alike: the icon chip and label, the number (44/700),
 *  a thin bar of how much of the day it is, and "of N today". Only counts we already have; opens its place. */
function MetricCard({ tone, to, title, icon: Icon, label, value, base }: { tone: keyof typeof METRIC; to: string; title: string; icon: ElementType; label: string; value: number; base: number }) {
  const look = METRIC[tone]
  const share = base > 0 ? Math.min(100, Math.round((value / base) * 100)) : 0
  return (
    <Link to={to} title={title} className={cn('group flex min-h-[132px] flex-col justify-between gap-3 rounded-[14px] p-5 shadow-[var(--fo-card-shadow)] transition-transform motion-reduce:transition-none hover:-translate-y-px', look.card)}>
      <span className="flex items-center gap-2.5">
        <span aria-hidden="true" className={cn('flex h-7 w-7 items-center justify-center rounded-lg', look.chip)}>
          <Icon className="h-4 w-4" strokeWidth={2} />
        </span>
        <span className={cn('text-[13px] font-semibold', look.label)}>{label}</span>
      </span>
      <span className="flex items-baseline gap-2">
        <span className={cn('text-[44px] font-bold leading-none tracking-tight tabular-nums', look.value)}>{value}</span>
        <span className={cn('text-[13px] font-medium', look.label)}>of {base} today</span>
      </span>
      <span aria-hidden="true" className={cn('block h-1.5 w-full overflow-hidden rounded-full', look.track)}>
        <span className={cn('block h-full rounded-full', look.fill)} style={{ width: `${share}%` }} />
      </span>
    </Link>
  )
}

/** Needs attention's detail with its minutes in bold, in the coral ink once past an hour. */
function attentionDetail(detail: string) {
  const match = /(\d+) minutes?/.exec(detail)
  if (!match) return detail
  const minutes = Number(match[1])
  return (
    <>
      {detail.slice(0, match.index)}
      <strong className={cn('font-semibold', minutes > 60 ? 'text-[var(--fo-critical-fg)]' : undefined)}>{match[0]}</strong>
      {detail.slice(match.index + match[0].length)}
    </>
  )
}

/** The redesign's focal point: the earliest patient still to check in, with the one large Check in. */
function NextPatientCard({ row, now, onOpen }: { row: OutpatientRow; now: number; onOpen: (patientId: string) => void }) {
  const appointment = row.appointment!
  const late = row.lateMinutes
  const minutes = Math.round((row.at - now) / 60000)
  const when = late ? `${late} min late` : minutes <= 0 ? 'due now' : minutes < 60 ? `in ${minutes} min` : `in ${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`
  return (
    <FoCard aria-labelledby="next-patient" className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-center gap-4">
        <span aria-hidden="true" className={cn('flex h-14 w-14 shrink-0 items-center justify-center rounded-full text-base font-bold text-[var(--fo-doc-ink)]', doctorTint(row.provider?.name))}>
          {initialsOf(row.patient?.name ?? '')}
        </span>
        <div className="min-w-0">
          <p id="next-patient" className="text-xs font-semibold uppercase tracking-wide text-[var(--fo-muted)]">
            Next patient
          </p>
          <button
            type="button"
            onClick={() => row.patient && onOpen(row.patient.patientId)}
            className="focus-ring block min-h-11 max-w-full truncate rounded text-left text-[22px] font-semibold leading-tight text-[var(--fo-ink)] underline-offset-2 hover:underline"
          >
            {row.patient?.name ?? '—'}
          </button>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[13px] text-[var(--fo-muted)]">
            <span className="whitespace-nowrap">
              <span className="font-semibold tabular-nums text-[var(--fo-navy)]">{formatTime(row.time)}</span>
              <span className={cn('font-semibold', late ? (lateSeverity(late) === 'coral' ? 'text-[var(--fo-critical-fg)]' : 'text-[var(--fo-warn-fg)]') : 'text-[var(--fo-muted)]')}> · {when}</span>
            </span>
            <span className="min-w-0 truncate">
              {row.provider?.name ?? '—'} · {row.mode === 'Teleconsult' ? 'Video visit' : (row.provider?.room ?? 'In person')}
            </span>
          </p>
        </div>
      </div>
      <div className="shrink-0 [&_button]:w-full sm:[&_button]:w-auto">
        <CheckInToggle appointment={appointment} patientName={row.patient?.name} pressedLabel="Waiting for consultation" variant="primary" size="lg" />
      </div>
    </FoCard>
  )
}

/** "Wednesday, Dec 30, 2026" for the welcome, from a yyyy-mm-dd day. */
function titleDate(dateKey: string): string {
  const [year, month, day] = dateKey.split('-').map(Number)
  return new Date(year, month - 1, day).toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' })
}

/**
 * The front desk at a glance: five figures that each open the place that
 * holds them, the doctors now (with Schedule beside each), then today's
 * outpatients and what needs attention, with their one action each.
 */
export function FrontOfficeHomePage() {
  const navigate = useNavigate()
  const { notify } = useToast()
  const { openFlow } = useFlow()
  // 15 s tick: minute-level context. The clock only re-derives; nothing here
  // changes on a timer.
  const now = useNow(15000)

  const appointments = useStoreValue(getAppointmentsForDate)
  const queue = useStoreValue(getQueueView, now)
  const billing = useStoreValue(getBillingOverview)
  const trends = useStoreValue(getTodayTrends, now)
  const inpatients = useStoreValue(getInpatientRows, now)
  const needsAttention = useStoreValue(getNeedsAttention, now)
  const outpatients = useStoreValue(getOutpatients, now, 'today', false, '')
  const today = todayKey(new Date(now))

  const [loadError, setLoadError] = useState<string | null>(null)
  // The redesign's status filter on today's table.
  const [lane, setLane] = useState<LaneKey>('check-in')
  const user = useCurrentUser()
  // Today's SHRI_HEALTH bookings, read again on each tick of the clock (15 s), as the outpatient list does.
  useEffect(() => {
    let live = true
    loadAppointments(today, 1)
      .then(() => live && setLoadError(null))
      .catch((err: unknown) => live && setLoadError(problemMessage(err)))
    return () => {
      live = false
    }
  }, [today, now])

  const booked = appointments.filter((a) => a.status !== 'Cancelled')
  const toCheckIn = appointments.filter((a) => a.status === 'Confirmed')
  // Display order only: what is still to happen first (stable sort keeps time order).
  const isClosed = (status: string) => status === 'Completed' || status === 'Cancelled' || status === 'No-show'
  const todaysList = [...appointments].sort((a, b) => Number(isClosed(a.status)) - Number(isClosed(b.status)))

  function act(run: () => void, done: string, detail?: string) {
    try {
      run()
      notify(done, { detail })
    } catch (err) {
      notify('Could not do that', { tone: 'error', detail: err instanceof Error ? err.message : String(err) })
    }
  }

  function attentionAction(item: NeedsAttentionItem) {
    const action = item.action
    if (!action) return null
    switch (action.kind) {
      case 'bill':
        return (
          <Button size="sm" variant="secondary" onClick={() => navigate(`/payments/${action.paymentId}`)}>
            <CurrencyIcon className="h-3.5 w-3.5" strokeWidth={1.75} />
            View bill
          </Button>
        )
      case 'admit':
        // Admit (India's inpatient flow): behind VITE_FEATURE_INPATIENTS, off (Vimal 8146244042).
        if (!inpatientsOn()) return null
        return (
          <Button size="sm" onClick={() => openFlow('admit', { uhid: action.patientId })}>
            <BedDouble className="h-3.5 w-3.5" strokeWidth={1.75} />
            Admit
          </Button>
        )
      case 'return-pass':
        return (
          <Button size="sm" variant="secondary" onClick={() => act(() => returnGuestPass(action.passId), 'Pass returned', action.passId)}>
            <Undo2 className="h-3.5 w-3.5" strokeWidth={1.75} />
            Return
          </Button>
        )
      case 'open':
        return (
          <Button size="sm" variant="ghost" onClick={() => navigate(action.to)}>
            {action.label}
          </Button>
        )
    }
  }

  // Not here yet → Check in; checked in → Waiting (a second click undoes a mistaken check-in);
  // called or in the room → With doctor; then how the visit ended.
  const renderStatus = (appointment: (typeof todaysList)[number]) =>
    appointment.status === 'Confirmed' || (appointment.status === 'Checked-in' && appointment.token?.status === 'Waiting') ? (
      <CheckInToggle appointment={appointment} patientName={appointment.patient?.name} pressedLabel="Waiting for consultation" />
    ) : appointment.status === 'Checked-in' && (appointment.token?.status === 'Called' || appointment.token?.status === 'In consultation') ? (
      <Badge tone="teal" className="px-2">
        With doctor
      </Badge>
    ) : (
      <Badge status={appointment.token?.status === 'No-show' ? 'No-show' : appointment.status} className="px-2">
        {appointment.token?.status === 'No-show' ? 'No-show' : appointmentStatusLabel(appointment.status)}
      </Badge>
    )

  // Marking a no-show from a row, as the Outpatients page does (the server first, then this desk).
  async function markRowNoShow(action: () => void, detail: string, before?: () => Promise<void>) {
    try {
      if (before) await before()
      action()
      notify('Marked as no-show', { detail })
    } catch (err) {
      notify('Could not do that', { tone: 'error', detail: problemMessage(err) })
    }
  }

  // The redesign (VITE_FEATURE_FO_REDESIGN, off by default): the same data and the same controls
  // as below, as a welcome band, the figures, today's rows filtered by status, and a rail.
  function renderV2() {
    const lanes = lanesFor(outpatients.rows)
    const laneInfo = LANES.find((l) => l.key === lane) ?? LANES[0]
    const waiting = REAL_API ? outpatients.counts.waiting : queue.waiting.length
    // The day's figures differ on purpose: "Outpatients today" counts every row of the day, the list
    // (and its tabs) only the active ones, so the card names what the list leaves out.
    const onList = LANES.reduce((sum, l) => sum + lanes[l.key].length, 0)
    const ended = outpatients.rows.filter((r) => r.stage !== 'upcoming').map((r) => statusOf(r).label)
    const noShows = ended.filter((l) => l === 'No-show').length
    const cancelled = ended.filter((l) => l === 'Cancelled').length
    const totalCaption = [noShows ? `${noShows} no-show` : null, cancelled ? `${cancelled} cancelled` : null].filter(Boolean).join(' · ') || 'booked for today'
    // The Next patient card: the earliest booking still to check in (its large Check in is the page's
    // one solid button; every row's is a quiet text action).
    const toCheck = lanes['check-in'].filter((r) => r.appointment?.status === 'Confirmed')
    const nextRow = [...toCheck].sort((a, b) => a.at - b.at)[0]
    const nextId = nextRow?.id
    // Checked in today: waiting, called, in the room, or seen.
    const arrived = outpatients.rows.filter((r) => r.stage === 'waiting' || r.stage === 'called' || r.stage === 'in-room' || (r.stage === 'done' && statusOf(r).label === 'Completed')).length
    // The dashboard's one control per booking, as on main (Check in, or its undo while waiting),
    // and the row's other places behind More.
    const dashboardAction = (row: OutpatientRow) => {
      const appointment = row.appointment
      const name = row.patient?.name ?? 'this patient'
      const checkIn = appointment && (appointment.status === 'Confirmed' || (appointment.status === 'Checked-in' && row.token?.status === 'Waiting'))
      // Three fixed slots from the list's wide layout (No-show | Check in | More), right-aligned, so the
      // buttons line up from row to row; a row without one keeps its slot empty.
      const slot = 'flex items-center justify-end @4xl:shrink-0'
      return (
        <>
          <span className={cn(slot, '@4xl:w-[5.75rem]', appointment && row.canMarkNoShow ? null : 'max-@4xl:hidden')}>
            {/* No-show in one click, with the Outpatients row's handler and its condition. */}
            {appointment && row.canMarkNoShow ? (
              <button
                type="button"
                onClick={() =>
                  void markRowNoShow(
                    () => markNoShow(appointment.appointmentId),
                    `${name} · fee kept`,
                    isServerAppointment(appointment.appointmentId) ? () => markNoShowOnServer(appointment.appointmentId) : undefined,
                  )
                }
                className="min-h-9 rounded-full px-3 text-[13px] font-semibold text-[var(--fo-critical-fg)] hover:bg-[var(--fo-critical-bg)] max-sm:min-h-11"
              >
                No-show
              </button>
            ) : null}
          </span>
          <span className={cn(slot, '@4xl:w-[8.5rem]', checkIn ? null : 'max-@4xl:hidden')}>
            {checkIn ? <CheckInToggle appointment={appointment} patientName={row.patient?.name} pressedLabel="Waiting for consultation" variant="ghost" /> : null}
          </span>
          <MoreMenu
            label={`More for ${name}`}
            actions={[
              ...(row.patient ? [{ label: 'Open patient', onSelect: () => navigate(`/patients/${row.patient!.patientId}`) }] : []),
              { label: 'Show in Outpatients', onSelect: () => navigate('/patients/outpatients') },
            ]}
          />
        </>
      )
    }
    return (
      <div className="flex flex-col gap-4 sm:gap-6">
        {/* A plain welcome row, then today's three figures as separate cards. Only figures the
            real API has (D65: no "Registered today"); each card opens its place. */}
        <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div className="min-w-0">
            <p className="text-[13px] font-medium text-[var(--fo-muted)]">
              {titleDate(today)} · {user.role}
            </p>
            <h1 className="mt-1 text-[32px] font-bold leading-tight tracking-tight text-[var(--fo-navy)]">
              {greeting(now)}, {user.name.split(' ')[0]}
            </h1>
            <p className="mt-1 text-[13px] text-[var(--fo-muted)]">
              <span className="font-semibold tabular-nums text-[var(--fo-ink)]">{outpatients.counts.today}</span> {totalCaption === 'booked for today' ? 'booked for today' : `booked for today · ${totalCaption}`}
            </p>
            {/* Below 1440 px Needs attention sits under the list: a line here leads to it. */}
            {needsAttention.length > 0 ? (
              <button
                type="button"
                onClick={() => {
                  const card = document.getElementById('needs-attention')
                  card?.scrollIntoView({ block: 'start' })
                  card?.closest('section')?.focus()
                }}
                className="mt-1 min-h-11 text-[13px] font-semibold text-[var(--fo-neutral-fg)] underline underline-offset-2 min-[1440px]:hidden"
              >
                {needsAttention.length} need attention · View
              </button>
            ) : null}
          </div>
          <Button onClick={() => navigate('/register/new')} className="self-start sm:self-auto">
            <UserPlus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            Register Patient
          </Button>
        </header>

        <section aria-label="Today at a glance" className="grid grid-cols-1 gap-4 sm:grid-cols-3 sm:gap-6">
          <MetricCard tone="navy" to="/patients/outpatients" title="Show everyone booked for today" icon={CalendarClock} label="Checked in" value={arrived} base={outpatients.counts.today} />
          <MetricCard tone="lavender" to="/patients/outpatients?filter=waiting" title="Show who is waiting for consultation" icon={Clock} label="Waiting for consultation" value={waiting} base={outpatients.counts.today} />
          <MetricCard tone="amber" to="/patients/outpatients?filter=check-in" title="Show who is still to check in" icon={LogIn} label="To check in" value={toCheckIn.length} base={outpatients.counts.today} />
        </section>

        {loadError ? <Alert tone="warning">{`Today's bookings could not be read from the server: ${loadError}`}</Alert> : null}

        <div className="grid grid-cols-1 gap-4 sm:gap-6 min-[1440px]:grid-cols-[minmax(0,1fr)_20rem] min-[1920px]:grid-cols-[minmax(0,1fr)_24rem]">
          <div className="flex min-w-0 flex-col gap-4 sm:gap-6">
          {nextRow ? <NextPatientCard row={nextRow} now={now} onOpen={(id) => navigate(`/patients/${id}`)} /> : null}
          {/* Today's appointments: the filter in the card's header, the rows under it on hairlines. */}
          <FoCard flush aria-labelledby="todays-appointments" className="overflow-hidden">
            <div className="flex flex-col gap-3 border-b border-[var(--fo-hairline)] px-5 pb-3 pt-5 sm:px-6 sm:pt-6">
              <CardTitle id="todays-appointments" label="Today's appointments" count={onList} icon={CalendarClock} family="neutral">
                <Button size="sm" variant="ghost" onClick={() => navigate('/patients/outpatients')}>
                  View all
                </Button>
              </CardTitle>
              <SegmentedFilter
                label="Show by status"
                value={lane}
                onChange={setLane}
                segments={LANES.map((l) => ({ key: l.key, label: l.title, count: lanes[l.key].length, family: l.family }))}
              />
            </div>
            <div className="px-5 sm:px-6">
              <OutpatientList rows={lanes[lane]} today={today} now={now} onOpenPatient={(id) => navigate(`/patients/${id}`)} renderActions={dashboardAction} emptyTitle={laneInfo.empty} groupLabel={laneInfo.title} nextId={nextId} />
            </div>
          </FoCard>
          </div>

          <div className="flex min-w-0 flex-col gap-4 sm:gap-6">
            <FoCard aria-labelledby="needs-attention" tabIndex={-1} className="scroll-mt-4 focus:outline-none">
              <CardTitle id="needs-attention" label="Needs attention" count={needsAttention.length} icon={AlertTriangle} family="critical" />
              {needsAttention.length === 0 ? (
                <p className="pt-3 text-sm text-[var(--fo-muted)]">Nothing needs attention right now.</p>
              ) : (
                <ul className="mt-4 flex flex-col gap-4">
                  {needsAttention.slice(0, ATTENTION_ROWS_V2).map((item) => (
                    <AttentionItem key={item.id} family={attentionFamily(item)} title={item.title} detail={attentionDetail(item.detail)} action={attentionAction(item)} />
                  ))}
                </ul>
              )}
              {needsAttention.length > ATTENTION_ROWS_V2 ? (
                <p className="pt-3 text-[13px] font-medium text-[var(--fo-muted)]">+ {needsAttention.length - ATTENTION_ROWS_V2} more, less urgent</p>
              ) : null}
            </FoCard>

            {/* Quick actions is left out of the redesign: its one action (Collect payment) works with sample
                data only and was already hidden with the real API. */}
            <TodoCard />
          </div>
        </div>
      </div>
    )
  }

  if (V2) return renderV2()

  return (
    <div>
      <PageHeader
        title="Front desk"
        pinActions
        actions={
          <>
          {/* ABHA (India, ABDM): hidden with the SHRI_HEALTH API (US display change, 2026-11-04). */}
          {REAL_API ? null : <AbhaScanButton />}
          <Button onClick={() => navigate('/register/new')}>
            <UserPlus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            {/* "Register" alone fits beside the title on a phone. */}
            <span className="sm:hidden">Register</span>
            <span className="hidden sm:inline">Register Patient</span>
          </Button>
          </>
        }
      />

      <div className="flex flex-col gap-4 sm:gap-5 mt-4 sm:mt-5">
        {loadError ? <Alert tone="warning">{`Today's bookings could not be read from the server: ${loadError}`}</Alert> : null}
        {/* One purpose per figure — each card opens the place that holds it. No "Registered today":
            the API has no registered-on read (D65), so a count from this browser alone would be wrong (Vimal, 18 Nov). */}
        <section aria-label="Today at a glance" className={figureRowClass(REAL_API ? 'sm:grid-cols-2' : 'sm:grid-cols-2 xl:grid-cols-4')}>
          <StatCard
            hue="blue"
            icon={CalendarClock}
            value={outpatients.counts.today}
            label="Outpatients today"
            trend={trends.APPOINTMENT_SCHEDULED}
            to="/patients/outpatients"
            title="Show everyone booked for today"
          />
          <StatCard
            hue="orange"
            icon={UserCheck}
            // SHRI_HEALTH: the outpatient list's count, which knows a check-in made at another desk (gap 44).
            value={REAL_API ? outpatients.counts.waiting : queue.waiting.length}
            label="Waiting for consultation"
            trend={trends.PATIENT_CHECKED_IN}
            to="/patients/outpatients?filter=waiting"
            title="Show who is waiting for consultation"
          />
          {/* Inpatients are India's: hidden with the SHRI_HEALTH API (2026-11-05). */}
          {REAL_API ? null : (
            <StatCard
              hue="violet"
              icon={BedDouble}
              value={inpatients.length}
              label="Inpatients"
              trend={trends.PATIENT_ADMITTED}
              to="/patients/inpatients"
              title="Show who is admitted, and the beds"
            />
          )}
          {/* SHRI_HEALTH: bills at the counter are India-only. */}
          {REAL_API ? null : (
            <StatCard
              hue="red"
              icon={CurrencyIcon}
              value={formatMoney(billing.dueAmount)}
              label="Payment pending today"
              trend={trends.PAYMENT_COMPLETED}
              to="/billing?filter=due"
              title="Bills raised today still to pay at the billing counter — opens every bill with payment pending"
            />
          )}
        </section>

        <div className="grid grid-cols-1 items-start gap-4 sm:gap-5 min-[1400px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          {/* Today's outpatients — one action per row */}
          <section className="min-w-0" aria-label="Today's outpatients">
            <Card accentTone="info">
              <CardHeader
                icon={CalendarClock}
                iconTone="info"
                title="Today's outpatients"
                subtitle={`${booked.length} booked · ${toCheckIn.length} to check in`}
                action={
                  <Button size="sm" variant="ghost" onClick={() => navigate('/patients/outpatients')}>
                    View all
                  </Button>
                }
              />
              {/* A booking still to arrive shows its one action where its status would be. */}
              <AppointmentsTable
                appointments={todaysList}
                compact
                maxRows={8}
                renderStatus={renderStatus}
              />
            </Card>
          </section>

          <div className="flex min-w-0 flex-col gap-4 sm:gap-5">
          {/* Needs attention — most urgent first, one action each */}
          <section className="min-w-0" aria-label="Needs attention">
            <Card accentTone="warning">
              <CardHeader icon={AlertTriangle} iconTone="warning" title="Needs attention" subtitle={`${needsAttention.length} open`} />
              {needsAttention.length === 0 ? (
                <EmptyState title="Nothing needs attention" />
              ) : (
                <div className="flex flex-col gap-1.5 p-2.5 sm:p-3">
                  {needsAttention.slice(0, ATTENTION_ROWS).map((item) => {
                    const Icon = ATTENTION_ICON[item.tone]
                    const hue = TONE_VAR[item.tone]
                    // Each row tinted by how urgent it is, with a bar of the
                    // hue on its leading edge — critical rose, warning amber.
                    const tone = { '--tone': hue ? `var(--color-${hue})` : 'var(--color-ink-subtle)' } as CSSProperties
                    return (
                      <div
                        key={item.id}
                        style={tone}
                        className="relative flex items-center gap-3 overflow-hidden rounded-lg border border-[color-mix(in_oklab,var(--tone)_22%,transparent)] bg-[linear-gradient(100deg,color-mix(in_oklab,var(--tone)_12%,var(--color-surface-1))_0%,color-mix(in_oklab,var(--tone)_4%,var(--color-surface-1))_70%)] py-2.5 pl-4 pr-3 before:absolute before:inset-y-0 before:left-0 before:w-1 before:bg-[var(--tone)]"
                      >
                        <span className="chip-solid flex h-7 w-7 shrink-0 items-center justify-center rounded-full">
                          <Icon className="h-3.5 w-3.5" strokeWidth={2} />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-ink">{item.title}</p>
                          <p className="truncate text-xs text-ink-muted" title={item.detail}>
                            {item.detail}
                          </p>
                        </div>
                        <div className="shrink-0">{attentionAction(item)}</div>
                      </div>
                    )
                  })}
                  {needsAttention.length > ATTENTION_ROWS ? (
                    <p className="px-1.5 pt-1 text-xs text-ink-subtle">+ {needsAttention.length - ATTENTION_ROWS} more, less urgent</p>
                  ) : null}
                </div>
              )}
            </Card>
          </section>

          {/* The desk's own quick to-do notes, kept in this browser */}
          <section className="min-w-0" aria-label="To-do">
            <TodoCard />
          </section>
          </div>
        </div>
      </div>
    </div>
  )
}
