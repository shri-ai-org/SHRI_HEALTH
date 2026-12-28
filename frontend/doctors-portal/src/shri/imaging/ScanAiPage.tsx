/**
 * SHRI_HEALTH: the AI analysis of one scan (D133, D137), opened from the Overview's Report viewer at
 * /radiology/study/<imaging study>/view?patient=<patient>&ai=1, all opaque IDs (D13). The scan and the
 * AI's outline slice by slice, the findings card exactly as the API sends it, the radiology report
 * beside it, the model and its version, the scan's credit and a one-page print.
 *
 * Research use only, not for diagnosis: the findings and the outline stay hidden until a clinician
 * acknowledges that. A result that failed or is missing says "Result unavailable", never that there
 * is no finding. Which kind of analysis it is comes from the stored record, never from the picture.
 */

import { Printer, ScanLine, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import { patient } from '../../../shri-health/kit'
import { hasPermission } from '../../../shri-health/opd'
import { usePatientImagingReports } from '../../../shri-health/results'
import {
  KIND_TITLE,
  acknowledgeScanAnalysis,
  modalityName,
  shownAnalysis,
  useAnalysedScans,
  type ScanStudy,
} from '../../../shri-health/scanAi'
import { ScreenFrame } from '../app/ScreenFrame'
import { recordPath } from '../logic/record'
import { EmptyState } from '../ui/EmptyState'
import { Card, Pill, PillTag, Skeleton } from '../ui/primitives'
import { outlineCaution, ScanSlices } from './ScanSlices'

const NOTICE = 'Research use only, not for diagnosis.'
const APART = "The title comes from the analysis stored for this scan: each model only looks for what it was trained on, and doesn't decide between stroke and tumor."

export function ScanAiPage({ patientId, imagingStudyId }: { patientId: string; imagingStudyId: string }) {
  const p = patient(patientId)
  const navigate = useNavigate()
  const [read, replace] = useAnalysedScans(patientId)
  const scan = read.state === 'ready' ? read.scans.find((s) => s.study.id === imagingStudyId) : undefined
  const analysis = scan && shownAnalysis(scan.analyses)
  if (!scan || !analysis) {
    return (
      <ScreenFrame screenId="S-15-04" patient={p} sub="AI analysis">
        {read.state === 'loading' ? (
          <Skeleton className="h-[300px] w-full rounded-[16px]" />
        ) : (
          <Card className="max-w-[640px]">
            <EmptyState icon={ScanLine} why="Result unavailable. There is no AI analysis you can open for this scan." />
          </Card>
        )}
      </ScreenFrame>
    )
  }
  return (
    <Analysis
      patientName={p.name}
      study={scan.study}
      analysis={analysis}
      onChanged={replace}
      onViewer={scan.study.reportId ? () => navigate(`/radiology/study/${scan.study.reportId}/view?patient=${patientId}`) : undefined}
      onRecord={() => navigate(recordPath(p, 'reports'))}
      patientId={patientId}
    />
  )
}

function Analysis({
  patientId,
  patientName,
  study,
  analysis: a,
  onChanged,
  onViewer,
  onRecord,
}: {
  patientId: string
  patientName: string
  study: ScanStudy
  analysis: ImagingAnalysis
  onChanged: (a: ImagingAnalysis) => void
  onViewer?: () => void
  onRecord: () => void
}) {
  const p = patient(patientId)
  const reports = usePatientImagingReports(patientId)
  const report = reports.items.find((r) => r.id === study.reportId)
  const [slice, setSlice] = useState<{ url: string; number: number; of: number; axial: boolean }>()
  const seen = a.status === 'succeeded' && !!a.acknowledgedAt
  const title = KIND_TITLE[a.kind]
  const scanDate = study.startedAt ? formatClinicDateTime(study.startedAt) : 'date not recorded'

  return (
    <ScreenFrame
      screenId="S-15-04"
      patient={p}
      heading={title}
      sub={`${modalityName(study.modalities)} of ${scanDate}`}
      chips={
        <>
          <PillTag tone="pend" size="sm" icon={ScanLine}>
            {title}
          </PillTag>
          <PillTag tone="warn" size="sm" icon={TriangleAlert}>
            Research use only
          </PillTag>
          {a.precomputed && (
            <PillTag tone="neu" size="sm">
              Precomputed
            </PillTag>
          )}
        </>
      }
      actions={
        <div className="flex flex-wrap gap-[8px]">
          {onViewer && report && report.images.length > 0 ? (
            <Pill variant="control" size="md" icon={ScanLine} onClick={onViewer}>
              Report images
            </Pill>
          ) : null}
          <Pill variant="control" size="md" onClick={onRecord}>
            All imaging reports
          </Pill>
          <Pill variant="primary" size="md" icon={Printer} onClick={() => window.print()}>
            Print
          </Pill>
        </div>
      }
    >
      <style>{`@media print { body { background: white !important } body > *:not(.scan-print) { display: none !important } .scan-print { display: block !important; color: black } @page { margin: 12mm } }`}</style>
      <p className="mb-[12px] text-[13px] text-sh-text-2">{APART}</p>
      <div className="grid grid-cols-1 gap-[16px] xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0">
          <ScanSlices
            study={study}
            overlaySeriesUid={seen ? a.overlaySeriesUid : undefined}
            caution={outlineCaution(study.studyInstanceUid, a)}
            onSlice={(url, number, of, axial) => setSlice({ url, number, of, axial })}
          />
          {study.attribution && (
            <p className="mt-[10px] text-[12px]/[1.5] text-sh-text-2">
              <span className="font-semibold text-sh-text">Images:</span> {study.attribution.text} ({study.attribution.license})
              {study.attribution.changes && ` · ${study.attribution.changes}`}
            </p>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-[16px]">
          <Card title="AI findings" titleSize="sm">
            <Findings a={a} onChanged={onChanged} />
          </Card>
          <Card title="Radiology report" titleSize="sm">
            {report ? (
              <>
                <p className="text-[13px] tabular-nums text-sh-text-2">
                  {report.name} · {report.studiedAt ? formatClinicDateTime(report.studiedAt) : 'date not recorded'}
                  {report.performer && ` · ${report.performer}`}
                </p>
                {report.impression && <p className="mt-[8px] text-[14px]/[1.5] font-semibold text-sh-text">{report.impression}</p>}
                <p className="mt-[8px] whitespace-pre-line text-[14px]/[1.55] text-sh-text">{report.text || 'No report text yet.'}</p>
              </>
            ) : (
              <p className="text-[13px] text-sh-text-2">No report is linked to this scan.</p>
            )}
          </Card>
        </div>
      </div>
      <Printed
        patientName={patientName}
        patientDetail={[p.uhid && `MRN ${p.uhid}`, p.age ? `${p.age} ${p.sex}` : p.sex].filter(Boolean).join(' · ')}
        title={title}
        scanDate={scanDate}
        a={a}
        slice={slice}
        report={report ? [report.impression, report.text].filter(Boolean).join('\n\n') || undefined : undefined}
        credit={study.attribution ? `${study.attribution.text} (${study.attribution.license})` : undefined}
        caution={outlineCaution(study.studyInstanceUid, a)}
      />
    </ScreenFrame>
  )
}

function Findings({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  if (a.status === 'queued' || a.status === 'running') return <p className="text-[14px] text-sh-text">The analysis is still running. Result unavailable for now.</p>
  if (a.status === 'failed') return <p className="text-[14px] text-sh-text">Result unavailable. {a.failureReason ?? "The analysis didn't finish."}</p>

  const notice = a.researchUseNotice ?? NOTICE
  if (!a.acknowledgedAt) {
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
      <div role="note" className="flex flex-col gap-[8px] rounded-[12px] border border-sh-warn bg-sh-warn-bg px-[12px] py-[10px] text-[13px]/[1.5] text-sh-text">
        <p>
          <span className="font-semibold">{notice}</span> The result and the outline stay hidden until a clinician acknowledges this. Nothing is written to the chart, a note or an order.
        </p>
        {hasPermission('imaging-analyses:create') ? (
          <Pill size="sm" variant="primary" className="self-start" disabled={busy} onClick={() => void acknowledge()}>
            {busy ? 'Saving…' : 'I understand: show the result'}
          </Pill>
        ) : (
          <p className="text-sh-text-2">A doctor acknowledges it first; then the result shows here.</p>
        )}
        {failed && <p role="alert">The acknowledgement could not be saved. Try again.</p>}
      </div>
    )
  }
  const card = a.findingsCard
  return (
    <div className="flex flex-col gap-[8px] text-[13px]/[1.5] text-sh-text">
      <p className="font-semibold text-sh-warn-fg">{notice}</p>
      {card ? (
        <>
          <p className="text-[16px] font-semibold">{card.title}</p>
          <ul className="flex flex-col gap-[2px] text-[15px] tabular-nums">
            {card.lines.map((l) => (
              <li key={l.measure}>{l.text}</li>
            ))}
            {card.largeVesselOcclusion === 'not-assessed' && <li>Large vessel occlusion: not assessed</li>}
          </ul>
          {card.limits.length > 0 && (
            <div>
              <p className="font-semibold text-sh-text-2">What it may miss</p>
              <ul className="list-disc pl-[18px] text-sh-text-2">
                {card.limits.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
          {card.credits.map((t) => (
            <p key={t} className="text-[12px] text-sh-text-2">
              {t}
            </p>
          ))}
        </>
      ) : (
        <p>Result unavailable: this analysis has no findings card.</p>
      )}
      <p className="text-[12px] tabular-nums text-sh-text-2">
        {a.model ? `${a.model.name} ${a.model.version} (${a.model.license})` : 'Model not recorded'}
        {a.precomputed && ' · Precomputed'}
        {` · acknowledged ${formatClinicDateTime(a.acknowledgedAt)}${a.acknowledgedBy ? ` by ${a.acknowledgedBy.displayName}` : ''}`}
      </p>
    </div>
  )
}

/** The one page that prints: the slice on screen, the findings as the API gives them, the report. */
function Printed({
  patientName,
  patientDetail,
  title,
  scanDate,
  a,
  slice,
  report,
  credit,
  caution,
}: {
  patientName: string
  patientDetail: string
  title: string
  scanDate: string
  a: ImagingAnalysis
  slice?: { url: string; number: number; of: number; axial: boolean }
  report?: string
  credit?: string
  caution: string
}) {
  const card = a.status === 'succeeded' && a.acknowledgedAt ? a.findingsCard : undefined
  // Outside the app's own tree, so that nothing else is on the printed page.
  return createPortal(
    <div className="scan-print hidden text-[11px]/[1.45]">
      <h1 className="text-[18px] font-semibold">{title}</h1>
      <p>
        {patientName} · {patientDetail} · scan of {scanDate}
      </p>
      <p className="font-semibold">{a.researchUseNotice ?? NOTICE}</p>
      {slice && (
        <figure className="my-[8px]">
          <img src={slice.url} alt="" className="max-h-[90mm] bg-black" />
          <figcaption>
            Slice {slice.number} of {slice.of}
            {slice.axial && " · the patient's right is on the left of the image"}
          </figcaption>
        </figure>
      )}
      {card ? (
        <>
          <p className="font-semibold">{card.title}</p>
          {card.lines.map((l) => (
            <p key={l.measure}>{l.text}</p>
          ))}
          {card.largeVesselOcclusion === 'not-assessed' && <p>Large vessel occlusion: not assessed</p>}
          {card.limits.map((t) => (
            <p key={t}>May miss: {t}</p>
          ))}
          {a.overlaySeriesUid && <p>{caution}</p>}
          <p>
            {a.model ? `${a.model.name} ${a.model.version}` : 'Model not recorded'}
            {a.precomputed && ' · Precomputed'}
          </p>
        </>
      ) : (
        <p>Result unavailable.</p>
      )}
      {report && (
        <>
          <p className="mt-[8px] font-semibold">Radiology report</p>
          <p className="whitespace-pre-line">{report}</p>
        </>
      )}
      {credit && <p className="mt-[8px]">Images: {credit}</p>}
    </div>,
    document.body,
  )
}
