import { ChevronRight, FileText, Video } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { PortalAppointment } from '../../../api/generated/model'
import { EmptyState, formatTime } from '../../../design-system'
import { pathEnabled } from '../features'
import { Link } from '../router'
import { AppointmentStatusBadge, Pager, usePaged } from '../ui'
import { isJoinableVideoVisit, videoJoinWindow } from '../videoVisit'
import { Panel, Segmented } from './parts'
import { onPastRequested, takePastNext } from './pastTab'

/** The redesign's appointment list: one list at a time, Upcoming or Past, rows grouped by date. */
export function RedesignAppointmentList({ upcoming, past }: { upcoming: PortalAppointment[]; past: PortalAppointment[] }) {
  const [when, setWhen] = useState<'upcoming' | 'past'>(() => (takePastNext() ? 'past' : 'upcoming'))
  // "Visit summaries" picked while this list already shows: switch to Past and use the request up.
  useEffect(
    () =>
      onPastRequested(() => {
        if (takePastNext()) setWhen('past')
      }),
    [],
  )
  const list = when === 'upcoming' ? [...upcoming].sort((a, b) => a.startAt.localeCompare(b.startAt)) : [...past].sort((a, b) => b.startAt.localeCompare(a.startAt))
  return (
    <div className="space-y-4">
      <Segmented
        label="Which appointments"
        value={when}
        onChange={setWhen}
        options={[
          { value: 'upcoming', label: `Upcoming (${upcoming.length})` },
          { value: 'past', label: `Past (${past.length})` },
        ]}
      />
      <div role="tabpanel" id={`panel-${when}`} aria-labelledby={`tab-${when}`}>
        {/* The old section headings, now the tabs' labels; kept for screen readers. */}
        <h2 className="sr-only">{when === 'upcoming' ? 'Upcoming Appointments' : 'Past Appointments'}</h2>
        {list.length === 0 ? (
          when === 'upcoming' ? (
            <EmptyState title="No upcoming appointments" description='Use "Add appointment" to book one.' />
          ) : (
            <EmptyState title="No past appointments" />
          )
        ) : (
          <Rows key={when} list={list} pageSize={when === 'past' ? 5 : list.length} />
        )}
      </div>
    </div>
  )
}

/** Past visits page by five, as before; upcoming ones are all listed. Rows sit under date headings. */
function Rows({ list, pageSize }: { list: PortalAppointment[]; pageSize: number }) {
  const paged = usePaged(list, pageSize)
  const [now] = useState(() => new Date())
  const groups: Array<{ day: string; rows: PortalAppointment[] }> = []
  for (const a of paged.rows) {
    const day = new Intl.DateTimeFormat('en-US', { timeZone: a.timeZone, weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(a.startAt))
    const last = groups[groups.length - 1]
    if (last && last.day === day) last.rows.push(a)
    else groups.push({ day, rows: [a] })
  }
  return (
    <>
      <div className="space-y-6">
        {groups.map((g) => (
          <section key={g.day} aria-label={g.day}>
            <h3 className="mb-2 text-sm font-semibold text-(--rd-muted)">{g.day}</h3>
            <Panel>
              <ul className="divide-y divide-(--rd-line)">
                {g.rows.map((a) => {
                  const tz = a.timeZone
                  const to = a.status !== 'booked' && a.visitSummaryId ? `/visit-summaries/${a.visitSummaryId}` : `/appointments/${a.id}`
                  const join = pathEnabled('/video-visit') && isJoinableVideoVisit(a, now) && videoJoinWindow(a, now).open
                  return (
                    <li key={a.id} className={join ? 'rd-rule-navy' : undefined}>
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:flex-nowrap">
                        <Link to={to} className="rd-row -mx-2 flex min-h-14 min-w-0 flex-1 basis-full items-start gap-4 rounded-lg px-2 py-1 hover:bg-(--rd-hover) sm:basis-auto">
                          <TimeCell instant={a.startAt} timeZone={tz} />
                          <span className="min-w-0 flex-1">
                            <span className="sr-only">{`${g.day}. `}</span>
                            <span className="block font-medium break-words text-(--rd-ink)">
                              {a.appointmentType.name} with {a.provider.displayName}
                            </span>
                            <span className="mt-0.5 flex min-w-0 items-center gap-1 text-sm text-(--rd-muted)">
                              {a.telehealth ? <Video aria-hidden="true" size={14} className="shrink-0" /> : null}
                              <span className="truncate" title={a.telehealth ? 'Video visit' : a.facility.name}>
                                {a.telehealth ? 'Video visit' : a.facility.name}
                              </span>
                            </span>
                            {/* The status shows on every row, as before ("Booked" too). */}
                            <span className="mt-1.5 flex flex-wrap items-center gap-2">
                              <AppointmentStatusBadge status={a.status} />
                              {a.status !== 'booked' && a.visitSummaryId ? (
                                <span className="inline-flex items-center gap-1 text-sm font-medium text-(--rd-current-ink)">
                                  <FileText aria-hidden="true" size={14} /> Visit summary
                                </span>
                              ) : null}
                            </span>
                          </span>
                          <ChevronRight aria-hidden="true" size={18} className="mt-1 shrink-0 text-(--rd-muted)" />
                        </Link>
                        {join ? (
                          <Link to={`/video-visit/${a.id}`} className="rd-pill ml-[6.75rem] sm:ml-0">
                            <Video aria-hidden="true" size={18} /> Join video visit
                          </Link>
                        ) : null}
                      </div>
                    </li>
                  )
                })}
              </ul>
            </Panel>
          </section>
        ))}
      </div>
      <Pager {...paged} noun="appointments" />
    </>
  )
}

/** The time large, the zone under it in small type ("9:30 AM" / "PST"). */
function TimeCell({ instant, timeZone }: { instant: string; timeZone: string }) {
  const parts = formatTime(instant, timeZone).split(' ')
  const zone = parts.length > 2 ? parts.slice(2).join(' ') : ''
  return (
    <span className="flex w-[5.75rem] shrink-0 flex-col pt-0.5">
      <span className="text-lg leading-tight font-semibold whitespace-nowrap text-(--rd-ink) tabular-nums">{parts.slice(0, 2).join(' ')}</span>
      {zone ? <span className="text-sm text-(--rd-muted)">{zone}</span> : null}
    </span>
  )
}
