import { ArrowRight, CalendarPlus, ChevronDown, ChevronRight, FlaskConical, MessageSquarePlus, Video, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { PortalAppointment, PortalLabResult, PortalMessageThreadSummary } from '../../../api/generated/model'
import { formatTime, Spinner, todayIn } from '../../../design-system'
import { cn } from '../../../design-system/lib/cn'
import { usePortalApi } from '../api/portalApi'
import { useResource, type Resource } from '../api/useResource'
import { pathEnabled } from '../features'
import { cards, welcomeLine } from '../pages/homeCards'
import { RecordDownload } from '../RecordDownload'
import { useClinicTimeZone } from '../clinicZone'
import { Link } from '../router'
import { useSession } from '../session'
import { PORTAL_NAME } from '../ui'
import { isJoinableVideoVisit, videoJoinWindow } from '../videoVisit'
import { filedAt, firstName, greeting, nextAppointments, recentResults, repliesWaiting, summarySentence, thisWeek } from './counts'
import { Chip, Panel, Section, type Tone } from './parts'

/*
 * The redesign's Home answers "what do I do next?": a greeting with one plain sentence, the Next
 * visit strip with one big action, three quick actions, the things to do sorted by importance,
 * recent activity, and the former portal cards under "All services". Every number comes from a read
 * the portal already makes; a read that fails says so in place, never with made-up data.
 */

const RESULTS = pathEnabled('/test-results')
const MESSAGES = pathEnabled('/messages')
const VIDEO = pathEnabled('/video-visit')
const COMPOSE = MESSAGES ? '/messages/compose' : null

const none = <T,>(): Promise<T[]> => Promise.resolve([])

function shortDay(instant: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-US', { timeZone, weekday: 'short', month: 'short', day: 'numeric' }).format(new Date(instant))
}

/** A record date in the clinic's zone (UTC when none is known, as clinicZone says). */
function shortDate(instant: string, timeZone: string | null): string {
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: timeZone ?? 'UTC' }).format(new Date(instant))
}

const joinable = (a: PortalAppointment, now: Date) => VIDEO && isJoinableVideoVisit(a, now) && videoJoinWindow(a, now).open

export function RedesignHome() {
  const api = usePortalApi()
  const { session } = useSession()
  const [now] = useState(() => new Date())
  const upcoming = useResource(() => api.listAppointments('upcoming'), [])
  const past = useResource(() => api.listAppointments('past'), [])
  const results = useResource(() => (RESULTS ? api.listLabResults() : none<PortalLabResult>()), [])
  const threads = useResource(() => (MESSAGES ? api.listMessageThreads() : none<PortalMessageThreadSummary>()), [])

  const next = upcoming.status === 'ready' ? nextAppointments(upcoming.data, now) : []
  const recent = results.status === 'ready' ? recentResults(results.data, now) : []
  const replies = threads.status === 'ready' ? repliesWaiting(threads.data) : []

  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    document.title = `Home · ${PORTAL_NAME}`
    heading.current?.focus({ preventScroll: true })
  }, [])

  const sentence =
    upcoming.status === 'loading' || results.status === 'loading' || threads.status === 'loading'
      ? null
      : summarySentence({
          ...(upcoming.status === 'ready' ? { appointmentsThisWeek: thisWeek(next, now).length } : {}),
          ...(results.status === 'ready' ? { recentResults: recent.length } : {}),
          ...(threads.status === 'ready' ? { replies: replies.length } : {}),
          failed: [upcoming, results, threads].some((r) => r.status === 'error'),
        })

  return (
    <div className="space-y-10">
      <section aria-labelledby="home-heading" className="rd-band rd-band-navy">
        <h1 id="home-heading" ref={heading} tabIndex={-1} className="text-[2rem] leading-tight font-semibold text-(--rd-ink) outline-none sm:text-[2.25rem]">
          {greeting(now)}, {firstName(session.patient.displayName)}
        </h1>
        {/* The line keeps its height while the counts load, so nothing below it moves. */}
        <p className="mt-2 min-h-[1.75rem] text-lg text-(--rd-muted)" aria-live="polite">
          {/* Each part stays on one line, so a line breaks only between parts, never mid-phrase. */}
          {sentence
            ? sentence.split(' · ').map((part, n) => (
                <span key={part}>
                  {n > 0 ? ' · ' : null}
                  <span className="whitespace-nowrap">{part}</span>
                </span>
              ))
            : '\u00a0'}
        </p>
        <NextVisit upcoming={upcoming} next={next[0]} now={now} />
      </section>

      <QuickActions />

      <div className="grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,21rem)]">
        <Section id="todo-heading" title="Things to do">
          <ThingsToDo upcoming={upcoming} next={next} recent={recent} replies={replies} now={now} />
        </Section>
        <div className="space-y-10">
          <Section id="activity-heading" title="Recent activity">
            <Activity
              past={past.status === 'ready' ? past.data : []}
              recent={results.status === 'ready' ? results.data : []}
              threads={threads.status === 'ready' ? threads.data : []}
              loading={past.status === 'loading'}
              failed={[past, results, threads].some((r) => r.status === 'error')}
              onRetry={() => [past, results, threads].forEach((r) => r.status === 'error' && r.reload())}
            />
          </Section>
          <RecordDownload />
        </div>
      </div>

      <AllServices />
    </div>
  )
}

