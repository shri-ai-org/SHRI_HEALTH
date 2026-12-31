/**
 * SHRI_HEALTH: the AI's scan result under the radiology report, in its own colour so that neither is
 * taken for the other: what the AI measured, then how it compares with the report by fixed rules
 * (`shri-health/pathway.ts`, never AI text) and what was compared. Research use only; hidden until a
 * clinician acknowledges that (D133). Nothing is written to the chart.
 */

import { ScanLine } from 'lucide-react'
import type { ReactNode } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { comparedLine, compareWithReport, type OutlineSide } from '../../../shri-health/pathway'
import type { ImagingReportRow } from '../../../shri-health/results'
import { KIND_TITLE } from '../../../shri-health/scanAi'
import { Icon } from '../ui/primitives'
import { AiFindings } from './AiFindings'

/** The card's name for each kind of analysis; a new kind of scan gets its own line here. */
export const PATHWAY_TITLE: Record<ImagingAnalysis['kind'], string> = {
  bleed: 'Shri-AI Stroke Pathway',
  perfusion: 'Shri-AI Stroke Pathway',
  ischemic: 'Shri-AI Stroke Pathway',
  lung: 'Shri-AI Lung Pathway',
}

export function PathwayFrame({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0 rounded-[16px] border-2 border-sh-pend bg-sh-pend-bg px-[16px] py-[14px] text-sh-text">
      <h3 className="flex flex-wrap items-center gap-x-[8px] text-[15px] font-semibold">
        <Icon icon={ScanLine} size={16} />
        {title}
        {sub && <span className="text-[13px] font-normal text-sh-text-2">{sub}</span>}
      </h3>
      <div className="mt-[8px]">{children}</div>
    </section>
  )
}

export function PathwayCard({ a, report, side, onChanged }: { a: ImagingAnalysis; report?: ImagingReportRow; side?: OutlineSide; onChanged: (a: ImagingAnalysis) => void }) {
  return (
    <PathwayFrame title={PATHWAY_TITLE[a.kind]} sub={KIND_TITLE[a.kind]}>
      <AiFindings key={a.id} a={a} onChanged={onChanged} />
      {a.status === 'succeeded' && a.acknowledgedAt && a.findings && <Compared a={a} report={report} side={side} />}
    </PathwayFrame>
  )
}

function Compared({ a, report, side }: { a: ImagingAnalysis; report?: ImagingReportRow; side?: OutlineSide }) {
  const box = 'mt-[12px] border-t border-sh-pend pt-[10px] text-[14px]/[1.5]'
  if (!report?.text && !report?.impression) return <p className={box}>There is no radiology report to compare with.</p>
  // The side comes with the outline: said so, never "no differences" before it is read.
  if (side === undefined) return <p className={box} role="status">Comparing with the radiology report…</p>
  const c = compareWithReport(a, report, side)
  return (
    <div className={box}>
      {c.differences.length > 0 ? (
        <>
          <p className="font-semibold">Differences from the radiology report</p>
          <ul className="list-disc pl-[18px]">
            {c.differences.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </>
      ) : (
        c.compared.length > 0 && <p className="font-semibold">No high-confidence differences from the radiology report.</p>
      )}
      <p className="mt-[4px] text-[13px] text-sh-text-2">{comparedLine(c)}</p>
    </div>
  )
}
