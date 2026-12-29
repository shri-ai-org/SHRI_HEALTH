/**
 * The visit page's Summary (Vimal, 29 Dec): the patient on four equal cards, open from the start, from
 * one call (`GET /patients/{patientId}/overview`). A long list shows its first lines and "+N more" opens
 * the rest in place. The test results show each test's latest value, its flag and its trend. Past notes,
 * past visits, every result with its graph and the stroke flowsheet open under the cards, so looking
 * something up never leaves the visit.
 */
import { Component, Suspense, useId, useState, type ReactNode } from 'react'
import { Brain, CalendarDays, ChevronDown, ChevronRight, ClipboardList, FileText, FlaskConical, HeartPulse, Lock, Pill as PillIcon, RotateCcw, TriangleAlert, type LucideIcon } from 'lucide-react'

import type { Patient } from '@/data/kit'

import type { OverviewTrend } from '../../../../src/api/generated/model'
import { formatDate } from '../../../shri-health/format'
import { conceptText, latest, overviewLines, readOverview, trendTitle, worsening } from '../../../shri-health/overview'
import { previousNotesOn } from '../../../shri-health/previousNotes'
import { forget } from '../../../shri-health/resource'
import { unitText, usePatientLabResults } from '../../../shri-health/results'
import { visitWorkspaceOn } from '../../../shri-health/visitWorkspace'
import { cn } from '../lib/cn'
import { isNoKnownAllergy, saysNoKnownAllergies } from '../logic/glance'
import { FLAG_WORD, formatValue, labSeries, type LabSeries } from '../logic/labTrends'
import { LabTrendCard } from '../record/LabTrendCard'
import { EmptyState } from '../ui/EmptyState'
import { Chip, Icon, Pill, Skeleton } from '../ui/primitives'
import { Sparkline } from '../ui/Sparkline'
import { SidePanel, SidePanelProvider, useSidePanel } from './SidePanel'
import { StrokeFlowsheet } from './StrokeFlowsheet'
import { VisitChartResults } from './VisitChartResults'
import { VisitPreviousNotes } from './VisitPreviousNotes'

const SHOWN = 5

/** The first lines, then "+N more" in place. `undefined` items: the role may not read them. */
function Lines<T>({ items, empty, row, what }: { items: T[] | undefined; empty: string; row: (x: T) => ReactNode; what: string }) {
  const [all, setAll] = useState(false)
  const list = useId()
  if (items === undefined) return <p className="text-sh-text-2">Not available for your role.</p>
  if (items.length === 0) return <p className="text-sh-text-2">{empty}</p>
  const more = items.length - SHOWN
  return (
    <>
      <ul id={list} className="flex flex-col">
        {(all ? items : items.slice(0, SHOWN)).map((x, i) => (
          <li key={i} className="border-t border-sh-line py-[5px] [overflow-wrap:anywhere] first:border-t-0">
            {row(x)}
          </li>
        ))}
      </ul>
      {more > 0 && (
        <button type="button" aria-expanded={all} aria-controls={list} aria-label={all ? `Show fewer ${what}` : `${more} more ${what}`} onClick={() => setAll(!all)}
          className="min-h-[28px] rounded-[6px] text-left text-[12.5px] font-semibold text-sh-text-2 underline underline-offset-[3px] hover:text-sh-text max-[1023px]:min-h-[44px]">
          {all ? 'Show fewer' : `+${more} more`}
        </button>
      )}
    </>
  )
}
const text = (x: string) => x

const LAB_TRENDS = new Set<OverviewTrend['kind']>(['a1c', 'ldl', 'egfr'])

function SummaryCard({ icon, title, right, children }: { icon: LucideIcon; title: string; right?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col rounded-[20px] bg-sh-card p-[14px] text-[13px] text-sh-text">
      <div className="mb-[8px] flex items-center gap-[8px]">
        <span className="grid size-[28px] shrink-0 place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={icon} size={15} /></span>
        <h3 className="min-w-0 flex-1 text-[14px]/[1.25] font-semibold">{title}</h3>
        {right}
      </div>
      {children}
    </section>
  )
}

