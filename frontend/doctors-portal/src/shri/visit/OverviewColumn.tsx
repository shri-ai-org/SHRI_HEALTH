/**
 * The consultation page's left column (#635 Stage 2): the patient overview in compact cards that
 * open on click, from one call (`GET /patients/{patientId}/overview`). Vitals and key labs stay
 * open with their sparklines; every other card is one line until opened. Behind
 * VITE_FEATURE_CONSULTATION_V2 (the page that mounts it).
 */
import { Component, Suspense, useId, useState, type ReactNode } from 'react'
import { Brain, ChevronDown, ChevronRight, ClipboardList, HeartPulse, History, ImageIcon, Lock, Pill as PillIcon, RotateCcw, Target, TriangleAlert, type LucideIcon } from 'lucide-react'

import type { OverviewTrend } from '../../../../src/api/generated/model'
import { formatDate } from '../../../shri-health/format'
import { conceptText, latest, overviewLines, readOverview, summary, trendTitle, worsening } from '../../../shri-health/overview'
import { forget } from '../../../shri-health/resource'
import { unitText } from '../../../shri-health/results'
import { EmptyState } from '../ui/EmptyState'
import { Chip, Icon, Skeleton } from '../ui/primitives'
import { Sparkline } from '../ui/Sparkline'

