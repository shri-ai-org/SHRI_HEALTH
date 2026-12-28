/**
 * SHRI_HEALTH: the Overview's imaging card (a report viewer): the latest imaging report's image beside
 * its short result (study, impression, who and when). The image opens a larger viewer, the existing
 * reading workstation (zoom, pan, fit and reset, window/level, invert, rotate, flip, measure) with
 * the full report beside it and a full-screen button. Every adjustment is for viewing only: nothing
 * is written to the record, and the viewer's marks are cleared when it closes.
 *
 * The scan's pixels are never recoloured. A tiny image is scaled with crisp pixels inside a fixed
 * aspect box, so it reads as an enlarged illustration rather than a broken one. The images are the
 * report's own illustrative files (synthetic, not diagnostic; D12).
 */

import { Maximize2, Minimize2, ScanLine } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import type { Patient } from '@/data/kit'

import { usePatientImagingReports, type ImagingReportRow } from '../../../shri-health/results'
import { formatClinicDateTime } from '../../../shri-health/format'
import { KIND_TITLE, shownAnalysis, useAnalysedScans } from '../../../shri-health/scanAi'
import { ILLUSTRATIVE, canView, illustrativeSeries, loadImages, type LoadedImage } from '../logic/imagingImages'
import { recordPath } from '../logic/record'
import { useImaging } from '../state/imaging'
import { ScanSlices } from '../imaging/ScanSlices'
import { Workstation } from '../imaging/viewer/Workstation'
import { Dialog } from '../ui/Dialog'
import { Pill, Skeleton } from '../ui/primitives'
import { TextLink } from './bits'
import { RecordEmpty, SectionCard, StatusChip } from './recordUi'

const when = (at?: string) => (at ? formatClinicDateTime(at) : 'date not recorded')

/** The study type, read from the study's name when it starts with one (no field for it in the API); otherwise none. */
const TYPES: [RegExp, string][] = [
  [/^CT\b/i, 'CT'],
  [/^(MRI?|MR)\b/i, 'MRI'],
  [/^(XR|X-ray)\b/i, 'X-ray'],
  [/^(US|Ultrasound)\b/i, 'Ultrasound'],
]
export function studyType(name: string): string | undefined {
  return TYPES.find(([re]) => re.test(name.trim()))?.[1]
}

/** Crisp pixels for small illustrative images, never a colour change. */
const CRISP = '[image-rendering:pixelated]'

type Load = { state: 'loading' } | { state: 'ready'; loaded: LoadedImage[] } | { state: 'error' }

function useReportImages(report: ImagingReportRow | undefined): [Load, () => void] {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [retried, setRetried] = useState(false)
  const images = report?.images
  useEffect(() => {
    if (!images || images.length === 0) return
    let live = true
    setLoad({ state: 'loading' })
    loadImages(images).then(
      (loaded) => live && setLoad({ state: 'ready', loaded }),
      () => live && setLoad({ state: 'error' }),
    )
    return () => {
      live = false
    }
  }, [images, attempt])
  // A one-time link works once: when the image fails, fresh links are asked for once, quietly.
  function onImageError() {
    if (retried) return setLoad({ state: 'error' })
    setRetried(true)
    setAttempt((a) => a + 1)
  }
  return [load, onImageError]
}

/** The scan each chart's card was left on, so coming back from its page doesn't reset the list. */
const pickedScans = new Map<string, string>()

