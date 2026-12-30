/**
 * §5 — My Day (`/`). Greeting and the KPI strip run the full width; under them one patient list,
 * Patients Today, with the Calendar and To-do beside it from 768px (stacked under it on a phone).
 * Every card is as tall as what it holds and only the page scrolls. The day's timeline and its
 * schedule cards repeated the list, so with the API they are gone (Vimal, 29 Dec); the sample
 * build keeps its own (`TodayPanel`) and Needs Action.
 *
 * The screen states are the old S-06-01's (`src/screens/m06/S0601.tsx`):
 * LOADING, EMPTY with its copy, OFFLINE and STALE above the KPIs, AI-OFF's one
 * quiet line, and — what C-37 promises — the mark-seen queue syncing, with a
 * toast, the moment the device is back online.
 */

import { BellRing, Sunrise } from 'lucide-react'
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

import { NOW } from '@/data/format'
import { summaryPatient } from '../../../shri-health/kit'
import { useClinical } from '@/store/clinical'
import { useUI } from '@/store/ui'

import { cn } from '../lib/cn'
import { useAiFeatureUp } from '../../../shri-health/aiStatus'
import { hasPermission } from '../../../shri-health/opd'
import { AI_MORNING_BRIEF_ON } from '../logic/assistant'
import { useAiActive, useForcedState } from '../state/ai'
import { useShri } from '../state/store'
import { Card, Pill, RoundButton, Skeleton } from '../ui/primitives'
import { AiOffLine, ErrorFrame, OfflineStrip, StaleChip } from '../ui/states'

import { Greeting } from './Greeting'
import { KpiStrip } from './KpiStrip'
import { Calendar } from './Calendar'
import { NeedsAction } from './NeedsAction'
import { PatientsToday } from './PatientsToday'
import { TodayPanel } from './TodayPanel'
import { TodoNotes } from './TodoNotes'
import { useMyDay } from './useMyDay'

/** Patients Today, and the Calendar and To-do beside it. */
const LOWER = 'mt-[14px] grid grid-cols-1 items-start gap-[16px] md:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_400px]'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

/** With the API: the way into the AI morning brief (D116), behind its flag and while the AI works. */
function BriefButton() {
  const navigate = useNavigate()
  const aiActive = useAiActive()
  const up = useAiFeatureUp('morning-brief')
  // MD and APP only (D116): a role without chart-summaries:create never sees it.
  if (!AI_MORNING_BRIEF_ON || !aiActive || !up || !hasPermission('chart-summaries:create')) return null
  return (
    <Pill variant="accent" size="md" icon={Sunrise} onClick={() => navigate('/brief')}>
      Morning brief
    </Pill>
  )
}

export function MyDayPage() {
  const forcedState = useForcedState()
  const pendingSeen = useClinical((s) => s.pendingSeen)
  const flushPendingSeen = useClinical((s) => s.flushPendingSeen)
  const toast = useUI((s) => s.toast)

  // C-37's promise kept: what was queued while offline actually syncs.
  useEffect(() => {
    if (forcedState !== 'OFFLINE' && pendingSeen.length > 0) {
      const n = pendingSeen.length
      flushPendingSeen(NOW.toISOString())
      toast({ tone: 'success', title: `${n} queued ${n === 1 ? 'update' : 'updates'} synced`, detail: 'Nothing was lost while you were offline.' })
    }
  }, [forcedState, pendingSeen, flushPendingSeen, toast])

  if (forcedState === 'LOADING') return <PageSkeleton />

  return (
    <div data-screen-id="S-06-01" className="flex flex-col">
      <div className="flex items-start justify-between gap-[12px]">
        <Greeting />
        {/* A demo control, DEV-only and desktop-only, as in the old build. */}
        {import.meta.env.DEV && !REAL_API && <SimulateCritical />}
        {REAL_API && <BriefButton />}
      </div>

      {forcedState === 'OFFLINE' && <OfflineStrip className="mt-[14px]" />}
      {forcedState === 'STALE' && <StaleChip className="mt-[14px] self-start" />}
      {forcedState === 'AI-OFF' && <AiOffLine className="mt-[14px]" />}

      <KpiStrip />

      {forcedState === 'ERROR' ? (
        <ErrorFrame className="mt-[14px]" />
      ) : forcedState === 'EMPTY' ? (
        <Card className="mt-[14px] flex-1 items-center justify-center text-center">
          <p className="text-[17px] font-medium text-sh-text">Nothing is waiting on you.</p>
          <p className="mt-[8px] max-w-[440px] text-[14px] text-sh-text-2">
            No session is open, you have no inpatients assigned, and nothing is left to review. A session starting or a patient being admitted under you
            would put something here.
          </p>
        </Card>
      ) : (
        <>
          {!REAL_API && <TodayPanel className="mt-[14px]" />}
          <div className={LOWER}>
            <PatientsToday />
            <aside className="flex flex-col gap-[16px]" aria-label="Calendar and to-do">
              <Calendar />
              <TodoNotes />
            </aside>
          </div>
          <NeedsAction className="mt-[16px]" />
        </>
      )}
    </div>
  )
}

/**
 * Acceptance test 7. There is no backend and no service worker, so a "push" is
 * simulated: a critical toast, plus a real Notification where the browser
 * grants one, and the Quick-Panel opens on the patient.
 */
function SimulateCritical() {
  const { ranked } = useMyDay()
  const toast = useUI((s) => s.toast)
  const openQuickPanel = useShri((s) => s.openQuickPanel)

  function simulate() {
    const worst = ranked.find((i) => i.urgency === 'critical') ?? ranked[0]
    if (!worst) return
    const p = summaryPatient(worst.patientId)
    toast({ tone: 'critical', title: `${worst.reason} — ${p.name}`, detail: worst.detail })
    if ('Notification' in window) {
      void Notification.requestPermission().then((granted) => {
        if (granted === 'granted') new Notification(`${worst.reason} — ${p.name}`, { body: worst.detail })
      })
    }
    openQuickPanel(worst)
  }

  return <RoundButton icon={BellRing} size={44} variant="control" label="Simulate a critical event (demo)" className="max-lg:hidden" onClick={simulate} />
}

/** §11 LOADING — blocks where the cards will be. */
function PageSkeleton() {
  return (
    <div className="flex flex-col" aria-busy="true" aria-label="Loading Dashboard">
      <Skeleton className="h-[36px] w-[360px] max-w-full" />
      <Skeleton className="mt-[8px] h-[18px] w-[420px] max-w-full" />
      <div className="mb-[2px] mt-[14px] grid h-[74px] grid-cols-6 gap-[12px] max-lg:h-auto max-lg:grid-cols-3 max-sm:flex max-sm:overflow-hidden">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-[74px] rounded-sh-kpi max-sm:w-[min(52vw,212px)] max-sm:shrink-0" />
        ))}
      </div>
      <div className={LOWER}>
        <SkeletonCard rows={9} />
        <aside className="flex flex-col gap-[16px]">
          <SkeletonCard rows={5} />
          <SkeletonCard rows={2} />
        </aside>
      </div>
    </div>
  )
}

function SkeletonCard({ rows, className }: { rows: number; className?: string }) {
  return (
    <Card className={cn('gap-[10px]', className)}>
      <Skeleton className="mb-[6px] h-[22px] w-[140px]" />
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-[40px]" />
      ))}
    </Card>
  )
}