function Part({ title, right, children }: { title: string; right?: ReactNode; children: ReactNode }) {
  return (
    <div className="[&+&]:mt-[10px]">
      <h4 className="mb-[2px] flex items-center gap-[8px] text-[12px] font-semibold text-sh-text-2">{title}{right}</h4>
      {children}
    </div>
  )
}

function TrendRow({ t }: { t: OverviewTrend }) {
  const points = t.points.map((p) => ({ at: new Date(p.effectiveAt), value: Number(p.value) })).filter((p) => Number.isFinite(p.value))
  return (
    <div className="flex min-h-[28px] items-center gap-[8px]">
      <span className="min-w-0 flex-1">
        <span className="block text-[12px]/[1.25] text-sh-text-2">{t.display}</span>
        <span className={cn('block tabular-nums', worsening(t) ? 'font-semibold text-sh-warn-fg' : 'font-medium')}>
          {latest(t)}
          {worsening(t) && <span className="sr-only"> (worsening)</span>}
        </span>
      </span>
      <span title={trendTitle(t)} className="shrink-0">
        <Sparkline bare label={t.display} unit={unitText(t.unit ?? '')} points={points} />
      </span>
    </div>
  )
}

/** One test: its latest value with the flag in a word, the day it was taken, and the line of its values. */
function ResultRow({ s }: { s: LabSeries }) {
  const last = s.readings[s.readings.length - 1]!
  return (
    <div className="flex min-h-[28px] items-center gap-[8px]">
      <span className="min-w-0 flex-1">
        <span className="block text-[12px]/[1.25] text-sh-text-2">{s.name} · {formatDate(last.at)}</span>
        <span className={cn('block tabular-nums', last.flag ? 'font-semibold text-sh-warn-fg' : 'font-medium')}>
          {formatValue(last.value)}{s.unit && ` ${s.unit}`}{last.flag && ` · ${FLAG_WORD[last.flag]}`}
        </span>
      </span>
      <Sparkline bare width={72} label={s.name} unit={s.unit ?? ''} points={s.readings.map((x) => ({ at: new Date(x.at), value: x.value }))} />
    </div>
  )
}

/** Each test's latest value, the ones outside their range first. */
function LatestResults({ patientId }: { patientId: string }) {
  const labs = usePatientLabResults(patientId)
  if (labs.denied) return <p className="text-sh-text-2">Not available for your role.</p>
  const series = labSeries(labs.items)
  const flagged = (s: LabSeries) => Number(!!s.readings[s.readings.length - 1]!.flag)
  const rows = [...series].sort((a, b) => flagged(b) - flagged(a))
  return <Lines items={rows} empty={labs.items.length > 0 ? 'Only written results on file.' : 'No test results on file yet.'} what="test results" row={(s) => <ResultRow s={s} />} />
}

interface CardsProps {
  patientId: string
  /** "See all" of the test results: the reports and graphs under the cards. */
  resultsOpen: boolean
  lookUpId: string
  onResults: () => void
}

