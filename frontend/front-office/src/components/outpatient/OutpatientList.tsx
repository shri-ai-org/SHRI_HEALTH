import { Fragment, type ReactNode } from 'react'
import { cn } from '../../utils/cn'
import { initialsOf } from '../../utils/format'
import { Avatar } from '../ui/Avatar'
import { Badge } from '../ui/Badge'
import { EmptyState } from '../ui/EmptyState'
import { AppointmentIllustration } from '../ui/illustrations/AppointmentIllustration'
import { PatientStatusIcons } from '../patient/PatientStatusIcons'
import { usePatientCareStatus } from '../../hooks/useCareStatus'
import { appointmentStatusLabel } from '../../utils/appointment'
import { relativeDayLabel } from '../../utils/dates'
import type { OutpatientRow } from '../../domain/outpatientSelectors'
import type { Tone } from '../../utils/tone'
import { formatTime, formatTimestampTime } from '../../domain/time'
import { foRedesignOn } from '../../../shri-health/foRedesign'
import { FAMILY_DOT, StatusChip } from '../v2'
import { statusStyle } from '../v2/families'
// A wait this long reads in the dark amber, as Needs attention's "Patient awaiting doctor".
import { LONG_WAIT_MINUTES } from '../../domain/selectors'

const V2 = foRedesignOn()

/** What the row's status reads as, and the time beside it. Tones match the page's filter tiles
 * (waiting purple, with the doctor teal, done green); the label always says the status in words. */
export function statusOf(row: OutpatientRow): { label: string; tone: Tone; note: string | null } {
  const token = row.token
  // For information only: it never holds up check-out (D98).
  const unsigned = row.appointment?.noteSigned === false ? 'Note not signed yet' : null
  switch (row.stage) {
    case 'upcoming':
      return { label: appointmentStatusLabel(row.appointment!.status), tone: 'info', note: null }
    case 'to-check-in':
      if (row.appointment && row.appointment.status !== 'Confirmed') return { label: 'Payment pending', tone: 'warning', note: null }
      return {
        label: 'To check in',
        tone: row.lateMinutes ? 'warning' : 'neutral',
        note: row.lateMinutes ? `${row.lateMinutes} min late` : null,
      }
    case 'waiting':
      // A roomed visit waits in its room for the clinician: the row's one status says so (live test 28 Dec:
      // the row showed "Waiting for consultation" and a second "Roomed" badge).
      if (row.appointment?.serverVisitStatus === 'roomed') return { label: 'Ready for clinician', tone: 'teal', note: null }
      return {
        label: 'Waiting for consultation',
        tone: 'purple',
        // How long since check-in, and their place in the doctor's queue — in words.
        note:
          token?.waitingMinutes != null
            ? `Waiting ${token.waitingMinutes} min${token.position ? ` · ${ordinal(token.position)} in queue` : ''}`
            : null,
      }
    case 'called':
      return { label: 'Called', tone: 'teal', note: token?.calledMinutes != null ? `Called ${token.calledMinutes} min ago` : null }
    case 'in-room':
      return { label: 'In room', tone: 'teal', note: [token?.consultingMinutes != null ? `In the room for ${token.consultingMinutes} min` : null, unsigned].filter(Boolean).join(' · ') || null }
    case 'done': {
      const word = token?.status === 'No-show' ? 'No-show' : token ? 'Completed' : row.appointment ? appointmentStatusLabel(row.appointment.status) : 'Completed'
      return { label: word, tone: word === 'Completed' ? 'stable' : word === 'Cancelled' || word === 'No-show' ? 'neutral' : 'info', note: unsigned }
    }
  }
}

/** When a booking is due, from its time and the facility clock: "in 15 min", "in 1 h 5 min", "due now". */
function dueText(at: number, now: number): string {
  const minutes = Math.round((at - now) / 60000)
  if (minutes <= 0) return 'due now'
  return minutes < 60 ? `in ${minutes} min` : `in ${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`
}

/** A doctor's avatar tint: one of six, the same for the same doctor on every row and every day. */
const DOCTOR_TINTS = ['bg-[var(--fo-doc-1)]', 'bg-[var(--fo-doc-2)]', 'bg-[var(--fo-doc-3)]', 'bg-[var(--fo-doc-4)]', 'bg-[var(--fo-doc-5)]', 'bg-[var(--fo-doc-6)]']
export function doctorTint(key: string | undefined): string {
  if (!key) return DOCTOR_TINTS[5]
  let hash = 0
  for (const ch of key) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return DOCTOR_TINTS[hash % DOCTOR_TINTS.length]
}

/** How late reads: up to 5 min only the words, 5 to 15 min an amber tint, past main's 15-minute mark coral. */
export function lateSeverity(minutes: number | null): 'none' | 'mild' | 'amber' | 'coral' {
  if (!minutes) return 'none'
  return minutes < 5 ? 'mild' : minutes <= LONG_WAIT_MINUTES ? 'amber' : 'coral'
}

function ordinal(n: number): string {
  const suffix = n % 10 === 1 && n % 100 !== 11 ? 'st' : n % 10 === 2 && n % 100 !== 12 ? 'nd' : n % 10 === 3 && n % 100 !== 13 ? 'rd' : 'th'
  return `${n}${suffix}`
}

