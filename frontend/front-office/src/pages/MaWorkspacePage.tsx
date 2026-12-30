import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { PageHeader } from '../components/layout/PageHeader'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Card, CardTitle, StatusChip } from '../components/v2'
import { LANES, laneOf, type LaneKey } from '../components/frontoffice/queueLanes'
import { statusOf } from '../components/outpatient/OutpatientList'
import { RoomingFlow } from '../flows/rooming/RoomingFlow'
import { RoomingWorkspace } from '../flows/rooming/RoomingWorkspace'
import { useStoreValue } from '../hooks/useStore'
import { useNow } from '../hooks/useNow'
import { getOutpatients, type OutpatientRow } from '../domain/outpatientSelectors'
import { formatTime, todayKey } from '../domain/time'
import { cn } from '../utils/cn'
import { loadAppointments } from '../../shri-health/scheduling'
import { problemMessage } from '../../shri-health/client'
import { ClipboardList } from 'lucide-react'

/** The workspace's groups: checked-in patients by main's status words (no new statuses). */
const GROUPS: readonly LaneKey[] = ['waiting', 'ready', 'in-room']

/**
 * The medical assistant's workspace (VITE_FEATURE_FO_REDESIGN, for the roles that room: MA and
 * RN): master-detail. Left, today's checked-in patients grouped by status; right, the chosen
 * patient with the existing rooming flow (RoomingFlow, workspace layout). Rooming opens only for a
 * patient waiting for consultation, as from the Outpatients row on main.
 */
export function MaWorkspacePage() {
  const navigate = useNavigate()
  const now = useNow(15000)
  const today = todayKey(new Date(now))
  const { rows } = useStoreValue(getOutpatients, now, 'today', false, '')
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const detail = useRef<HTMLDivElement>(null)

  // Today's bookings, read again on each tick of the clock, as the dashboard does.
  useEffect(() => {
    let live = true
    loadAppointments(today, 1)
      .then(() => live && setLoadError(null))
      .catch((err: unknown) => live && setLoadError(problemMessage(err)))
    return () => {
      live = false
    }
  }, [today, now])

  const grouped = GROUPS.map((key) => ({ lane: LANES.find((l) => l.key === key)!, rows: rows.filter((row) => laneOf(row) === key) }))
  const all = grouped.flatMap((g) => g.rows)
  const selected = all.find((row) => row.id === selectedId) ?? grouped[0].rows[0] ?? null

  function choose(row: OutpatientRow) {
    setSelectedId(row.id)
    // Below 1024 px the patient sits under the list: bring it into view.
    if (window.matchMedia?.('(max-width: 63.98rem)').matches) requestAnimationFrame(() => detail.current?.scrollIntoView({ block: 'start' }))
  }

  return (
    <div>
      <PageHeader title="Today's patients" />
      {loadError ? (
        <div className="mt-4">
          <Alert tone="warning">{`Today's bookings could not be read from the server: ${loadError}`}</Alert>
        </div>
      ) : null}

      <div className="mt-4 grid grid-cols-1 gap-4 sm:mt-6 sm:gap-6 lg:grid-cols-[21.25rem_minmax(0,1fr)]">
        <Card as="nav" flush aria-labelledby="ma-queue" className="self-start overflow-hidden">
          <CardTitle id="ma-queue" label="Queue" count={all.length} icon={ClipboardList} family="waiting" className="border-b border-[var(--fo-hairline)] px-5 py-4" />
          {all.length === 0 ? (
            <p className="px-5 py-4 text-[13px] text-[var(--fo-muted)]">{LANES.find((l) => l.key === 'waiting')!.empty}</p>
          ) : (
            <ul className="flex flex-col divide-y divide-[var(--fo-hairline)]">
              {all.map((row) => {
                const on = row.id === selected?.id
                return (
                  <li key={row.id}>
                    <button
                      type="button"
                      aria-current={on ? 'true' : undefined}
                      onClick={() => choose(row)}
                      className={cn(
                        'relative grid min-h-16 w-full grid-cols-[4.25rem_minmax(0,1fr)] items-start gap-x-3 px-5 py-3 text-left hover:bg-[var(--fo-well)]',
                        // The chosen patient: slate tint and a navy rail (blue is kept for actions).
                        on && 'bg-[var(--fo-neutral-bg)] before:absolute before:inset-y-0 before:left-0 before:w-[3px] before:bg-[var(--fo-navy)]',
                      )}
                    >
                      <span className="pt-0.5 text-[13px] font-medium tabular-nums text-[var(--fo-muted)]">{formatTime(row.time)}</span>
                      <span className="flex min-w-0 flex-col items-start gap-1">
                        <span className="block w-full truncate text-[15px] font-semibold text-[var(--fo-ink)]">{row.patient?.name ?? '—'}</span>
                        {row.appointment?.reason ? <span className="block w-full truncate text-[13px] text-[var(--fo-muted)]">{row.appointment.reason}</span> : null}
                        {/* Waiting is the queue's own state: a pill only for the others. */}
                        {statusOf(row).label === 'Waiting for consultation' ? null : <StatusChip label={statusOf(row).label} />}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </Card>

        <div ref={detail} className="min-w-0 scroll-mt-4">
          {selected === null ? (
            <p className="py-3 text-sm text-[var(--fo-muted)]">No one is waiting.</p>
          ) : laneOf(selected) === 'waiting' && selected.appointment ? (
            <RoomingFlow key={selected.id} layout="workspace" params={{ appointment: selected.appointment.appointmentId }} onClose={() => setSelectedId(null)} />
          ) : (
            <RoomingWorkspace patient={selected.patient ?? undefined} reason={selected.appointment?.reason ?? ''} allergies={null}>
              <div className="flex flex-wrap items-center gap-3">
                <StatusChip label={statusOf(selected).label} />
                {selected.patient ? (
                  <Button variant="ghost" onClick={() => navigate(`/patients/${selected.patient!.patientId}`)}>
                    Open patient
                  </Button>
                ) : null}
              </div>
            </RoomingWorkspace>
          )}
        </div>
      </div>
    </div>
  )
}