function Cards({ patientId, resultsOpen, lookUpId, onResults }: CardsProps) {
  const r = readOverview(patientId)
  if (r.denied) return <EmptyState icon={Lock} why="You do not have access to this patient's overview." />
  const o = r.overview
  const known = o.allergies?.filter((a) => !isNoKnownAllergy(a))
  const noneKnown = saysNoKnownAllergies(o.allergies)
  const lines = overviewLines({ ...o, allergies: known })
  const past = o.medications?.past ?? []
  const medications = o.unavailable.includes('medications') ? undefined : (o.medications?.active ?? [])
  // What was measured first; a value never measured says so after it. The lab trends are on the results card.
  const trends = o.trends.filter((t) => !LAB_TRENDS.has(t.kind)).sort((a, b) => Number(b.points.length > 0) - Number(a.points.length > 0))
  return (
    <div className="@container">
      <div className="grid grid-cols-1 gap-[12px] @min-[560px]:grid-cols-2 @min-[940px]:grid-cols-4">
        <SummaryCard icon={HeartPulse} title="Vitals and care gaps">
          <Part title="Vitals">
            <Lines items={o.unavailable.includes('trends-vitals') ? undefined : trends} empty="No vitals on file yet." what="vitals" row={(t) => <TrendRow t={t} />} />
          </Part>
          <Part title="Care gaps" right={(o.careGaps ?? []).some((g) => g.status === 'overdue') ? <Chip tone="warn" word="Overdue" /> : undefined}>
            <Lines items={lines.careGaps} empty="No open care gaps." what="care gaps" row={text} />
            {o.careGapsPartial && <p className="mt-[4px] text-[12px] text-sh-text-2">Some checks were not run because your role can’t read what they need.</p>}
          </Part>
        </SummaryCard>
        <SummaryCard icon={ClipboardList} title="Problems and allergies">
          <Part title="Problems">
            <Lines items={lines.problems} empty="No problems recorded." what="problems" row={text} />
          </Part>
          <Part title="Allergies">
            <Lines items={lines.allergies} empty={noneKnown ? 'No known allergies' : 'Allergies not recorded.'} what="allergies" row={(a) => <span className="font-medium text-sh-crit-fg">{a}</span>} />
          </Part>
        </SummaryCard>
        <SummaryCard icon={PillIcon} title="Current medications">
          <Lines items={medications} empty="No active medications." what="medications" row={(m) => (
            <>
              <span className="block font-medium">{conceptText(m.medication)}</span>
              {m.dosageText && <span className="block text-[12.5px] text-sh-text-2">{m.dosageText}</span>}
            </>
          )} />
          {past.length > 0 && (
            <Part title="Past">
              <Lines items={past.map((m) => `${conceptText(m.medication)} · ${formatDate(m.recordedAt)}`)} empty="" what="past medications" row={text} />
            </Part>
          )}
        </SummaryCard>
        <SummaryCard icon={FlaskConical} title="Test results and trends" right={
          <button type="button" aria-expanded={resultsOpen} aria-controls={lookUpId} aria-label={resultsOpen ? 'Hide all test results' : 'See all test results'} onClick={onResults}
            className="min-h-[28px] shrink-0 rounded-[6px] text-[12.5px] font-semibold text-sh-text-2 underline underline-offset-[3px] hover:text-sh-text max-[1023px]:min-h-[44px]">
            {resultsOpen ? 'Hide' : 'See all'}
          </button>
        }>
          <SummaryBoundary what="The test results" onRetry={() => forget(`lab-results:${patientId}`)}>
            <Suspense fallback={<Skeleton className="h-[120px] w-full rounded-[12px]" />}>
              <LatestResults patientId={patientId} />
            </Suspense>
          </SummaryBoundary>
        </SummaryCard>
      </div>
    </div>
  )
}

/** The list on the left and the item opened from it beside it, both in the page. */
function WithDetail({ children }: { children: ReactNode }) {
  return (
    <SidePanelProvider>
      <Split>{children}</Split>
    </SidePanelProvider>
  )
}
function Split({ children }: { children: ReactNode }) {
  const { current } = useSidePanel()
  return (
    <div className="@container">
      <div className={cn('grid grid-cols-1 gap-[16px]', current && '@min-[760px]:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]')}>
        <div className="min-w-0 rounded-[20px] bg-sh-card p-[16px]">{children}</div>
        <SidePanel />
      </div>
    </div>
  )
}

function Trends({ patientId }: { patientId: string }) {
  const labs = usePatientLabResults(patientId)
  return labs.denied ? null : <LabTrendCard reports={labs.items} />
}

/** The visits before this one, newest first, from the overview already read. */
function PastVisits({ patientId, openEncounterId }: { patientId: string; openEncounterId: string }) {
  const r = readOverview(patientId)
  const o = r.denied ? undefined : r.overview
  if (!o || o.unavailable.includes('visits')) return <p className="text-[13px] text-sh-text-2">Not available for your role.</p>
  // The visit on screen is not a past one (visual audit, item 12).
  const visits = (o.visits ?? []).filter((v) => v.id !== openEncounterId)
  if (visits.length === 0) return <EmptyState compact icon={CalendarDays} why="No past visits." />
  return (
    <section aria-label="Past visits" className="flex flex-col gap-[8px] rounded-[20px] bg-sh-card p-[16px]">
      <ul className="grid grid-cols-1 gap-[8px] min-[760px]:grid-cols-2">
        {visits.map((v) => (
          <li key={v.id} className="rounded-[14px] bg-sh-inner px-[12px] py-[8px]">
            <span className="block text-[14px] font-semibold text-sh-text">{v.types?.[0] ? conceptText(v.types[0]) : v.class === 'VR' ? 'Video visit' : 'Office visit'}</span>
            <span className="text-[12px] tabular-nums text-sh-text-2">{formatDate(v.startedAt)}{v.renderingProvider && ` · ${v.renderingProvider.displayName}`}</span>
          </li>
        ))}
      </ul>
      {o.visitsHasMore && <p className="text-[12px] text-sh-text-2">The most recent visits. Older ones are on the patient’s chart.</p>}
    </section>
  )
}

