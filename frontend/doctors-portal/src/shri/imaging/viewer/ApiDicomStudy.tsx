/**
 * SHRI_HEALTH: S-15-04 with the API for a DICOM study on the chart (D132): the image viewer (OHIF,
 * built into the web image under /clinician/viewer/) in the doctors' portal's frame, with the
 * study's details, its image credit (D131) and, when an AI outline exists, its research-use label
 * (D133). Opened from the record's Imaging reports tab and the visit's side panel at
 * /radiology/study/<imaging study>/view?patient=<patient>&dicom=1, all opaque IDs (D13).
 *
 * The viewer reads the images only through the API's DICOMweb proxy for this one study, with the
 * portal's own session; the API applies the chart check (facility, restricted charts) and audits
 * the study opened (D132). An unknown study, or one the user may not open, shows "not found" here
 * and in the viewer alike: never another study. Every time is the clinic's (D40).
 */

import { ExternalLink, ScanLine, TriangleAlert } from 'lucide-react'
import { useEffect } from 'react'

import { formatClinicDateTime } from '../../../../shri-health/format'
import { useImagingStudy, viewerSrc } from '../../../../shri-health/imagingStudies'
import { patient } from '../../../../shri-health/kit'
import type { ImagingStudy } from '../../../../../src/api/generated/model'
import { ScreenFrame } from '../../app/ScreenFrame'
import { AI_NOTICE } from '../../ui/AiNotice'
import { EmptyState } from '../../ui/EmptyState'
import { Card, PillTag } from '../../ui/primitives'
import { StrokeAnalyses } from '../StrokeAnalyses'

export function ApiDicomStudy({ patientId, imagingStudyId }: { patientId: string; imagingStudyId: string }) {
  const p = patient(patientId)
  const read = useImagingStudy(imagingStudyId)
  // Opened from far down the Imaging reports list, the page starts at its top, with the patient's name in view.
  useEffect(() => window.scrollTo(0, 0), [imagingStudyId])
  if (read.state !== 'ready' || read.study.patientId !== patientId) {
    return (
      <ScreenFrame screenId="S-15-04" patient={p} sub="No study at this address.">
        <Card className="max-w-[640px]">
          <EmptyState
            icon={ScanLine}
            why={read.state === 'denied' ? "Your role can't open imaging studies." : "This study isn't on this patient's chart, or you can't open it here."}
          />
        </Card>
      </ScreenFrame>
    )
  }
  const s = read.study
  const src = viewerSrc(s)
  return (
    <ScreenFrame
      screenId="S-15-04"
      patient={p}
      sub={studyLine(s)}
      chips={
        <>
          {s.modalities.map((m) => (
            <PillTag key={m} tone="neu" size="sm" icon={ScanLine}>
              {m}
            </PillTag>
          ))}
          {read.outline && (
            <PillTag tone="warn" size="sm" icon={TriangleAlert}>
              AI outline
            </PillTag>
          )}
        </>
      }
      actions={
        <a
          href={src}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-[6px] rounded-full border border-sh-line px-[14px] py-[7px] text-[13px] font-semibold text-sh-text hover:bg-sh-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sh-accent"
        >
          <ExternalLink size={14} aria-hidden="true" />
          Open in a new tab
        </a>
      }
    >
      {read.outline && (
        <div role="note" className="mb-[12px] flex items-start gap-[10px] rounded-[12px] border border-sh-warn bg-sh-warn-bg px-[14px] py-[10px] text-[14px]/[1.5] text-sh-text">
          <TriangleAlert size={16} className="mt-[3px] shrink-0 text-sh-warn-fg" aria-hidden="true" />
          <p>
            <span className="font-semibold">AI outline: {AI_NOTICE}</span> It's listed with the series: open it to lay it over the scan, and use the eye in the Segmentation panel to show or hide it.
          </p>
        </div>
      )}
      <iframe
        title={`Image viewer: ${s.description ?? 'imaging study'}`}
        src={src}
        allow="fullscreen"
        className="block h-[calc(100vh-260px)] min-h-[520px] w-full rounded-[16px] border border-sh-line bg-black"
      />
      <div className="mt-[16px] max-w-[720px]">
        <StrokeAnalyses imagingStudyId={s.id} modalities={s.modalities} />
      </div>
    </ScreenFrame>
  )
}

function studyLine(s: ImagingStudy): string {
  const parts = [s.description ?? 'Imaging study', s.startedAt ? `performed ${formatClinicDateTime(s.startedAt)}` : 'date not recorded']
  parts.push(`${s.seriesCount} series, ${s.instanceCount} ${s.instanceCount === 1 ? 'image' : 'images'}`)
  return parts.join(' · ')
}
