/**
 * SHRI_HEALTH: a radiology report laid out as a U.S. hospital prints it: the facility's letterhead, the
 * patient, the exam, then indication, technique, comparison, findings, any critical result call and a
 * numbered impression, and who signed. Only what the report holds is shown; nothing is filled in.
 */

import type { ReactNode } from 'react'

import { formatClinicDateTime, formatDate } from '../../../shri-health/format'
import { patient } from '../../../shri-health/kit'
import { impressionPoints, reportParts } from '../../../shri-health/reportText'
import type { ImagingReportRow } from '../../../shri-health/results'
import { StatusChip } from '../record/recordUi'

const SEX = { M: 'Male', F: 'Female', O: 'Other' }

/** `+14085550142` as people write it: (408) 555-0142. */
export const phoneText = (phone: string) => phone.replace(/^\+1(\d{3})(\d{3})(\d{4})$/, '($1) $2-$3')

export function RadiologyReport({ patientId, report: r }: { patientId: string; report: ImagingReportRow }) {
  const p = patient(patientId)
  const parts = reportParts(r.text)
  const impression = impressionPoints(r.impression ?? parts.Impression)
  const f = r.facility
  const name = f?.name ?? r.performer
  const exam: [string, string | undefined][] = [
    ['Patient', p.name],
    ['MRN', p.uhid],
    ['Date of birth', p.birthDate && formatDate(p.birthDate)],
    ['Sex', SEX[p.sex]],
    ['Accession number', r.accessionNumber],
    ['Ordered by', r.orderingProvider],
    ['Exam', r.name],
    ['Exam date', r.studiedAt && formatClinicDateTime(r.studiedAt)],
  ]
  return (
    <article aria-label="Radiology report" className="min-w-0 rounded-[16px] border border-sh-line bg-sh-card px-[18px] py-[16px] text-[14px]/[1.55] text-sh-text">
      <header className="border-b-2 border-sh-line-strong pb-[10px] text-center">
        {name && <p className="text-[16px]/[1.3] font-semibold">{name}</p>}
        {f?.address && (
          <p className="text-[12px] text-sh-text-2">
            {f.address.lines.join(', ')}, {f.address.city}, {f.address.state} {f.address.postalCode}
          </p>
        )}
        {f?.phone && <p className="text-[12px] tabular-nums text-sh-text-2">{phoneText(f.phone)}</p>}
        <h3 className="mt-[8px] flex flex-wrap items-center justify-center gap-[8px] text-[14px] font-semibold">
          Radiology report
          {r.status !== 'final' && <StatusChip word={r.status} tone={r.status === 'amended' || r.status === 'corrected' ? 'warn' : 'neu'} />}
        </h3>
      </header>
      <dl className="@container grid grid-cols-2 gap-x-[16px] gap-y-[8px] border-b border-sh-line py-[12px]">
        {exam.map(([k, v]) =>
          v ? (
            <div key={k} className="min-w-0">
              <dt className="text-[12px]/[1.3] text-sh-text-2">{k}</dt>
              <dd className="font-medium [overflow-wrap:anywhere]">{v}</dd>
            </div>
          ) : null,
        )}
      </dl>
      <div className="flex flex-col gap-[12px] pt-[12px]">
        {(['Indication', 'Technique', 'Comparison', 'Findings'] as const).map((k) => parts[k] && <Part key={k} title={k}>{parts[k]}</Part>)}
        {parts['Critical result'] && (
          <div className="rounded-[12px] border border-sh-crit bg-sh-crit-bg px-[12px] py-[8px]">
            <Part title="Critical result">{parts['Critical result']}</Part>
          </div>
        )}
        <section>
          <h4 className="text-[12px] font-semibold uppercase tracking-[0.04em] text-sh-text-2">Impression</h4>
          {impression.length > 0 ? (
            <ol className="mt-[2px] list-decimal pl-[20px] font-medium">
              {impression.map((line, i) => (
                <li key={i}>{line}</li>
              ))}
            </ol>
          ) : (
            <p className="mt-[2px] text-sh-text-2">No impression has been written yet.</p>
          )}
        </section>
        {(r.signedBy || r.issuedAt) && (
          <p className="border-t border-sh-line pt-[10px] text-[13px] text-sh-text-2">
            {r.signedBy ? `Electronically signed by ${r.signedBy}` : 'Reported'}
            {r.issuedAt && `${r.signedBy ? ', ' : ' '}${formatClinicDateTime(r.issuedAt)}`}
          </p>
        )}
      </div>
    </article>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h4 className="text-[12px] font-semibold uppercase tracking-[0.04em] text-sh-text-2">{title}</h4>
      <p className="mt-[2px] whitespace-pre-line">{children}</p>
    </section>
  )
}
