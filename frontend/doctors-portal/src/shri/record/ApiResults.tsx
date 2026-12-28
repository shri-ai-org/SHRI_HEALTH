/**
 * SHRI_HEALTH: the record's Test results (S-06-13) and Imaging reports (S-06-12) with the API, and
 * the Overview's two cards that show them (D115: adapted from ResultsPartPage, ReportsPage,
 * ResultsCard and ReportCard in this folder, which keep the mock-up's sample screens). Read only,
 * from shri-health/results.ts; every time is the clinic's (D40).
 *   Test results    — each test with two or more numeric values as a graph over time
 *                     (LabTrendCard), then each lab report, newest first: its name, when
 *                     collected, the lab, and its analytes in a table (value with unit or the
 *                     lab's text, reference range, the flag in a word), then the lab's conclusion.
 *   Imaging reports — each report, newest first: the study, when it was done, the radiology group,
 *                     the impression, and the full report; a report with illustrative images
 *                     (#386) has "View image", which opens them in the study viewer (S-15-04).
 */

import { FlaskConical, Image as ImageIcon, ScanLine, ScrollText } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import type { Patient } from '@/data/kit'

import type { ImagingStudySummary } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import { studyPagePath, usePatientImagingStudies } from '../../../shri-health/imagingStudies'
import { usePatientImagingReports, usePatientLabResults, type ImagingReportRow, type LabAnalyte, type LabReport } from '../../../shri-health/results'
import { cn } from '../lib/cn'
import { canView, viewerPath } from '../logic/imagingImages'
import { recordPath } from '../logic/record'
import { Pill } from '../ui/primitives'
import { RangeBar } from '../ui/RangeBar'
import { StatTile } from '../ui/StatTile'

import { TextLink } from './bits'
import { LabTrendCard } from './LabTrendCard'
import { FlagChip, RECORD_TABLE, RecordEmpty, SectionCard, StatusChip } from './recordUi'

const when = (at?: string) => (at ? formatClinicDateTime(at) : 'date not recorded')
const statusChip = (status: string) => (status === 'final' ? null : <StatusChip word={status} tone={status === 'amended' || status === 'corrected' ? 'warn' : 'neu'} />)

// ---- Test results (S-06-13) ----

export function ApiResults({ patient: p }: { patient: Patient }) {
  const labs = usePatientLabResults(p.id)
  const reports = labs.items
  const outside = reports.flatMap((r) => r.analytes).filter((a) => a.outside)
  const critical = outside.filter((a) => a.flag?.includes('Critical'))

  if (labs.denied) {
    return (
      <SectionCard title="Test results" icon={FlaskConical} tone="warn">
        <RecordEmpty>Your role can't read test results.</RecordEmpty>
      </SectionCard>
    )
  }

  return (
    <>
      <div className="grid grid-cols-1 gap-[16px] sm:grid-cols-3">
        <StatTile label="Reports on file" value={reports.length} sub={reports[0] ? `latest ${when(reports[0].collectedAt ?? reports[0].issuedAt)}` : 'none yet'} />
        <StatTile
          label="Outside range"
          value={outside.length}
          tone={critical.length > 0 ? 'crit' : outside.length > 0 ? 'warn' : 'norm'}
          sub={critical.length > 0 ? `${critical.length} critical` : outside.length > 0 ? 'high, low or abnormal' : 'all within range'}
        />
        <StatTile label="Analytes" value={reports.reduce((n, r) => n + r.analytes.length, 0)} sub="across every report" />
      </div>

      <LabTrendCard reports={reports} />

      {reports.length === 0 ? (
        <SectionCard title="Test results" icon={FlaskConical} tone="warn">
          <RecordEmpty>{`No test results are on ${p.name}’s record yet.`}</RecordEmpty>
        </SectionCard>
      ) : (
        reports.map((r) => <LabReportCard key={r.id} report={r} />)
      )}
    </>
  )
}

