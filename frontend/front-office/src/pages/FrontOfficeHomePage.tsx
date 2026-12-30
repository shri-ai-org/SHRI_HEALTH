import { useEffect, useState } from 'react'
import type { CSSProperties, ElementType } from 'react'
import {
  AlertTriangle,
  BedDouble,
  CalendarClock,
  CircleAlert,
  CircleCheck,
  CircleDot,
  Info,
  Search,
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
import { returnGuestPass } from '../domain/actions'
import { CheckInToggle } from '../components/appointment/CheckInToggle'
import { CurrencyIcon, formatMoney } from '../utils/billing'
import { appointmentStatusLabel } from '../utils/appointment'
import { TONE_VAR } from '../utils/tone'
import { Alert } from '../components/ui/Alert'
import { loadAppointments } from '../../shri-health/scheduling'
import { problemMessage } from '../../shri-health/client'
import { inpatientsOn } from '../../shri-health/indiaFeatures'
import { REAL_API } from '../../shri-health/client'
import { foRedesignOn } from '../../shri-health/foRedesign'
import { Eyebrow, KeyNumber, Lane, Panel, StatusChip } from '../components/v2'
import { LANES, lanesFor } from '../components/frontoffice/queueLanes'
import { statusOf } from '../components/outpatient/OutpatientList'
import { formatDateKey } from '../utils/dates'
import { formatTime, todayKey } from '../domain/time'
import { cn } from '../utils/cn'

const ATTENTION_ICON: Record<NeedsAttentionItem['tone'], ElementType> = {
  critical: CircleAlert,
  warning: AlertTriangle,
  info: Info,
  neutral: CircleDot,
}

const ATTENTION_ROWS = 6

/** The redesign shows the 3 most urgent attention items, so the summary row stays one height. */
const ATTENTION_ROWS_V2 = 3

/** The redesign's board: rows shown per lane before "+ N more". */
const LANE_ROWS = 6

/** The redesign (VITE_FEATURE_FO_REDESIGN, off by default). */
const V2 = foRedesignOn()

/** A quick action on the dark summary panel: 44 px, ivory on a light wash. */
function HeroAction({ onClick, icon: Icon, label }: { onClick: () => void; icon: ElementType; label: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-white/10 px-4 text-sm font-semibold max-[419px]:w-full hover:bg-white/15 focus-visible:outline-[var(--fo-on-dark)]"
    >
      <Icon className="h-4 w-4 text-[var(--fo-champagne)]" strokeWidth={1.75} aria-hidden="true" />
      {label}
    </button>
  )
}

/** One of the summary panel's figures: a 36/700 number that opens the place that holds it. */
function GlanceLink({ to, title, icon: Icon, value, label }: { to: string; title: string; icon: ElementType; value: number; label: string }) {
  return (
    <Link
      to={to}
      title={title}
      className="group -m-2 flex min-h-11 items-center gap-4 rounded-lg p-2 hover:bg-white/5 focus-visible:outline-[var(--fo-on-dark)]"
    >
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-white/10">
        <Icon className="h-5 w-5 text-[var(--fo-champagne)]" strokeWidth={1.75} aria-hidden="true" />
      </span>
      <KeyNumber value={value} label={<span className="group-hover:underline">{label}</span>} />
    </Link>
  )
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

  // The redesign (VITE_FEATURE_FO_REDESIGN, off by default): the same data, handlers and actions as
  // below, composed as a summary panel, an attention panel, a queue board and today's list.
  function renderV2() {
    const lanes = lanesFor(outpatients.rows)
    const attentionOpen = needsAttention.length > 0
    return (
      <div>
        <PageHeader
          title="Front desk"
          pinActions
          actions={
            <Button onClick={() => navigate('/register/new')}>
              <UserPlus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span className="sm:hidden">Register</span>
              <span className="hidden sm:inline">Register Patient</span>
            </Button>
          }
        />

        <div className="mt-6 flex flex-col gap-6">
          {loadError ? <Alert tone="warning">{`Today's bookings could not be read from the server: ${loadError}`}</Alert> : null}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            {/* The one dark region: the two figures the real API has (D65: no "Registered today"). */}
            <Panel variant="dark" flush aria-label="Today at a glance" className="flex flex-col justify-between gap-6 p-4 sm:p-6">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <Eyebrow>Today at a glance</Eyebrow>
                <p className="text-[13px] font-medium opacity-90">{formatDateKey(today)}</p>
              </div>
              <div className="grid grid-cols-1 gap-4 min-[420px]:grid-cols-2 sm:gap-6">
                <GlanceLink to="/patients/outpatients" title="Show everyone booked for today" icon={CalendarClock} value={outpatients.counts.today} label="Outpatients today" />
                <GlanceLink
                  to="/patients/outpatients?filter=waiting"
                  title="Show who is waiting for consultation"
                  icon={UserCheck}
                  value={REAL_API ? outpatients.counts.waiting : queue.waiting.length}
                  label="Waiting for consultation"
                />
              </div>
              {/* Quick actions: existing places only. Bills at the counter are sample-only, so no Collect payment on the real API. */}
              <div role="group" aria-label="Quick actions" className="flex flex-wrap gap-2 border-t border-white/15 pt-4">
                <HeroAction onClick={() => navigate('/register/new')} icon={UserPlus} label="Register patient" />
                <HeroAction onClick={() => navigate('/patients')} icon={Search} label="Find patient" />
                {REAL_API ? null : <HeroAction onClick={() => navigate('/billing?filter=due')} icon={CurrencyIcon} label="Collect payment" />}
              </div>
            </Panel>

            <Panel variant={attentionOpen ? 'attention' : 'sunken'} aria-label="Needs attention" className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-3">
                <h2 className="flex items-center gap-2 text-base font-semibold">
                  <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={2} aria-hidden="true" />
                  Needs attention
                </h2>
                <span className="text-sm font-bold tabular-nums">{needsAttention.length}<span className="sr-only"> open</span></span>
              </div>
              {attentionOpen ? (
                <ul className="flex flex-col gap-2">
                  {needsAttention.slice(0, ATTENTION_ROWS_V2).map((item) => {
                    const Icon = ATTENTION_ICON[item.tone]
                    return (
                      <li key={item.id} className="flex items-center gap-3 rounded-lg bg-[var(--fo-raised)] px-3 py-2.5 text-[var(--fo-ink)]">
                        <Icon className={cn('h-4 w-4 shrink-0', item.tone === 'critical' ? 'text-[var(--fo-rose-fg)]' : 'text-[var(--fo-peach-fg)]')} strokeWidth={2} aria-hidden="true" />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-semibold">{item.title}</p>
                          <p className="truncate text-[13px] text-[var(--fo-ink-muted)]" title={item.detail}>
                            {item.detail}
                          </p>
                        </div>
                        <div className="shrink-0">{attentionAction(item)}</div>
                      </li>
                    )
                  })}
                  {needsAttention.length > ATTENTION_ROWS_V2 ? (
                    <li className="px-1 text-[13px] font-medium">+ {needsAttention.length - ATTENTION_ROWS_V2} more, less urgent</li>
                  ) : null}
                </ul>
              ) : (
                <div className="flex flex-1 items-center gap-3 py-2">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--fo-sage-bg)] text-[var(--fo-sage-fg)]">
                    <CircleCheck className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
                  </span>
                  <p className="text-sm text-[var(--fo-ink-muted)]">Nothing needs attention right now.</p>
                </div>
              )}
            </Panel>
          </div>

          <section aria-labelledby="queue-board-title" className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-3">
              <h2 id="queue-board-title" className="text-base font-semibold text-[var(--fo-ink)]">
                Today&apos;s queue
              </h2>
              <Button size="sm" variant="ghost" onClick={() => navigate('/patients/outpatients')}>
                View all
              </Button>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
              {LANES.map((lane) => {
                const rows = lanes[lane.key]
                return (
                  <Lane key={lane.key} title={lane.title} count={rows.length} family={lane.family} empty={lane.empty}>
                    {rows.slice(0, LANE_ROWS).map((row) => {
                      const status = statusOf(row)
                      return (
                        <li key={row.id}>
                          <button
                            type="button"
                            disabled={!row.patient}
                            onClick={() => row.patient && navigate(`/patients/${row.patient.patientId}`)}
                            className="flex min-h-11 w-full flex-col items-start gap-1 rounded-lg bg-[var(--fo-raised)] px-3 py-2 text-left hover:shadow-[var(--fo-shadow)]"
                          >
                            {/* The name gets the row's whole width; time, lateness and a differing status sit under it. */}
                            <span className="block w-full truncate text-sm font-semibold text-[var(--fo-ink)]">{row.patient?.name ?? '—'}</span>
                            <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                              <span className="font-medium tabular-nums text-[var(--fo-ink-muted)]">{formatTime(row.time)}</span>
                              {row.lateMinutes ? <span className="font-semibold text-[var(--fo-rose-fg)]">{row.lateMinutes} min late</span> : null}
                              {status.label !== lane.title ? <StatusChip label={status.label} /> : null}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                    {rows.length > LANE_ROWS ? (
                      <li className="px-3 py-1 text-[13px] font-medium text-[var(--fo-ink-muted)]">+ {rows.length - LANE_ROWS} more</li>
                    ) : null}
                  </Lane>
                )
              })}
            </div>
          </section>

          <div className="grid grid-cols-1 items-start gap-6 min-[1400px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <Panel flush aria-labelledby="todays-outpatients-title" className="overflow-hidden">
              <div className="flex items-center justify-between gap-3 border-b border-[var(--fo-border)] px-4 py-3 sm:px-5">
                <div className="min-w-0">
                  <h2 id="todays-outpatients-title" className="text-base font-semibold">
                    Today&apos;s outpatients
                  </h2>
                  <p className="text-[13px] text-[var(--fo-ink-muted)]">{`${booked.length} booked · ${toCheckIn.length} to check in`}</p>
                </div>
                <Button size="sm" variant="ghost" onClick={() => navigate('/patients/outpatients')}>
                  View all
                </Button>
              </div>
              <AppointmentsTable appointments={todaysList} compact maxRows={8} renderStatus={renderStatus} />
            </Panel>

            <div className="flex min-w-0 flex-col gap-6">
              <section className="min-w-0" aria-label="To-do">
                <TodoCard />
              </section>
            </div>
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