export function OverviewCard({ icon, title, line, right, defaultOpen = false, children }: {
  icon: LucideIcon; title: string; line?: string; right?: ReactNode; defaultOpen?: boolean; children?: ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  const body = useId()
  return (
    <section className="rounded-[20px] bg-sh-card text-sh-text">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls={body}
        className="flex min-h-[44px] w-full items-center gap-[10px] rounded-[20px] px-[16px] py-[8px] text-left hover:bg-sh-hover">
        <span className="grid size-[30px] shrink-0 place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={icon} size={16} /></span>
        <span className="shrink-0 text-[14px] font-semibold">{title}</span>
        <span className="min-w-0 flex-1 truncate text-[12.5px] text-sh-text-2">{!open && line}</span>
        {right}
        <Icon icon={open ? ChevronDown : ChevronRight} size={16} className="text-sh-text-3" />
      </button>
      {open && <div id={body} className="px-[16px] pb-[14px] text-[13px]">{children}</div>}
    </section>
  )
}

function List({ items, empty }: { items: string[] | undefined; empty: string }) {
  if (items === undefined) return <p className="text-sh-text-2">Not available for your role.</p>
  if (items.length === 0) return <p className="text-sh-text-2">{empty}</p>
  return <ul className="flex flex-col">{items.map((x, i) => <li key={i} className="border-t border-sh-line py-[6px] first:border-t-0">{x}</li>)}</ul>
}

function TrendRow({ t }: { t: OverviewTrend }) {
  const points = t.points.map((p) => ({ at: new Date(p.effectiveAt), value: Number(p.value) })).filter((p) => Number.isFinite(p.value))
  return (
    <div className="flex min-h-[36px] items-center gap-[10px] border-t border-sh-line py-[4px] first:border-t-0">
      <span className="w-[96px] shrink-0 text-sh-text-2">{t.display}</span>
      <span className={worsening(t) ? 'flex-1 font-medium text-sh-warn-fg' : 'flex-1'}>
        {latest(t)}
        {worsening(t) && <span className="sr-only"> (worsening)</span>}
      </span>
      <span title={trendTitle(t)}>
        <Sparkline bare label={t.display} unit={unitText(t.unit ?? '')} points={points} />
      </span>
    </div>
  )
}

function Overview({ patientId, openEncounterId }: { patientId: string; openEncounterId?: string }) {
  const r = readOverview(patientId)
  if (r.denied) return <EmptyState icon={Lock} why="You do not have access to this patient's overview." />
  const o = r.overview
  // The visit on screen is not a past one (visual audit, item 12).
  const lines = overviewLines({ ...o, visits: o.visits?.filter((v) => v.id !== openEncounterId) })
  const past = o.medications?.past ?? []
  const trendsHidden = o.unavailable.includes('trends-vitals') && o.unavailable.includes('trends-labs')
  return (
    <>
      <OverviewCard icon={HeartPulse} title="Vitals and key labs" defaultOpen line={trendsHidden ? 'Not available for your role' : o.trends.map((t) => `${t.display} ${latest(t)}`).slice(0, 2).join(' · ')}>
        {trendsHidden ? <p className="text-sh-text-2">Not available for your role.</p> : o.trends.length === 0 ? <p className="text-sh-text-2">No vitals or key labs on file yet.</p> : o.trends.map((t) => <TrendRow key={t.code} t={t} />)}
      </OverviewCard>
      <OverviewCard icon={ClipboardList} title="Problems" line={summary(lines.problems, 'None recorded')}>
        <List items={lines.problems} empty="No problems recorded." />
      </OverviewCard>
      <OverviewCard icon={TriangleAlert} title="Allergies" line={summary(lines.allergies, 'Allergies not recorded')}>
        <List items={lines.allergies} empty="No allergies recorded." />
      </OverviewCard>
      <OverviewCard icon={PillIcon} title="Medications" line={summary(lines.medications, 'No active medications')}>
        <List items={lines.medications} empty="No active medications." />
        {past.length > 0 && (
          <>
            <p className="mt-[8px] text-[12px] font-semibold uppercase tracking-wide text-sh-text-2">Past</p>
            <List items={past.map((m) => `${conceptText(m.medication)} · ${formatDate(m.recordedAt)}`)} empty="" />
          </>
        )}
      </OverviewCard>
      <OverviewCard icon={History} title="Past visits" line={summary(lines.visits, 'No past visits')}>
        <List items={lines.visits} empty="No past visits." />
      </OverviewCard>
      <OverviewCard icon={ImageIcon} title="Results and imaging" line={summary(lines.results, 'No results yet')}
        right={(o.results ?? []).some((x) => x.critical && !x.acknowledged) ? <Chip tone="crit" word="Critical" /> : undefined}>
        <List items={lines.results} empty="No results yet." />
      </OverviewCard>
      <OverviewCard icon={Target} title="Care gaps" line={summary(lines.careGaps, 'No open care gaps')}
        right={(o.careGaps ?? []).some((g) => g.status === 'overdue') ? <Chip tone="warn" word="Overdue" /> : undefined}>
        <List items={lines.careGaps} empty="No open care gaps." />
        {o.careGapsPartial && <p className="mt-[6px] text-[12px] text-sh-text-2">Some checks were not run because your role can’t read what they need.</p>}
      </OverviewCard>
      {o.strokeFlowsheet?.relevant && (
        <OverviewCard icon={Brain} title="Stroke flowsheet" line={o.strokeFlowsheet.lastEntryAt ? `Last entry ${formatDate(o.strokeFlowsheet.lastEntryAt)}` : 'No entries yet'} />
      )}
    </>
  )
}

class OverviewBoundary extends Component<{ patientId: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <EmptyState icon={TriangleAlert} why="The patient overview could not be loaded."
        action={
          <button type="button" className="inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[12px] text-[13px] font-medium hover:bg-sh-hover"
            onClick={() => { forget(`overview:${this.props.patientId}`); this.setState({ failed: false }) }}>
            <Icon icon={RotateCcw} size={13} /> Try again
          </button>
        } />
    )
  }
}

function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading the patient overview" className="flex flex-col gap-[8px]">
      {['h-[120px]', 'h-[44px]', 'h-[44px]', 'h-[44px]'].map((h, i) => <Skeleton key={i} className={`w-full rounded-[20px] ${h}`} />)}
    </div>
  )
}

export function OverviewColumn({ patientId, openEncounterId }: { patientId: string; openEncounterId?: string }) {
  return (
    <div className="flex min-h-0 flex-col gap-[8px] overflow-y-auto" aria-label="Patient overview">
      <OverviewBoundary patientId={patientId}>
        <Suspense fallback={<Loading />}>
          <Overview patientId={patientId} openEncounterId={openEncounterId} />
        </Suspense>
      </OverviewBoundary>
    </div>
  )
}