export function LabReportCard({ report: r }: { report: LabReport }) {
  // A one-test report whose test has the report's name: the title says it, so the row doesn't repeat it.
  const single = r.analytes.length === 1 && r.analytes[0]!.name.trim().toLowerCase() === r.name.trim().toLowerCase()
  return (
    <SectionCard aria-label={r.name} title={r.name} icon={FlaskConical} tone="warn" right={statusChip(r.status)}>
      <p className="-mt-[4px] mb-[12px] text-[13px] tabular-nums text-sh-text-2">
        Collected {when(r.collectedAt)}
        {r.performer && ` · ${r.performer}`}
        {r.issuedAt && ` · reported ${when(r.issuedAt)}`}
      </p>
      <div className="-mx-[4px] overflow-x-auto px-[4px]">
        <table className={cn(RECORD_TABLE.table, 'min-w-[560px] table-fixed text-left')}>
          {/* The same columns on every report, so the tables line up down the page. */}
          <colgroup>
            <col className={single ? 'w-0' : 'w-[44%]'} />
            <col className={single ? 'w-[30%]' : 'w-[18%]'} />
            <col className={single ? 'w-[48%]' : 'w-[26%]'} />
            <col className={single ? 'w-[22%]' : 'w-[12%]'} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className={single ? 'sr-only' : RECORD_TABLE.th}>Analyte</th>
              <th scope="col" className={RECORD_TABLE.th}>Result</th>
              <th scope="col" className={RECORD_TABLE.th}>Reference range</th>
              <th scope="col" className={RECORD_TABLE.th}>Flag</th>
            </tr>
          </thead>
          <tbody>
            {r.analytes.map((a) => (
              <AnalyteRow key={a.id} a={a} hideName={single} />
            ))}
          </tbody>
        </table>
      </div>
      {r.conclusion && <p className="mt-[12px] rounded-[14px] bg-sh-inner px-[14px] py-[10px] text-[13px]/[1.5] text-sh-text-2">{r.conclusion}</p>}
    </SectionCard>
  )
}

function AnalyteRow({ a, hideName }: { a: LabAnalyte; hideName?: boolean }) {
  const bounded = a.numeric !== undefined && a.low !== undefined && a.high !== undefined
  return (
    <tr className={RECORD_TABLE.row}>
      <th scope="row" className={hideName ? 'sr-only' : cn(RECORD_TABLE.td, 'font-semibold text-sh-text')}>{a.name}</th>
      <td className={RECORD_TABLE.td}>
        <span className={cn(RECORD_TABLE.value, 'text-[15px]')}>{a.value}</span>
        {a.unit && <span className={cn(RECORD_TABLE.unit, 'ml-[4px]')}>{a.unit}</span>}
      </td>
      <td className={cn(RECORD_TABLE.td, 'tabular-nums text-sh-text-2')}>
        <span className="flex items-center gap-[8px]">
          {bounded && <RangeBar value={a.numeric!} low={a.low!} high={a.high!} label={`${a.name} ${a.value} ${a.unit ?? ''}, reference ${a.range}`} />}
          {a.range || '—'}
        </span>
      </td>
      <td className={RECORD_TABLE.td}>{a.flag ? <FlagChip flag={a.flag} /> : <span className="text-sh-text-2">—</span>}</td>
    </tr>
  )
}

