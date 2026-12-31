/**
 * SHRI_HEALTH: a radiology report laid out as a U.S. hospital prints it: the facility's letterhead, the
 * patient, the exam, then indication, technique, comparison, findings, any critical result call and a
 * numbered impression, and who signed. Only what the report holds is shown; nothing is filled in.
 */

import type { ReactNode } from 'react'

import { formatClinicDateTime } from '../../../shri-health/format'
import { impressionPoints, reportParts } from '../../../shri-health/reportText'
import type { ImagingReportRow } from '../../../shri-health/results'
import { StatusChip } from '../record/recordUi'
import { Letterhead, ReportFacts } from '../record/ReportHeading'

export function RadiologyReport({ patientId, report: r }: { patientId: string; report: ImagingReportRow }) {
  const parts = reportParts(r.text)
  const impression = impressionPoints(r.impression ?? parts.Impression)
  return (
    <article aria-label="Radiology report" className="@container min-w-0 rounded-[16px] border border-sh-line bg-sh-card px-[16px] py-[12px] text-[14px]/[1.45] text-sh-text">
      <Letterhead compact facility={r.facility} performer={r.performer}>
        <h3 className="flex flex-wrap items-center gap-[8px] text-[14px] font-semibold">
          Radiology report
          {r.status !== 'final' && <StatusChip word={r.status} tone={r.status === 'amended' || r.status === 'corrected' ? 'warn' : 'neu'} />}
        </h3>
      </Letterhead>
      <ReportFacts
        patientId={patientId}
        className="grid-cols-2 gap-y-[5px] py-[8px] text-[13px]/[1.35] @min-[480px]:grid-cols-4 @min-[480px]:[&>[data-fact=Exam]]:col-span-2"
        rows={[
          ['Accession number', r.accessionNumber],
          ['Ordered by', r.orderingProvider],
          ['Exam', r.name],
          ['Exam date', r.studiedAt && formatClinicDateTime(r.studiedAt)],
        ]}
      />
      <div className="flex flex-col gap-[6px] pt-[8px]">
        {(['Indication', 'Technique', 'Comparison', 'Findings'] as const).map((k) => parts[k] && <Part key={k} title={k}>{parts[k]}</Part>)}
        {parts['Critical result'] && (
          <div className="rounded-[12px] border border-sh-crit bg-sh-crit-bg px-[10px] py-[5px]">
            <Part title="Critical result">{parts['Critical result']}</Part>
          </div>
        )}
        <section className={PART}>
          <h4 className={PART_NAME}>Impression</h4>
          {impression.length > 0 ? (
            <ol className="list-decimal pl-[18px] font-medium">
              {impression.map((line, i) => (
                <li key={i}>{line}</li>
              ))}
            </ol>
          ) : (
            <p className="text-sh-text-2">No impression has been written yet.</p>
          )}
        </section>
        {(r.signedBy || r.issuedAt) && (
          <p className="border-t border-sh-line pt-[6px] text-[13px] text-sh-text-2">
            {r.signedBy ? `Electronically signed by ${r.signedBy}` : 'Reported'}
            {r.issuedAt && `${r.signedBy ? ', ' : ' '}${formatClinicDateTime(r.issuedAt)}`}
          </p>
        )}
      </div>
    </article>
  )
}

/** The part's name beside its words where there is room, over them on a narrow screen. */
const PART = 'grid gap-x-[12px] @min-[480px]:grid-cols-[104px_minmax(0,1fr)]'
const PART_NAME = 'text-[12px]/[20px] font-semibold uppercase tracking-[0.04em] text-sh-text-2'

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={PART}>
      <h4 className={PART_NAME}>{title}</h4>
      <p className="whitespace-pre-line">{children}</p>
    </section>
  )
}