export function ImagingOverviewCard({ patient: p, className }: { patient: Patient; className?: string }) {
  const navigate = useNavigate()
  const imaging = usePatientImagingReports(p.id)
  // Scans with an AI analysis (none while the feature is off): the card opens on one by default.
  const [scans] = useAnalysedScans(p.id)
  const analysed = scans.state === 'ready' ? scans.scans : []
  const [picked, setPickedState] = useState(() => pickedScans.get(p.id))
  const setPicked = (reportId: string) => {
    pickedScans.set(p.id, reportId)
    setPickedState(reportId)
  }
  // The one picked; else the report of an analysed scan; else the latest with an image; else the latest.
  const report =
    imaging.items.find((r) => r.id === picked) ??
    imaging.items.find((r) => analysed.some((s) => s.study.reportId === r.id)) ??
    imaging.items.find(canView) ??
    imaging.items[0]
  const scan = analysed.find((s) => s.study.reportId === report?.id)
  const analysis = scan && shownAnalysis(scan.analyses)
  const [load, onImageError] = useReportImages(report)
  const [open, setOpen] = useState(false)

  return (
    <SectionCard
      title="Report viewer"
      icon={ScanLine}
      tone="accent"
      right={report ? <TextLink onClick={() => navigate(recordPath(p, 'reports'))}>See all</TextLink> : undefined}
      className={className}
    >
      {imaging.denied ? (
        <RecordEmpty>Your role can't read imaging reports.</RecordEmpty>
      ) : !report ? (
        <RecordEmpty>No imaging reports yet.</RecordEmpty>
      ) : (
        // The mock's report viewer: the image big on top, then the study, its type, who and when, and the impression.
        <div className="flex flex-col gap-[12px]">
          {/* A read that failed is said so: the AI entry never just disappears. */}
          {scans.state === 'failed' && (
            <p role="alert" className="text-[13px] text-sh-text">AI analysis: Result unavailable. It couldn't be loaded; open the chart again to retry.</p>
          )}
          {analysed.length > 0 && imaging.items.length > 1 && (
            <label className="flex items-center gap-[8px] text-[13px] text-sh-text-2">
              Scan
              <select
                value={report.id}
                onChange={(e) => setPicked(e.target.value)}
                className="min-w-0 flex-1 rounded-[10px] border border-sh-line bg-sh-card px-[10px] py-[6px] text-[13px] text-sh-text"
              >
                {imaging.items.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} · {when(r.studiedAt)}
                    {analysed.some((s) => s.study.reportId === r.id) ? ' · AI analysis' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {scan && analysis ? (
            <div>
              {/* This scan's own picture, never another's: the click opens its analysis. */}
              <button
                type="button"
                onClick={() => navigate(`/radiology/study/${scan.study.id}/view?patient=${p.id}&ai=1`)}
                aria-label={`Open the AI analysis of ${report.name}`}
                className="block w-full rounded-[16px] outline-offset-2 transition-shadow duration-150 hover:shadow-[0_0_0_3px_var(--accent)] focus-visible:outline-2 focus-visible:outline-sh-accent"
              >
                <ScanSlices key={scan.study.id} study={scan.study} compact />
              </button>
              <p className="mt-[8px] flex flex-wrap items-center gap-[8px] text-[13px] text-sh-text-2">
                <StatusChip word="AI analysis" tone="warn" />
                <span>
                  {KIND_TITLE[analysis.kind]} · research use only
                </span>
              </p>
              {/* A real, licensed image carries its credit wherever it is shown (D131). */}
              {scan.study.attribution && (
                <p className="mt-[4px] text-[11px] text-sh-text-2">
                  Images: {scan.study.attribution.text} ({scan.study.attribution.license})
                  {scan.study.attribution.changes && ` · ${scan.study.attribution.changes}`}
                </p>
              )}
            </div>
          ) : canView(report) ? (
            <div>
              {load.state === 'ready' ? (
                <button
                  type="button"
                  onClick={() => setOpen(true)}
                  aria-label={`Open ${report.name} in the viewer`}
                  className="flex h-[300px] w-full items-center justify-center overflow-hidden rounded-[16px] bg-black sm:h-[360px] outline-offset-2 transition-shadow duration-150 hover:shadow-[0_0_0_3px_var(--accent)] focus-visible:outline-2 focus-visible:outline-sh-accent"
                >
                  <img src={load.loaded[0]!.src} alt={load.loaded[0]!.image.caption ?? report.name} onError={onImageError} className={`h-full w-full object-contain ${CRISP}`} />
                </button>
              ) : load.state === 'error' ? (
                <p className="text-[13px] text-sh-text-2">The image couldn't be loaded.</p>
              ) : (
                <Skeleton className="h-[300px] w-full rounded-[16px] sm:h-[360px]" />
              )}
              <p className="mt-[8px] text-[13px] text-sh-text-2">
                <span className="font-semibold text-sh-text">{ILLUSTRATIVE}</span>, not diagnostic
              </p>
            </div>
          ) : null}
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-[8px]">
              <span className="text-[15px]/[1.3] font-semibold text-sh-text">{report.name}</span>
              {studyType(report.name) && <StatusChip word={studyType(report.name)!} tone="neu" />}
              {report.status !== 'final' && <StatusChip word={report.status} tone={report.status === 'amended' || report.status === 'corrected' ? 'warn' : 'neu'} />}
            </p>
            <p className="mt-[2px] text-[13px] tabular-nums text-sh-text-2">
              {when(report.studiedAt)}
              {report.performer && ` · ${report.performer}`}
            </p>
            {report.impression ? (
              <div className="mt-[10px] rounded-[14px] bg-sh-inner px-[14px] py-[10px]">
                <p className="text-[13px] font-semibold text-sh-text-2">Impression</p>
                <p className="mt-[4px] text-[14px]/[1.5] text-sh-text">{report.impression}</p>
              </div>
            ) : (
              <p className="mt-[10px] text-[14px] text-sh-text-2">No impression has been written yet.</p>
            )}
            {!scan && !canView(report) && <p className="mt-[10px] text-[13px] text-sh-text-2">No image is attached to this report.</p>}
          </div>
        </div>
      )}
      {report && load.state === 'ready' && <ImagingViewerDialog open={open} onClose={() => setOpen(false)} report={report} loaded={load.loaded} onImageError={onImageError} />}
    </SectionCard>
  )
}

/** The larger viewer: the reading workstation, the full report beside it, and full screen. View only. */
export function ImagingViewerDialog({
  open,
  onClose,
  report: r,
  loaded,
  onImageError,
}: {
  open: boolean
  onClose: () => void
  report: ImagingReportRow
  loaded: LoadedImage[]
  onImageError?: () => void
}) {
  const studyId = `overview:${r.id}`
  const frame = useRef<HTMLDivElement>(null)
  const [full, setFull] = useState(false)

  useEffect(() => {
    const sync = () => setFull(document.fullscreenElement === frame.current && frame.current !== null)
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])

  function close() {
    // Nothing from the viewer is kept: its marks go when it closes.
    useImaging.getState().setAnnotations(studyId, [])
    if (document.fullscreenElement) void document.exitFullscreen?.()
    onClose()
  }

  function toggleFull() {
    if (document.fullscreenElement) void document.exitFullscreen?.()
    else void frame.current?.requestFullscreen?.()
  }

  return (
    <Dialog open={open} onClose={close} title={r.name} subtitle={`${when(r.studiedAt)}${r.performer ? ` · ${r.performer}` : ''}`} icon={ScanLine} width={1180}>
      <div ref={frame} className="grid grid-cols-1 gap-[16px] bg-sh-card lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0">
          <div className="mb-[8px] flex flex-wrap items-center justify-between gap-[8px]">
            <p className="text-[13px] text-sh-text-2">For viewing only: nothing here is saved to the record.</p>
            <Pill variant="control" size="md" icon={full ? Minimize2 : Maximize2} onClick={toggleFull}>
              {full ? 'Leave full screen' : 'Full screen'}
            </Pill>
          </div>
          <Workstation series={illustrativeSeries(r.id, r.name, loaded)} studyId={studyId} onImageError={onImageError} className="[&_img]:[image-rendering:pixelated]" />
          <p className="mt-[8px] text-[13px] text-sh-text-2">
            <span className="font-semibold text-sh-text">{ILLUSTRATIVE}</span>, not diagnostic · {loaded[0]?.image.caption}
          </p>
        </div>
        <aside aria-label="Report" className="min-w-0 lg:max-h-[70vh] lg:overflow-y-auto">
          {r.impression && (
            <div className="rounded-[14px] bg-sh-inner px-[14px] py-[10px]">
              <p className="text-[13px] font-semibold text-sh-text-2">Impression</p>
              <p className="mt-[4px] text-[14px]/[1.5] text-sh-text">{r.impression}</p>
            </div>
          )}
          <p className="mt-[12px] text-[13px] font-semibold text-sh-text-2">Full report</p>
          <p className="mt-[4px] whitespace-pre-line text-[14px]/[1.55] text-sh-text">{r.text || 'No report text yet.'}</p>
        </aside>
      </div>
    </Dialog>
  )
}