export function ApiResultsCard({ patient: p, className }: { patient: Patient; className?: string }) {
  const navigate = useNavigate()
  const labs = usePatientLabResults(p.id)
  const latest = labs.items.flatMap((r) => r.analytes.map((a) => ({ a, at: r.collectedAt ?? r.issuedAt }))).slice(0, 6)
  // The chip counts the rows the card shows, so it never says "3 outside range" above rows that are all
  // in range (older results are on See all; Vimal's audit, 8017699378).
  const outside = latest.filter(({ a }) => a.outside).length
  return (
    <SectionCard
      icon={FlaskConical}
      tone="warn"
      title={
        <span className="inline-flex items-center gap-[10px]">
          Test results
          {outside > 0 && <StatusChip word={`${outside} outside range`} tone="warn" />}
        </span>
      }
      right={labs.items.length > 0 ? <TextLink onClick={() => navigate(recordPath(p, 'results'))}>See all</TextLink> : undefined}
      className={className}
    >
      {labs.denied ? (
        <RecordEmpty>Your role can't read test results.</RecordEmpty>
      ) : latest.length === 0 ? (
        <RecordEmpty>No results yet.</RecordEmpty>
      ) : (
        <ul className="-mx-[4px] flex min-h-0 flex-1 flex-col gap-[6px] overflow-y-auto px-[4px] pb-[2px]" aria-label="Latest results">
          {latest.map(({ a, at }) => (
            <li key={a.id} className="grid min-h-[44px] grid-cols-[minmax(0,1fr)_auto] items-center gap-x-[10px] gap-y-[2px] rounded-[14px] bg-sh-inner px-[12px] py-[7px]">
              <span className="truncate text-[14px] font-semibold text-sh-text" title={a.name}>{a.name}</span>
              <span className="flex items-center justify-end gap-[6px]">
                <span className="text-[14px] font-semibold tabular-nums text-sh-text">
                  {a.value}
                  {a.unit && <span className="text-[13px] font-normal text-sh-text-2"> {a.unit}</span>}
                </span>
                {a.flag && a.flag !== 'Normal' && <FlagChip flag={a.flag} />}
              </span>
              <span className="col-span-2 truncate text-[13px] tabular-nums text-sh-text-2">
                {a.range ? `ref ${a.range} · ` : ''}
                {when(at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </SectionCard>
  )
}

// ---- Imaging reports (S-06-12) ----

export function ApiReports({ patient: p }: { patient: Patient }) {
  const imaging = usePatientImagingReports(p.id)
  // SHRI_HEALTH: the chart's DICOM studies (D132). A report's own study opens from its line; a study
  // with no report on this list is listed under it, so every scan on the chart can be opened.
  const studies = usePatientImagingStudies(p.id)
  const reportIds = new Set(imaging.items.map((r) => r.id))
  const unlinked = studies.items.filter((s) => !s.reportId || !reportIds.has(s.reportId))
  return (
    <SectionCard title="Imaging reports" icon={ScrollText} tone="accent" count={imaging.denied ? undefined : imaging.items.length}>
      {imaging.denied ? (
        <RecordEmpty>Your role can't read imaging reports.</RecordEmpty>
      ) : imaging.items.length === 0 ? (
        <RecordEmpty>{`No imaging reports are on ${p.name}’s record yet.`}</RecordEmpty>
      ) : (
        <ul className="flex flex-col" aria-label="Imaging reports">
          {imaging.items.map((r, i) => (
            <ImagingLine key={r.id} patient={p} report={r} first={i === 0} study={studies.items.find((s) => s.reportId === r.id)} />
          ))}
        </ul>
      )}
      {unlinked.length > 0 && <UnlinkedStudies patient={p} studies={unlinked} />}
    </SectionCard>
  )
}

function ImagingLine({ patient: p, report: r, first, study }: { patient: Patient; report: ImagingReportRow; first: boolean; study?: ImagingStudySummary }) {
  const navigate = useNavigate()
  return (
    <li className={first ? 'pb-[16px]' : 'border-t border-sh-line py-[16px]'} aria-label={r.name}>
      <div className="flex items-start gap-[12px]">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-x-[8px] gap-y-[4px]">
            <span className="text-[15px] font-semibold text-sh-text">{r.name}</span>
            {statusChip(r.status)}
          </p>
          <p className="mt-[4px] text-[13px] tabular-nums text-sh-text-2">
            Studied {when(r.studiedAt)}
            {r.performer && ` · ${r.performer}`}
            {r.issuedAt && ` · reported ${when(r.issuedAt)}`}
          </p>
          {r.impression && (
            <div className="mt-[10px] rounded-[14px] border-l-[3px] border-sh-primary bg-sh-inner px-[14px] py-[10px]">
              <p className="text-[13px] font-semibold text-sh-text-2">Impression</p>
              <p className="mt-[4px] text-[14px]/[1.5] font-medium text-sh-text">{r.impression}</p>
            </div>
          )}
          {r.text && (
            <div className="mt-[10px]">
              <p className="text-[13px] font-semibold text-sh-text-2">Full report</p>
              <p className="mt-[4px] whitespace-pre-line text-[13px]/[1.55] text-sh-text-2">{r.text}</p>
            </div>
          )}
          {/* SHRI_HEALTH: a report whose study is on the chart opens it in the image viewer (D132). */}
          {study && <OpenStudy patient={p} study={study} />}
          {/* SHRI_HEALTH: a report with illustrative images opens them in the study viewer (#386). */}
          {canView(r) && (
            <div className="mt-[12px] flex flex-wrap items-center gap-[10px]">
              <Pill variant="primary" size="md" icon={ImageIcon} onClick={() => navigate(viewerPath(p.id, r.id))}>
                View image
              </Pill>
              <span className="text-[13px] text-sh-text-2">
                {r.images.length === 1 ? 'Illustrative image' : `${r.images.length} illustrative images`}, not diagnostic
              </span>
            </div>
          )}
        </div>
      </div>
    </li>
  )
}

/** "Open in viewer" for one DICOM study on the chart (D132), with what it holds. */
function OpenStudy({ patient: p, study: s }: { patient: Patient; study: ImagingStudySummary }) {
  const navigate = useNavigate()
  return (
    <div className="mt-[12px] flex flex-wrap items-center gap-[10px]">
      <Pill variant="primary" size="md" icon={ScanLine} onClick={() => navigate(studyPagePath(p.id, s.id))}>
        Open in viewer
      </Pill>
      <span className="text-[13px] tabular-nums text-sh-text-2">
        {s.modalities.join(', ')} · {s.seriesCount} series, {s.instanceCount} {s.instanceCount === 1 ? 'image' : 'images'}
      </span>
    </div>
  )
}

/** Studies on the chart that no report on this list names (uploaded from another facility, for example). */
function UnlinkedStudies({ patient: p, studies }: { patient: Patient; studies: ImagingStudySummary[] }) {
  return (
    <div className="mt-[8px] border-t border-sh-line pt-[16px]">
      <p className="text-[13px] font-semibold text-sh-text-2">Scans without a report here</p>
      <ul className="mt-[4px] flex flex-col" aria-label="Scans without a report here">
        {studies.map((s) => (
          <li key={s.id} className="py-[8px]" aria-label={s.description ?? 'Imaging study'}>
            <p className="text-[15px] font-semibold text-sh-text">{s.description ?? 'Imaging study'}</p>
            <p className="mt-[2px] text-[13px] tabular-nums text-sh-text-2">Performed {when(s.startedAt)}</p>
            <OpenStudy patient={p} study={s} />
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The Overview's imaging card: the latest report's impression, as text. */
export function ApiReportCard({ patient: p, className }: { patient: Patient; className?: string }) {
  const navigate = useNavigate()
  const imaging = usePatientImagingReports(p.id)
  const latest = imaging.items[0]
  return (
    <SectionCard
      title="Imaging reports"
      icon={ScrollText}
      tone="accent"
      right={latest ? <TextLink onClick={() => navigate(recordPath(p, 'reports'))}>See all</TextLink> : undefined}
      className={cn('min-w-0', className)}
    >
      {imaging.denied ? (
        <RecordEmpty>Your role can't read imaging reports.</RecordEmpty>
      ) : !latest ? (
        <RecordEmpty>No imaging reports yet.</RecordEmpty>
      ) : (
        <div>
          <p className="text-[15px]/[1.3] font-semibold text-sh-text">{latest.name}</p>
          <p className="mt-[2px] text-[13px] tabular-nums text-sh-text-2">
            {when(latest.studiedAt)}
            {latest.performer && ` · ${latest.performer}`}
          </p>
          {latest.impression && (
            <div className="mt-[10px] rounded-[14px] border-l-[3px] border-sh-primary bg-sh-inner px-[14px] py-[10px]">
              <p className="text-[13px] font-semibold text-sh-text-2">Impression</p>
              <p className="mt-[4px] text-[14px]/[1.5] text-sh-text">{latest.impression}</p>
            </div>
          )}
          {imaging.items.length > 1 && (
            <p className="mt-[10px] text-[13px] text-sh-text-2">
              {imaging.items.length - 1} earlier {imaging.items.length === 2 ? 'report' : 'reports'} on the Imaging reports tab
            </p>
          )}
        </div>
      )}
    </SectionCard>
  )
}