/**
 * The signature: the next visit with its time large. Light on the band; the one dark highlight on
 * the page only while a video visit can be joined right now. The box keeps one size in every state.
 */
function NextVisit({ upcoming, next, now }: { upcoming: Resource<PortalAppointment[]>; next: PortalAppointment | undefined; now: Date }) {
  const live = next ? joinable(next, now) : false
  const box = cn('mt-6 min-h-[10.5rem] rounded-[20px] px-5 py-5 sm:px-7 sm:py-6', live ? 'rd-strip-joinable' : 'bg-(--rd-card)')
  if (upcoming.status === 'loading') {
    return (
      <div className={cn(box, 'flex items-center')}>
        <Spinner label="Loading your next visit" />
      </div>
    )
  }
  if (upcoming.status === 'error') {
    return (
      <div className={cn(box, 'flex flex-col justify-center gap-3')}>
        <p className="text-(--rd-rose-ink)">We couldn't load your next visit.</p>
        <button type="button" className="rd-pill-quiet w-fit" onClick={upcoming.reload}>
          Try again
        </button>
      </div>
    )
  }
  if (!next) {
    return (
      <div className={cn(box, 'flex flex-col justify-center gap-4 sm:flex-row sm:items-center sm:justify-between')}>
        <div>
          <p className="text-sm font-semibold tracking-wide text-(--rd-muted) uppercase">Next visit</p>
          <p className="mt-1 text-xl font-semibold text-(--rd-ink)">No visits booked</p>
        </div>
        {pathEnabled('/appointments') ? (
          <Link to="/appointments/schedule" className="rd-pill w-full sm:w-auto">
            <CalendarPlus aria-hidden="true" size={18} /> Schedule a visit
          </Link>
        ) : null}
      </div>
    )
  }
  const tz = next.timeZone
  const today = todayIn(tz, new Date(next.startAt)) === todayIn(tz, now)
  const time = formatTime(next.startAt, tz)
  const [clock, meridiem, ...zone] = time.split(' ')
  const day = new Intl.DateTimeFormat('en-US', { timeZone: tz, weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(next.startAt))
  const place = next.telehealth ? 'Video visit' : next.facility.name
  return (
    <section aria-label="Next visit" className={cn(box, 'grid gap-5 md:grid-cols-[auto_minmax(0,1fr)] md:items-center md:gap-x-8 lg:grid-cols-[auto_minmax(0,1fr)_auto]')}>
      <div>
        <p className="text-sm font-semibold tracking-wide text-(--rd-muted) uppercase">{live ? 'Ready to join' : today ? 'Next visit · Today' : 'Next visit'}</p>
        <p className="mt-2 flex items-baseline gap-1.5 text-(--rd-ink)">
          <span className="rd-numeral text-[3rem] sm:text-[3.5rem]">{clock}</span>
          <span className="text-xl font-medium">{meridiem}</span>
          {zone.length ? <span className="ml-1 text-sm text-(--rd-muted)">{zone.join(' ')}</span> : null}
        </p>
      </div>
      <div className="min-w-0 md:border-l md:border-(--rd-line) md:pl-8">
        <p className="font-medium text-(--rd-ink)">{day}</p>
        <p className="mt-1 text-lg font-semibold break-words text-(--rd-ink)">
          {next.appointmentType.name} with {next.provider.displayName}
        </p>
        <p className="mt-1 flex min-w-0 items-center gap-1.5 text-(--rd-muted)">
          {next.telehealth ? <Video aria-hidden="true" size={16} className="shrink-0" /> : null}
          <span className="truncate" title={place}>
            {place}
          </span>
        </p>
      </div>
      {live ? (
        <Link to={`/video-visit/${next.id}`} className="rd-pill w-full md:col-span-2 md:w-fit lg:col-span-1">
          <Video aria-hidden="true" size={18} /> Join video visit
        </Link>
      ) : (
        <Link to={`/appointments/${next.id}`} className="rd-pill w-full md:col-span-2 md:w-fit lg:col-span-1">
          View details <ArrowRight aria-hidden="true" size={18} />
        </Link>
      )}
    </section>
  )
}

/** Up to three quick actions in one ruled row, one column each; each opens an existing page. */
const ACTION_COLUMNS = ['sm:grid-cols-1', 'sm:grid-cols-2', 'sm:grid-cols-3'] as const

function QuickActions() {
  const actions: Array<{ to: string; label: string; icon: LucideIcon }> = [
    ...(pathEnabled('/appointments') ? [{ to: '/appointments/schedule', label: 'Schedule a visit', icon: CalendarPlus }] : []),
    ...(COMPOSE ? [{ to: COMPOSE, label: 'Send a message', icon: MessageSquarePlus }] : []),
    ...(RESULTS ? [{ to: '/test-results', label: 'See results', icon: FlaskConical }] : []),
  ]
  if (!actions.length) return null
  return (
    <nav aria-label="Quick actions">
      <ul className={cn('grid grid-cols-1 overflow-hidden rounded-2xl border border-(--rd-line) bg-(--rd-card) sm:divide-x sm:divide-(--rd-line) max-sm:divide-y max-sm:divide-(--rd-line)', ACTION_COLUMNS[actions.length - 1])}>
        {actions.map(({ to, label, icon: Icon }) => (
          <li key={to}>
            <Link to={to} className="rd-row flex min-h-16 items-center gap-3 px-5 font-semibold text-(--rd-ink) hover:bg-(--rd-hover) md:gap-2.5 md:px-4 lg:gap-3 lg:px-5">
              <Icon aria-hidden="true" size={20} className="shrink-0 text-(--rd-brand)" strokeWidth={1.75} />
              <span className="flex-1">{label}</span>
              <ChevronRight aria-hidden="true" size={18} className="shrink-0 text-(--rd-muted) md:hidden lg:block" />
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}

type Todo = { key: string; rank: number; to: string; title: string; detail: string; chip: ReactNode; urgent?: boolean }

/** Only things that exist: a video visit to join now, today's visits, replies, recent results, this week. */
function ThingsToDo({ upcoming, next, recent, replies, now }: { upcoming: Resource<PortalAppointment[]>; next: PortalAppointment[]; recent: PortalLabResult[]; replies: PortalMessageThreadSummary[]; now: Date }) {
  const zone = useClinicTimeZone()
  if (upcoming.status === 'loading') return <Spinner label="Loading alerts" />
  const todos: Todo[] = []
  // The old Alerts and Reminders always listed the next three upcoming appointments; they stay.
  for (const [i, a] of next.entries()) {
    const today = todayIn(a.timeZone, new Date(a.startAt)) === todayIn(a.timeZone, now)
    const when = `${today ? 'Today' : shortDay(a.startAt, a.timeZone)} at ${formatTime(a.startAt, a.timeZone)}`
    const where = a.telehealth ? 'Video visit' : a.facility.name
    if (joinable(a, now)) {
      todos.push({ key: a.id, rank: 0, to: `/video-visit/${a.id}`, title: `Video visit with ${a.provider.displayName}`, detail: when, chip: <Chip tone="rose">Join now</Chip>, urgent: true })
    } else if (today) {
      todos.push({ key: a.id, rank: 1, to: `/appointments/${a.id}`, title: `${a.appointmentType.name} with ${a.provider.displayName}`, detail: `${when} · ${where}`, chip: <Chip tone="blue">Today</Chip>, urgent: true })
    } else if (Date.parse(a.startAt) < now.getTime() + 7 * 24 * 60 * 60 * 1000) {
      todos.push({ key: a.id, rank: 4, to: `/appointments/${a.id}`, title: `${a.appointmentType.name} with ${a.provider.displayName}`, detail: `${when} · ${where}`, chip: <Chip tone="neutral">This week</Chip> })
    } else if (i < 3) {
      todos.push({ key: a.id, rank: 5, to: `/appointments/${a.id}`, title: `${a.appointmentType.name} with ${a.provider.displayName}`, detail: `${when} · ${where}`, chip: <Chip tone="neutral">Upcoming</Chip> })
    }
  }
  for (const t of replies) {
    todos.push({ key: t.id, rank: 2, to: `/messages/${t.id}`, title: t.subject, detail: `Your care team replied ${shortDate(t.lastMessageAt, zone)}`, chip: <Chip tone="violet">Message waiting</Chip> })
  }
  for (const r of recent.slice(0, 3)) {
    const at = filedAt(r)
    todos.push({ key: r.id, rank: 3, to: '/test-results', title: r.shortName ?? 'Test result', detail: at ? `Filed ${shortDate(at, zone)}` : 'Filed recently', chip: <Chip tone="neutral">Recent result</Chip> })
  }
  todos.sort((a, b) => a.rank - b.rank)

  const failed =
    upcoming.status === 'error' ? (
      <p className="px-5 py-3 text-(--rd-rose-ink)">
        Couldn't load your alerts.{' '}
        <button type="button" className="min-h-11 font-semibold underline" onClick={upcoming.reload}>
          Try again
        </button>
      </p>
    ) : null
  if (failed && todos.length === 0) return <Panel>{failed}</Panel>
  if (todos.length === 0) {
    return (
      <Panel className="px-5 py-5">
        <p className="text-(--rd-muted)">No alerts and reminders found.</p>
        {pathEnabled('/appointments') ? (
          <Link to="/appointments/schedule" className="mt-1 inline-flex min-h-11 items-center gap-1 font-semibold text-(--rd-current-ink) underline underline-offset-2">
            Schedule an appointment
          </Link>
        ) : null}
      </Panel>
    )
  }
  return (
    <Panel>
      {failed}
      <ul className="divide-y divide-(--rd-line)">
        {todos.map((t) => (
          <li key={t.key} className={t.urgent ? 'rd-rule-navy' : undefined}>
            <Link to={t.to} className="rd-row flex min-h-16 items-center gap-4 px-5 py-3 hover:bg-(--rd-hover)">
              <span className="min-w-0 flex-1">
                <span className="block font-semibold break-words text-(--rd-ink)">{t.title}</span>
                <span className="mt-0.5 block text-sm text-(--rd-muted)">{t.detail}</span>
                <span className="mt-1.5 block sm:hidden">{t.chip}</span>
              </span>
              <span className="hidden shrink-0 sm:inline-flex">{t.chip}</span>
              <ChevronRight aria-hidden="true" size={18} className="shrink-0 text-(--rd-muted)" />
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

type Event = { key: string; at: string; title: string; detail: string; tone: Tone; to: string }

/** Results filed, messages and past visits, newest first, as a ruled timeline with the date in front. */
function Activity({ past, recent, threads, loading, failed, onRetry }: { past: PortalAppointment[]; recent: PortalLabResult[]; threads: PortalMessageThreadSummary[]; loading: boolean; failed: boolean; onRetry: () => void }) {
  const zone = useClinicTimeZone()
  if (loading) return <Spinner label="Loading recent activity" />
  const retry = failed ? (
    <p className="mb-2 text-(--rd-rose-ink)">
      Some activity couldn't load.{' '}
      <button type="button" className="min-h-11 font-semibold underline" onClick={onRetry}>
        Try again
      </button>
    </p>
  ) : null
  const events: Event[] = [
    ...recent
      .filter((r) => r.releaseStatus === 'available' && filedAt(r))
      .map((r) => ({ key: `r-${r.id}`, at: filedAt(r) ?? '', title: `${r.shortName ?? 'Test result'} filed`, detail: '', tone: 'teal' as const, to: '/test-results' })),
    ...threads.map((t) => ({ key: `m-${t.id}`, at: t.lastMessageAt, title: t.lastMessageFrom === 'clinic' ? 'Your care team wrote' : 'You wrote', detail: t.subject, tone: 'violet' as const, to: `/messages/${t.id}` })),
    ...past
      .filter((a) => a.status === 'fulfilled')
      .map((a) => ({ key: `a-${a.id}`, at: a.startAt, title: `Visit with ${a.provider.displayName}`, detail: a.appointmentType.name, tone: 'blue' as const, to: a.visitSummaryId ? `/visit-summaries/${a.visitSummaryId}` : `/appointments/${a.id}` })),
  ]
    .sort((a, b) => b.at.localeCompare(a.at))
    .slice(0, 6)
  if (events.length === 0) return retry ?? <p className="text-(--rd-muted)">Nothing yet. Results, messages and visits will show here.</p>
  return (
    <>
      {retry}
      <ol className="divide-y divide-(--rd-line) border-y border-(--rd-line)">
        {events.map((e) => (
          <li key={e.key}>
            <Link to={e.to} className="rd-row flex min-h-14 items-start gap-3 py-3 hover:bg-(--rd-hover)">
              <span aria-hidden="true" className={cn(`rd-tone-${e.tone}`, 'mt-2 size-2 shrink-0 rounded-full bg-(--rd-dot)')} />
              <span className="min-w-0 flex-1">
                <span className="block font-medium text-(--rd-ink)">{e.title}</span>
                <span className="block text-sm break-words text-(--rd-muted)">
                  {shortDate(e.at, zone)}
                  {e.detail ? ` · ${e.detail}` : ''}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </>
  )
}

/** The former "Your portal" cards, kept and reachable, folded away under one control. */
function AllServices() {
  const [open, setOpen] = useState(false)
  if (!cards.length) return null
  return (
    <section aria-labelledby="areas-heading" className="border-t border-(--rd-line) pt-6">
      <h2 id="areas-heading">
        <button type="button" aria-expanded={open} aria-controls="areas-list" onClick={() => setOpen((o) => !o)} className="flex min-h-12 w-full items-center justify-between gap-3 rounded-xl text-left text-lg font-semibold text-(--rd-ink)">
          All services
          <ChevronDown aria-hidden="true" size={20} className={cn('shrink-0 text-(--rd-muted) transition-transform', open ? 'rotate-180' : '')} />
        </button>
      </h2>
      <p className="text-(--rd-muted)">{welcomeLine()}</p>
      {open ? (
        <ul id="areas-list" className="mt-4 grid grid-cols-1 gap-x-8 sm:grid-cols-2 xl:grid-cols-3">
          {cards.map(({ to, icon: Icon, title, text }) => (
            <li key={title} className="border-b border-(--rd-line)">
              <Link to={to} className="rd-row flex min-h-16 items-start gap-3 py-3 hover:bg-(--rd-hover)">
                <Icon aria-hidden="true" size={20} strokeWidth={1.75} className="mt-0.5 shrink-0 text-(--rd-brand)" />
                <span className="min-w-0">
                  <span className="block font-semibold text-(--rd-ink)">{title}</span>
                  <span className="mt-0.5 block text-sm text-(--rd-muted)">{text}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}
