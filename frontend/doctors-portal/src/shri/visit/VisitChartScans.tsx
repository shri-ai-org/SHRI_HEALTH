/**
 * The chart column's scans in the visit workspace (D132): each imaging study on the chart is a row;
 * pressing it shows the study in the side panel, beside the visit, with "Open in viewer", which
 * opens the image viewer page (S-15-04) in a new tab so the visit stays where it is. Read only, from
 * shri-health/imagingStudies.ts; every time is the clinic's (D40).
 */

import { ExternalLink, ScanLine } from 'lucide-react'

import type { Patient } from '@/data/kit'

import type { ImagingStudySummary } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import { studyPagePath, usePatientImagingStudies } from '../../../shri-health/imagingStudies'
import { StrokeAnalyses } from '../imaging/StrokeAnalyses'
import { Icon } from '../ui/primitives'

import { useSidePanel } from './SidePanel'

const when = (s: ImagingStudySummary) => (s.startedAt ? formatClinicDateTime(s.startedAt) : 'date not recorded')

export function VisitChartScans({ patient, onOpened }: { patient: Patient; onOpened?: () => void }) {
  const studies = usePatientImagingStudies(patient.id)
  const panel = useSidePanel()
  // A role that can't read imaging studies, or a chart with none, shows nothing here: the column stays short.
  if (studies.denied || studies.items.length === 0) return null
  return (
    <section aria-label="Scans" className="flex flex-col gap-[8px]">
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">Scans</h3>
      <ul className="flex flex-col gap-[8px]">
        {studies.items.map((s) => (
          <li key={s.id}>
            <button
              type="button"
              onClick={() => {
                panel.open({ title: s.description ?? 'Imaging study', content: <StudyCard patientId={patient.id} study={s} /> })
                onOpened?.()
              }}
              className="flex min-h-[44px] w-full flex-col gap-[2px] rounded-[14px] bg-sh-inner px-[12px] py-[8px] text-left hover:bg-sh-hover"
            >
              <span className="flex w-full items-center justify-between gap-[8px]">
                <span className="min-w-0 truncate text-[14px] font-semibold text-sh-text">{s.description ?? 'Imaging study'}</span>
                <span className="inline-flex shrink-0 items-center gap-[4px] text-[12px] font-semibold text-sh-text-2">
                  <Icon icon={ScanLine} size={13} />
                  {s.modalities.join(', ')}
                </span>
              </span>
              <span className="text-[12px] tabular-nums text-sh-text-2">{when(s)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function StudyCard({ patientId, study: s }: { patientId: string; study: ImagingStudySummary }) {
  const href = `${import.meta.env.BASE_URL}${studyPagePath(patientId, s.id).replace(/^\//, '')}`
  return (
    <div className="flex flex-col gap-[12px] text-[14px] text-sh-text">
      <p className="text-[13px] tabular-nums text-sh-text-2">
        {s.modalities.join(', ')} · {when(s)} · {s.seriesCount} series, {s.instanceCount} {s.instanceCount === 1 ? 'image' : 'images'}
      </p>
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex w-fit items-center gap-[6px] rounded-full bg-sh-primary px-[16px] py-[8px] text-[14px] font-semibold text-sh-on-primary hover:bg-sh-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sh-accent"
      >
        <ExternalLink size={15} aria-hidden="true" />
        Open in viewer
      </a>
      <p className="text-[12px] text-sh-text-2">Opens in a new tab, so this visit stays open.</p>
      <StrokeAnalyses imagingStudyId={s.id} modalities={s.modalities} />
    </div>
  )
}