/**
 * Outpatients, one row each — booked time or walk-in token, the patient,
 * the doctor and where (room), the stage, and
 * that stage's actions. Narrow lists stack the status and actions under the patient, never sideways.
 */
export function OutpatientList({
  rows,
  today,
  onOpenPatient,
  renderActions,
  emptyTitle,
  emptyDescription,
  groupLabel,
  now,
  nextId,
}: {
  rows: OutpatientRow[]
  today: string
  onOpenPatient: (patientId: string) => void
  renderActions: (row: OutpatientRow) => ReactNode
  emptyTitle: string
  emptyDescription?: string
  /** The redesign: the active filter's status word, whose pill is then left off (it would repeat on every row). */
  groupLabel?: string
  /** The facility clock, for a booking's "in N min" (the redesign's timing column). */
  now?: number
  /** The redesign: the row the Next patient card names; its timing column says "Next". */
  nextId?: string
}) {
  const care = usePatientCareStatus()
  if (rows.length === 0) {
    return <EmptyState illustration={<AppointmentIllustration className="h-11 w-11" />} title={emptyTitle} description={emptyDescription} />
  }
  // The redesign's "Now" line: between the bookings already due and those still to come, when both are on the list.
  const nowAt = V2 && now !== undefined ? rows.findIndex((r) => r.at > now) : -1
  const showNow = nowAt > 0
  return (
    // One grid for the whole list (each row is a subgrid), so the time, patient, status and actions start
    // at the same place on every row. The patient column is as wide as the longest patient line, up to 45%
    // of the list, and the status column up to 14rem; the spare width sits left of the actions, never
    // between a name and its status. Four columns once the list is 896 px wide; narrower lists put the
    // actions (and on a phone the status, with the actions across the row) under the patient. The empty
    // first and last columns, with the gap, are the row's side padding (a subgrid row's own padding would
    // eat into its first and last columns). The status column is as wide as its widest badge (a note under
    // it wraps, it doesn't widen it). A row without the more-options menu keeps the menu's width free on
    // the right (its width, border and the gap), so the buttons before the menu end at the same edge on
    // every row.
    <div className="@container">
    {/* The redesign adds a column for the doctor and the room: time | patient | doctor | status | actions. */}
    <ul
      className={
        V2
          ? 'grid grid-cols-[0_4.5rem_minmax(0,1fr)_0] gap-x-4 divide-y divide-border-soft @2xl:grid-cols-[0_4.75rem_minmax(0,1fr)_minmax(0,1fr)_11rem_0] @4xl:grid-cols-[0_4.75rem_minmax(0,1.15fr)_minmax(0,1fr)_11rem_auto_0] @[80rem]:grid-cols-[0_4.75rem_minmax(0,22rem)_minmax(0,18rem)_11rem_minmax(0,1fr)_0]'
          : 'grid grid-cols-[0_4.5rem_minmax(0,1fr)_0] gap-x-4 divide-y divide-border-soft @2xl:grid-cols-[0_4.75rem_fit-content(45%)_fit-content(14rem)_minmax(0,1fr)_0] @4xl:grid-cols-[0_4.75rem_fit-content(45%)_fit-content(14rem)_minmax(18rem,1fr)_0]'
      }
    >
      {rows.map((row, index) => {
        const status = statusOf(row)
        const late = V2 ? lateSeverity(row.lateMinutes) : 'none'
        const isNext = V2 && row.id === nextId
        return (
          <Fragment key={row.id}>
          {showNow && index === nowAt ? (
            <li className="col-span-full flex items-center gap-3 py-1.5 pl-4 pr-4" data-testid="now-line">
              <span className="sr-only">Now, {formatTimestampTime(now!)}. Bookings below are still to come.</span>
              <span aria-hidden="true" className="text-xs font-semibold tabular-nums text-[var(--fo-navy)]">Now · {formatTimestampTime(now!)}</span>
              <span aria-hidden="true" className="h-px flex-1 bg-[var(--fo-navy)] opacity-40" />
            </li>
          ) : null}
          <li
            data-testid="outpatient-row"
            className={cn(
              'outpatient-row col-span-full grid min-h-16 grid-cols-subgrid items-center gap-y-2 py-3 transition-colors hover:bg-surface-2',
              // The redesign: lateness by how late (see lateSeverity).
              late === 'amber' ? 'outpatient-row-late-amber' : late === 'coral' ? 'outpatient-row-late-coral' : null,
            )}
          >
            <div data-col="time" className="col-start-2 self-start pt-1.5 @2xl:self-center @2xl:pt-0">
              <p className={cn('text-sm font-semibold tabular-nums', V2 ? 'text-[var(--fo-navy)]' : 'text-ink-muted')}>{formatTime(row.time)}</p>
              {row.stage === 'upcoming' ? <p className="truncate text-2xs text-ink-subtle">{relativeDayLabel(row.date, today)}</p> : null}
            </div>
            <div data-col="patient" className="flex min-w-0 items-center gap-2.5">
              {row.patient ? (
                V2 ? (
                  // The redesign's initials: the doctor's tint (the same doctor, the same colour), with the
                  // status as a dot in its family's accent (the words in the status column carry the meaning).
                  <span aria-hidden="true" className={cn('relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold text-[var(--fo-doc-ink)]', doctorTint(row.provider?.name))}>
                    {initialsOf(row.patient.name)}
                    <span className={cn('absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-[var(--fo-white)]', FAMILY_DOT[statusStyle(status.label).family])} />
                  </span>
                ) : (
                  <Avatar name={row.patient.name} initials={initialsOf(row.patient.name)} size="sm" />
                )
              ) : null}
              <div className="min-w-0 flex-1">
                <p className="flex min-w-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => row.patient && onOpenPatient(row.patient.patientId)}
                    title={row.patient?.name}
                    className={cn('focus-ring -my-3 min-w-0 truncate rounded py-3 text-left font-semibold text-ink underline-offset-2 hover:underline', V2 ? 'text-[15px]' : 'text-sm')}
                  >
                    {row.patient?.name ?? '—'}
                  </button>
                  <PatientStatusIcons status={row.patient ? care[row.patient.patientId] : undefined} hideVisitToday={V2} />
                </p>
                {V2 ? (
                  <p className="truncate text-[13px] tabular-nums text-ink-muted">{row.patient?.uhid}</p>
                ) : (
                  <p className="truncate text-xs text-ink-muted">
                    {row.provider?.name ?? '—'} ·{' '}
                    {row.mode === 'Teleconsult' ? 'Video visit' : (row.provider?.room ?? 'In person')}{' '}
                    · {row.patient?.uhid}
                  </p>
                )}
              </div>
            </div>
            {V2 ? (
              <div data-col="doctor" className="col-start-3 min-w-0 @2xl:col-start-auto">
                <p className="truncate text-[13px] font-medium text-[var(--fo-ink)]" title={row.provider?.name}>
                  {row.provider?.name ?? '—'}
                </p>
                <p className="truncate text-[13px] text-ink-muted">{row.mode === 'Teleconsult' ? 'Video visit' : (row.provider?.room ?? 'In person')}</p>
              </div>
            ) : null}
            {V2 ? (
              // The redesign's status column: a fixed 11rem, never wrapping, so every row is one height.
              // Waiting shows how long and the place in the queue; other states their pill and note.
              <div data-col="status" className="col-start-3 flex min-w-0 flex-col items-start justify-center gap-0.5 overflow-hidden @2xl:col-start-auto">
                {status.label === 'Waiting for consultation' && row.token?.waitingMinutes != null ? (
                  <>
                    <span className={cn('max-w-full truncate text-[13px] font-semibold', row.token.waitingMinutes >= LONG_WAIT_MINUTES ? 'text-[var(--fo-warn-fg)]' : 'text-[var(--fo-ink)]')}>
                      {row.token.waitingMinutes} min waiting
                    </span>
                    {row.token.position ? <span className="max-w-full truncate text-xs text-ink-muted">{ordinal(row.token.position)} in queue</span> : null}
                  </>
                ) : (
                  <>
                    {status.label === groupLabel ? null : <StatusChip label={status.label} />}
                    {/* Without a pill, a booking still to arrive says when: "in N min" (or "due now"). */}
                    {status.label === groupLabel && row.stage === 'to-check-in' && !row.lateMinutes && now !== undefined ? (
                      <span className="max-w-full truncate text-[13px] font-medium text-ink-muted">{isNext ? 'Next · ' : ''}{dueText(row.at, now)}</span>
                    ) : null}
                    {status.note ? (
                      <span
                        title={status.note}
                        className={cn(
                          'max-w-full truncate',
                          late === 'coral' ? 'text-[13px] font-semibold text-[var(--fo-critical-fg)]' : late !== 'none' ? 'text-[13px] font-semibold text-[var(--fo-warn-fg)]' : 'text-xs tabular-nums text-ink-muted',
                        )}
                      >
                        {isNext && row.lateMinutes ? 'Next · ' : ''}
                        {status.note}
                      </span>
                    ) : null}
                  </>
                )}
              </div>
            ) : (
            <div data-col="status" className="col-start-3 flex min-w-0 flex-col items-start gap-0.5 @2xl:col-start-auto">
              <Badge tone={status.tone}>{status.label}</Badge>
              {status.note ? (
                <span className={cn('w-0 min-w-full', row.lateMinutes ? 'text-xs font-medium text-warning-fg' : 'text-xs tabular-nums text-ink-muted')}>{status.note}</span>
              ) : null}
            </div>
            )}
            <div data-col="actions" className={cn('flex min-w-0 flex-wrap items-center gap-2 @4xl:col-auto @4xl:justify-end @4xl:pr-[calc(3.25rem+2px)] @4xl:has-[[data-row-menu]]:pr-0', V2 ? 'col-[3/-2] @4xl:flex-nowrap' : 'col-[2/-2] @2xl:col-[3/span_3]')}>
              {renderActions(row)}
            </div>
          </li>
          </Fragment>
        )
      })}
    </ul>
    </div>
  )
}
