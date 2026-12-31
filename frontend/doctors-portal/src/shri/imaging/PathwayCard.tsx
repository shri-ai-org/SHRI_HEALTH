/**
 * SHRI_HEALTH: the AI's scan result under the radiology report, on a solid card of its own colour so that
 * neither is taken for the other: the headline, a summary in fixed sentences from measured values, the
 * same values as tiles, then the report and the AI side by side by fixed rules (`shri-health/pathway.ts`,
 * never AI text). Research use only; hidden until a clinician acknowledges that (D133). Nothing is written
 * to the chart.
 */

import { ScanLine, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { hasPermission } from '../../../shri-health/opd'
import type { OutlineMeasures } from '../../../shri-health/outlineMeasures'
import { comparedLine, compareWithReport, tell } from '../../../shri-health/pathway'
import type { ImagingReportRow } from '../../../shri-health/results'
import { acknowledgeScanAnalysis, KIND_TITLE } from '../../../shri-health/scanAi'
import { cn } from '../lib/cn'
import { AI_NOTICE } from '../ui/AiNotice'
import { Icon } from '../ui/primitives'

/** The card's name for each kind of analysis; a new kind of scan gets its own line here. */
export const PATHWAY_TITLE: Record<ImagingAnalysis['kind'], string> = {
  bleed: 'Shri-AI Stroke Pathway',
  perfusion: 'Shri-AI Stroke Pathway',
  ischemic: 'Shri-AI Stroke Pathway',
  lung: 'Shri-AI Lung Pathway',
}

/** The outline as measured on this page: `reading` until it is, `failed` when it can't be. */
export type Measured = OutlineMeasures | 'reading' | 'failed'

export const CARD_BUTTON =
  'inline-flex min-h-[44px] w-fit items-center gap-[8px] rounded-full bg-sh-pathway-ink px-[18px] text-[14px] font-semibold text-sh-pathway outline-offset-2 hover:bg-sh-pathway-ink-2 focus-visible:outline-2 focus-visible:outline-sh-pathway-ink disabled:opacity-70'

export function PathwayFrame({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  const card = useRef<HTMLElement>(null)
  // On a phone the chat bubble steps aside while this card is under its place (AssistantBubble).
  useEffect(() => {
    const el = card.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    const seen = new IntersectionObserver(([e]) => el.toggleAttribute('data-under-bubble', e?.isIntersecting ?? false), { rootMargin: '-75% 0px 0px 0px' })
    seen.observe(el)
    return () => seen.disconnect()
  }, [])
  return (
    <section
      ref={card}
      aria-label={title}
      data-pathway-card=""
      className="@container min-w-0 rounded-[18px] bg-sh-pathway bg-linear-135 from-sh-pathway to-sh-pathway-2 px-[18px] py-[16px] text-sh-pathway-ink shadow-(--shadow-pop)"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-[12px] gap-y-[8px]">
        <h3 className="flex min-w-0 flex-wrap items-center gap-x-[8px] text-[15px] font-semibold">
          <Icon icon={ScanLine} size={16} />
          {title}
          {sub && <span className="text-[13px] font-normal text-sh-pathway-ink-2">{sub}</span>}
        </h3>
        <p className="inline-flex items-center gap-[6px] rounded-full bg-sh-pathway-chip px-[10px] py-[3px] text-[12px]/[1.4] font-semibold text-sh-pathway-chip-ink">
          <Icon icon={TriangleAlert} size={13} />
          {AI_NOTICE}
        </p>
      </div>
      <div className="mt-[12px]">{children}</div>
    </section>
  )
}

export function PathwayCard({
  a,
  report,
  measured,
  onSlice,
  onChanged,
}: {
  a: ImagingAnalysis
  report?: ImagingReportRow
  measured?: Measured
  /** Shows a slice of the scan (from 0) beside the card. */
  onSlice?: (slice: number) => void
  onChanged: (a: ImagingAnalysis) => void
}) {
  return (
    <PathwayFrame title={PATHWAY_TITLE[a.kind]} sub={KIND_TITLE[a.kind]}>
      {a.status === 'queued' || a.status === 'running' ? (
        <p className="text-[14px]">The analysis is still running. Result unavailable for now.</p>
      ) : a.status === 'failed' ? (
        <p className="text-[14px]">Result unavailable. {a.failureReason ?? "The analysis didn't finish."}</p>
      ) : !a.acknowledgedAt ? (
        <Acknowledge key={a.id} a={a} onChanged={onChanged} />
      ) : (
        <Result a={a} report={report} measured={measured} onSlice={onSlice} />
      )}
    </PathwayFrame>
  )
}

/** Before anyone acknowledged it: the notice only, and nothing of the result (D133 rule 1). */
function Acknowledge({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const acknowledge = async () => {
    setBusy(true)
    setFailed(false)
    try {
      onChanged(await acknowledgeScanAnalysis(a.id))
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div role="note" className="flex flex-col gap-[12px]">
      <p className="text-[22px]/[1.2] font-semibold">An AI result is ready</p>
      <p className="text-[14px]/[1.5]">The result and the outline stay hidden until a clinician acknowledges that it is for research use only. Nothing is written to the chart, a note or an order.</p>
      {hasPermission('imaging-analyses:create') ? (
        <button type="button" className={CARD_BUTTON} disabled={busy} onClick={() => void acknowledge()}>
          {busy ? 'Saving…' : 'I understand: show the result'}
        </button>
      ) : (
        <p className="text-[14px] text-sh-pathway-ink-2">A doctor acknowledges it first; then the result shows here.</p>
      )}
      {failed && (
        <p role="alert" className="text-[14px] font-semibold">
          The acknowledgement could not be saved. Try again.
        </p>
      )}
    </div>
  )
}

function Result({ a, report, measured, onSlice }: { a: ImagingAnalysis; report?: ImagingReportRow; measured?: Measured; onSlice?: (slice: number) => void }) {
  const m = typeof measured === 'object' ? measured : undefined
  const told = tell(a, m?.side, m)
  if (!told) return <p className="text-[14px]">Result unavailable: this analysis has no measurements.</p>
  return (
    <div className="flex flex-col gap-[14px]">
      <p className="flex flex-wrap gap-x-[10px] text-[26px]/[1.2] font-bold tabular-nums @max-[420px]:text-[22px]">
        {told.headline.map((part, i) => (
          <span key={part}>
            {part}
            {i < told.headline.length - 1 && <span className="ml-[10px] text-sh-pathway-ink-2">·</span>}
          </span>
        ))}
      </p>
      <section>
        <h4 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-sh-pathway-ink-2">AI summary</h4>
        <p className="mt-[4px] text-[15px]/[1.55] tabular-nums">{told.summary.join(' ')}</p>
        {told.outlined && measured === 'reading' && (
          <p role="status" className="mt-[4px] text-[13px] text-sh-pathway-ink-2">
            Measuring the outline…
          </p>
        )}
        {told.outlined && measured === 'failed' && <p className="mt-[4px] text-[13px] text-sh-pathway-ink-2">The outline could not be measured on this scan, so only the stored result is shown.</p>}
      </section>
      {told.tiles.length > 0 && (
        <ul className="grid grid-cols-4 gap-[8px] @max-[480px]:grid-cols-2">
          {told.tiles.map((t) => {
            const jump = t.key === 'slice' && m && onSlice ? () => onSlice(m.largestSlice) : undefined
            return (
              <li key={t.key} className={cn('min-w-0', t.key === 'size' && 'col-span-2')}>
                <Tile label={t.label} value={t.value} onClick={jump} />
              </li>
            )
          })}
        </ul>
      )}
      <SideBySide a={a} report={report} measured={measured} />
    </div>
  )
}

function Tile({ label, value, onClick }: { label: string; value: string; onClick?: () => void }) {
  const box = 'flex h-full min-h-[62px] w-full flex-col justify-center rounded-[12px] bg-sh-pathway-tile px-[12px] py-[8px] text-left'
  const inside = (
    <>
      <span className="text-[12px]/[1.3] text-sh-pathway-ink-2">{label}</span>
      <span className="text-[19px]/[1.25] font-bold tabular-nums">{value}</span>
    </>
  )
  if (!onClick) return <div className={box}>{inside}</div>
  return (
    <button type="button" onClick={onClick} className={cn(box, 'outline-offset-2 ring-1 ring-sh-pathway-line hover:bg-sh-pathway-line focus-visible:outline-2 focus-visible:outline-sh-pathway-ink')}>
      {inside}
      <span className="text-[12px]/[1.3] font-semibold underline underline-offset-2">Show it</span>
    </button>
  )
}

function SideBySide({ a, report, measured }: { a: ImagingAnalysis; report?: ImagingReportRow; measured?: Measured }) {
  if (!report?.text && !report?.impression) return <p className="border-t border-sh-pathway-line pt-[12px] text-[14px]">There is no radiology report to compare with.</p>
  const m = typeof measured === 'object' ? measured : undefined
  // Undefined while it is being measured; what can't be measured has no clear side.
  const c = compareWithReport(a, report, measured === 'reading' ? undefined : (m?.side ?? 'unclear'), m?.sizeCm)
  const cell = 'px-[10px] py-[7px] text-left align-top'
  return (
    <div>
      <table className="w-full border-separate border-spacing-0 text-[14px]/[1.4] tabular-nums">
        <thead className="text-[12px] text-sh-pathway-ink-2">
          <tr>
            <th scope="col" className={cn(cell, 'w-[24%] font-normal')}>
              <span className="sr-only">Compared</span>
            </th>
            <th scope="col" className={cn(cell, 'font-semibold')}>
              Radiology report
            </th>
            <th scope="col" className={cn(cell, 'font-semibold')}>
              Shri-AI
            </th>
          </tr>
        </thead>
        <tbody>
          {c.rows.map((r) => (
            <tr key={r.label} data-differs={r.differs || undefined} className={r.differs ? 'bg-sh-pathway-chip font-semibold text-sh-pathway-chip-ink' : undefined}>
              <th scope="row" className={cn(cell, 'border-t border-sh-pathway-line', r.differs ? 'font-semibold' : 'font-normal text-sh-pathway-ink-2')}>
                {r.label}
                {r.differs && <span className="block text-[12px]">Differs</span>}
              </th>
              <td className={cn(cell, 'border-t border-sh-pathway-line')}>{r.report}</td>
              <td className={cn(cell, 'border-t border-sh-pathway-line')}>{r.ai === 'Not measured' && measured === 'reading' ? 'Measuring…' : r.ai}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-[8px] text-[12px]/[1.5] text-sh-pathway-ink-2">{comparedLine(c)}</p>
    </div>
  )
}