type Look = 'notes' | 'visits' | 'results' | 'flowsheet'

interface LookUpProps {
  patient: Patient
  encounterId: string
  open: Look | null
  setOpen: (look: Look | null) => void
  body: string
}

function LookUp({ patient, encounterId, open, setOpen, body }: LookUpProps) {
  const parts: { key: Look; label: string; icon: LucideIcon; on: boolean }[] = [
    { key: 'notes', label: 'Past notes', icon: FileText, on: previousNotesOn() },
    { key: 'visits', label: 'Past visits', icon: CalendarDays, on: true },
    { key: 'flowsheet', label: 'Stroke flowsheet', icon: Brain, on: visitWorkspaceOn() },
  ]
  return (
    <>
      <div role="group" aria-label="Look up in the chart" className="flex flex-wrap gap-[8px]">
        {parts.filter((p) => p.on).map((p) => (
          <Pill key={p.key} variant={open === p.key ? 'primary' : 'card'} size="md" icon={p.icon} aria-expanded={open === p.key} aria-controls={body} onClick={() => setOpen(open === p.key ? null : p.key)}>
            {p.label}
            <Icon icon={open === p.key ? ChevronDown : ChevronRight} size={14} />
          </Pill>
        ))}
      </div>
      <div id={body}>
        <SummaryBoundary key={open} what="This part of the chart" onRetry={() => forget(open === 'visits' ? `overview:${patient.id}` : `lab-results:${patient.id}`)}>
          <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading…</p>}>
            {open === 'notes' && <WithDetail><VisitPreviousNotes patientId={patient.id} encounterId={encounterId} /></WithDetail>}
            {open === 'visits' && <PastVisits patientId={patient.id} openEncounterId={encounterId} />}
            {open === 'results' && (
              <div className="flex flex-col gap-[12px]">
                <Trends patientId={patient.id} />
                <WithDetail><VisitChartResults patient={patient} /></WithDetail>
              </div>
            )}
            {open === 'flowsheet' && <StrokeFlowsheet patientId={patient.id} encounterId={encounterId} />}
          </Suspense>
        </SummaryBoundary>
      </div>
    </>
  )
}

class SummaryBoundary extends Component<{ what: string; onRetry: () => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <EmptyState compact icon={TriangleAlert} why={`${this.props.what} could not be loaded.`}
        action={
          <button type="button" className="inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[12px] text-[13px] font-medium hover:bg-sh-hover"
            onClick={() => { this.props.onRetry(); this.setState({ failed: false }) }}>
            <Icon icon={RotateCcw} size={13} /> Try again
          </button>
        } />
    )
  }
}

function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading the patient overview" className="@container">
      <div className="grid grid-cols-1 gap-[12px] @min-[560px]:grid-cols-2 @min-[940px]:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[220px] w-full rounded-[20px]" />)}
      </div>
    </div>
  )
}

export function VisitSummary({ patient, encounterId }: { patient: Patient; encounterId: string }) {
  const [open, setOpen] = useState<Look | null>(null)
  const body = useId()
  return (
    <div className="flex min-w-0 flex-col gap-[10px]">
      <SummaryBoundary what="The patient overview" onRetry={() => forget(`overview:${patient.id}`)}>
        <Suspense fallback={<Loading />}>
          <Cards patientId={patient.id} resultsOpen={open === 'results'} lookUpId={body} onResults={() => setOpen(open === 'results' ? null : 'results')} />
        </Suspense>
      </SummaryBoundary>
      <LookUp patient={patient} encounterId={encounterId} open={open} setOpen={setOpen} body={body} />
    </div>
  )
}
