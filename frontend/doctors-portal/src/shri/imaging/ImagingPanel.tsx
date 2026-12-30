/**
 * SHRI_HEALTH: every scan and imaging report of a patient, looked at in place: a tab for each, newest
 * first, the pictures on the left and the report with the AI's result on the right. The same panel is
 * on the visit page and on the chart Overview, so a doctor never leaves either to see an image.
 *
 * It opens on the newest scan with an AI result, else the newest with pictures. Only the picked study
 * is opened (the API records each viewing). A report's own pictures are illustrative and say so; a
 * stored scan carries its credit (D131). AI results are for research only, stay hidden until a
 * clinician acknowledges that (D133), and are never made up: no result says there is none.
 */

import { Play, ScanLine, TriangleAlert } from 'lucide-react'
import { Component, Suspense, useCallback, useEffect, useState, type KeyboardEvent, type ReactNode } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { formatClinicDateTime, formatDate } from '../../../shri-health/format'
import { hasPermission } from '../../../shri-health/opd'
import { hasPictures, hasResult, imagingTabs, isHeadCt, openingTab, usePatientScans, useScanStudy, type ImagingTab } from '../../../shri-health/patientImaging'
import { forget } from '../../../shri-health/resource'
import { usePatientImagingReports, type ImagingReportRow } from '../../../shri-health/results'
import { KIND_TITLE, imageRefusal, runBleedAnalysis, scanAiOn, shownAnalysis } from '../../../shri-health/scanAi'
import { cn } from '../lib/cn'
import { ILLUSTRATIVE, loadImages, type LoadedImage } from '../logic/imagingImages'
import { RecordEmpty, SectionCard, StatusChip } from '../record/recordUi'
import { Icon, Pill, PillTag } from '../ui/primitives'
import { AiFindings, NOTICE } from './AiFindings'
import { PictureFailed, PictureLoading } from './LoadState'
import { outlineCaution, ScanSlices } from './ScanSlices'
import { Stage } from './Stage'

const when = (at?: string) => (at ? formatClinicDateTime(at) : 'date not recorded')
/** Tabs shown before "All N". */
const TABS = 6
const VIEWER = 'h-[min(70vh,640px)] min-h-[320px]'

export function ImagingPanel(props: { patientId: string; title?: string; right?: ReactNode; className?: string }) {
  const { title = 'Imaging', right, className, patientId } = props
  const card = (children: ReactNode) => (
    <SectionCard title={title} icon={ScanLine} tone="accent" right={right} className={cn('@container min-w-0', className)}>
      {children}
    </SectionCard>
  )
  return card(
    <PanelBoundary key={patientId} patientId={patientId}>
      <Suspense fallback={<PictureLoading what="The imaging" className={VIEWER} />}>
        <Panel patientId={patientId} />
      </Suspense>
    </PanelBoundary>,
  )
}

/** The tab each chart was left on, so coming back to it doesn't start over. */
const picked = new Map<string, string>()

function Panel({ patientId }: { patientId: string }) {
  const reports = usePatientImagingReports(patientId)
  const { read, replace, again } = usePatientScans(patientId)
  const [choice, setChoice] = useState(() => picked.get(patientId))
  const [all, setAll] = useState(false)
  // Which tab opens depends on the scans and their results, so nothing opens before both are read.
  if (read.state === 'loading') return <PictureLoading what="The imaging" onRetry={() => void again()} className={VIEWER} />

  const tabs = imagingTabs(reports.items, read.state === 'ready' ? read.scans : [])
  const tab = tabs.find((t) => t.key === choice) ?? openingTab(tabs)
  const pick = (key: string) => {
    picked.set(patientId, key)
    setChoice(key)
  }
  // The picked one always has its tab on screen.
  const shown = all || tabs.length <= TABS ? tabs : tabs.filter((t, i) => i < TABS || t === tab)

  return (
    <div data-no-imaging={tab ? undefined : ''} className="flex min-w-0 flex-col gap-[14px]">
      {read.state === 'failed' && (
        <p role="alert" className="flex flex-wrap items-center gap-[8px] text-[13px] text-sh-text">
          The stored scans couldn't be loaded.
          <Pill variant="control" size="sm" onClick={() => void again()}>
            Try again
          </Pill>
        </p>
      )}
      {!tab ? (
        <RecordEmpty>{reports.denied ? "Your role can't read imaging reports." : read.state === 'failed' ? 'No imaging reports.' : 'No imaging on file.'}</RecordEmpty>
      ) : (
        <>
          {tabs.length > 1 && <Tabs tabs={shown} on={tab.key} onPick={pick} more={tabs.length - shown.length} onMore={() => setAll(true)} />}
          <div role={tabs.length > 1 ? 'tabpanel' : undefined} aria-label={tabs.length > 1 ? tab.title : undefined} className={cn('grid grid-cols-1 gap-[18px]', hasPictures(tab) && '@min-[660px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]')}>
            {tab.scan ? (
              <ScanView key={tab.key} tab={tab} onChanged={replace} onRun={again} />
            ) : (
              <>
                {tab.report && tab.report.images.length > 0 && <Pictures key={tab.key} report={tab.report} />}
                <div className="min-w-0">
                  <Report tab={tab} />
                  {!hasPictures(tab) && <p className="mt-[10px] text-[13px] text-sh-text-2">No image is attached to this report.</p>}
                </div>
              </>
            )}
          </div>
        </>
      )}
    </div>
  )
}

function Tabs({ tabs, on, onPick, more, onMore }: { tabs: ImagingTab[]; on: string; onPick: (key: string) => void; more: number; onMore: () => void }) {
  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    const i = tabs.findIndex((t) => t.key === on)
    const next = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : null
    if (next === null) return
    e.preventDefault()
    const key = tabs[(next + tabs.length) % tabs.length]!.key
    onPick(key)
    e.currentTarget.querySelector<HTMLButtonElement>(`[data-tab="${key}"]`)?.focus()
  }
  return (
    <div className="flex flex-wrap items-center gap-[8px]">
      <div role="tablist" aria-label="Scans and imaging reports, newest first" onKeyDown={onKey} className="flex min-w-0 flex-wrap gap-[8px]">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            data-tab={t.key}
            aria-selected={t.key === on}
            tabIndex={t.key === on ? 0 : -1}
            title={`${t.title} · ${when(t.at)}`}
            onClick={() => onPick(t.key)}
            className={cn(
              'inline-flex min-h-[44px] min-w-0 max-w-[280px] items-center gap-[8px] rounded-[14px] px-[14px] py-[6px] text-left text-[13px]/[1.3] transition-colors duration-150',
              t.key === on ? 'bg-sh-primary text-sh-on-primary' : 'bg-sh-control text-sh-text hover:bg-sh-hover-strong',
            )}
          >
            <span className="min-w-0">
              <span className="block truncate font-medium" title={t.title}>
                {t.title}
              </span>
              <span className="block text-[12px] tabular-nums opacity-80">
                {t.at ? formatDate(t.at) : 'no date'}
                {!hasPictures(t) && ' · report only'}
              </span>
            </span>
            {hasResult(t) && <StatusChip word="AI" tone="warn" />}
          </button>
        ))}
      </div>
      {more > 0 && (
        <Pill variant="ghost" size="md" onClick={onMore}>
          {more} more
        </Pill>
      )}
    </div>
  )
}

function ScanView({ tab, onChanged, onRun }: { tab: ImagingTab; onChanged: (a: ImagingAnalysis) => void; onRun: () => Promise<void> }) {
  const scan = tab.scan!
  const [read, retry] = useScanStudy(scan.study.id)
  const a = shownAnalysis(scan.analyses)
  const seen = a?.status === 'succeeded' && Boolean(a.acknowledgedAt)
  // A restricted chart: the page shows its own sealed card (D37).
  if (read.state === 'failed' && imageRefusal(read.error) === 'restricted') throw read.error
  return (
    <>
      <div className="min-w-0">
        {read.state === 'loading' ? (
          <PictureLoading what="The scan" onRetry={retry} className={VIEWER} />
        ) : read.state === 'failed' ? (
          imageRefusal(read.error) === 'hidden' ? (
            <p className="text-[13px] text-sh-text-2">Your role can't open this scan's images.</p>
          ) : (
            <PictureFailed what="The scan" onRetry={retry} className={VIEWER} />
          )
        ) : (
          <>
            <ScanSlices study={read.study} about={tab.title} overlaySeriesUid={seen ? a.overlaySeriesUid : undefined} caution={outlineCaution(read.study.studyInstanceUid, a)} />
            {read.study.attribution && (
              <p className="mt-[8px] text-[12px]/[1.5] text-sh-text-2">
                Images: {read.study.attribution.text} ({read.study.attribution.license})
                {read.study.attribution.changes && ` · ${read.study.attribution.changes}`}
              </p>
            )}
          </>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-[16px]">
        <AiPart tab={tab} a={a} onChanged={onChanged} onRun={onRun} />
        <Report tab={tab} />
      </div>
    </>
  )
}

/** The AI's result, or for a head CT without one, the button that asks for it. Nothing otherwise. */
function AiPart({ tab, a, onChanged, onRun }: { tab: ImagingTab; a?: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void; onRun: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const scan = tab.scan!
  if (scan.analysesFailed) return <p role="alert" className="text-[13px] text-sh-text">AI analysis: Result unavailable. It couldn't be loaded; open the chart again to retry.</p>
  const mayRun = scanAiOn() && isHeadCt(tab) && hasPermission('imaging-analyses:create')
  if (!a && !mayRun) return null

  async function run() {
    setBusy(true)
    setProblem('')
    try {
      await runBleedAnalysis(scan.study.id)
      await onRun()
    } catch (e) {
      setProblem(e instanceof Error && e.message ? e.message : 'The analysis could not be started.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="AI analysis" className="rounded-[16px] border border-sh-line px-[16px] py-[14px]">
      <h3 className="mb-[10px] flex flex-wrap items-center gap-[8px] text-[14px] font-semibold text-sh-text">
        {a ? KIND_TITLE[a.kind] : 'Stroke CT analysis'}
        {a?.precomputed && (
          <PillTag tone="neu" size="sm">
            Precomputed
          </PillTag>
        )}
      </h3>
      {a ? <AiFindings key={a.id} a={a} onChanged={onChanged} /> : <p className="text-[13px]/[1.5] text-sh-text-2">No analysis has been run on this scan. {NOTICE} Nothing is written to the chart.</p>}
      {mayRun && (!a || a.status === 'failed') && (
        <Pill variant="control" size="lg" icon={Play} className="mt-[10px]" disabled={busy} onClick={() => void run()}>
          {busy ? 'Starting…' : 'Run stroke CT analysis'}
        </Pill>
      )}
      {problem && (
        <p role="alert" className="mt-[8px] text-[13px] text-sh-text">
          The analysis was not started. {problem}
        </p>
      )}
    </section>
  )
}

function Report({ tab }: { tab: ImagingTab }) {
  const [full, setFull] = useState(true)
  const r = tab.report
  if (!r)
    return (
      <div>
        <Heading tab={tab} />
        <p className="mt-[8px] text-[13px] text-sh-text-2">No written report is linked to this scan.</p>
      </div>
    )
  return (
    <div className="min-w-0">
      <Heading tab={tab} />
      {r.impression ? (
        <div className="mt-[10px] rounded-[14px] bg-sh-inner px-[14px] py-[10px]">
          <p className="text-[13px] font-semibold text-sh-text-2">Impression</p>
          <p className="mt-[4px] text-[14px]/[1.5] text-sh-text">{r.impression}</p>
        </div>
      ) : (
        <p className="mt-[10px] text-[14px] text-sh-text-2">No impression has been written yet.</p>
      )}
      {r.text && (
        <>
          <Pill variant="ghost" size="md" className="mt-[6px] -ml-[8px]" aria-expanded={full} onClick={() => setFull(!full)}>
            {full ? 'Hide the full report' : 'Read the full report'}
          </Pill>
          {full && <p className="mt-[4px] whitespace-pre-line text-[14px]/[1.55] text-sh-text">{r.text}</p>}
        </>
      )}
    </div>
  )
}

function Heading({ tab }: { tab: ImagingTab }) {
  const status = tab.report?.status
  return (
    <>
      <p className="flex flex-wrap items-center gap-[8px]">
        <span className="text-[15px]/[1.3] font-semibold text-sh-text">{tab.title}</span>
        {tab.type && <StatusChip word={tab.type} tone="neu" />}
        {status && status !== 'final' && <StatusChip word={status} tone={status === 'amended' || status === 'corrected' ? 'warn' : 'neu'} />}
      </p>
      <p className="mt-[2px] text-[13px] tabular-nums text-sh-text-2">
        {when(tab.at)}
        {tab.report?.performer && ` · ${tab.report.performer}`}
      </p>
    </>
  )
}

/** A report's own pictures (illustrative, never diagnostic): one, or a few to step through. */
function Pictures({ report }: { report: ImagingReportRow }) {
  const [load, setLoad] = useState<{ state: 'loading' } | { state: 'failed' } | { state: 'ready'; loaded: LoadedImage[] }>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [index, setIndex] = useState(0)
  const move = useCallback((next: (i: number) => number) => setIndex(next), [])
  const { images } = report
  useEffect(() => {
    let live = true
    setLoad({ state: 'loading' })
    loadImages(images).then(
      (loaded) => live && setLoad({ state: 'ready', loaded }),
      () => live && setLoad({ state: 'failed' }),
    )
    return () => {
      live = false
    }
  }, [images, attempt])
  if (load.state === 'loading') return <PictureLoading key={attempt} what="The image" onRetry={() => setAttempt((n) => n + 1)} className={VIEWER} />
  if (load.state === 'failed') return <PictureFailed what="The image" onRetry={() => setAttempt((n) => n + 1)} className={VIEWER} />
  const at = load.loaded[Math.min(index, load.loaded.length - 1)]!
  return (
    <div className="min-w-0">
      <Stage
        label={`${report.name}: ${ILLUSTRATIVE.toLowerCase()} ${index + 1} of ${load.loaded.length}`}
        count={load.loaded.length}
        index={index}
        onIndex={move}
        unit="Picture"
        note={
          <p className="text-[13px] text-sh-text-2">
            <span className="font-semibold text-sh-text">{ILLUSTRATIVE}</span>, not diagnostic
            {at.image.caption && ` · ${at.image.caption}`}
          </p>
        }
      >
        {/* Never recoloured; a small picture is enlarged with crisp pixels. A one-time link works once: a failure asks for a fresh one, once, then says so. */}
        <img
          src={at.src}
          alt={at.image.caption ?? report.name}
          draggable={false}
          onError={() => (attempt === 0 ? setAttempt(1) : setLoad({ state: 'failed' }))}
          className="size-full object-contain [image-rendering:pixelated]"
        />
      </Stage>
    </div>
  )
}

class PanelBoundary extends Component<{ patientId: string; children: ReactNode }, { error?: unknown }> {
  state: { error?: unknown } = {}
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    const { error } = this.state
    if (error === undefined) return this.props.children
    // A restricted chart keeps the route's own sealed card.
    if (imageRefusal(error) === 'restricted') throw error
    return (
      <div role="alert" className="flex flex-wrap items-center gap-[10px] text-[14px] text-sh-text">
        <Icon icon={TriangleAlert} size={16} />
        The imaging could not be loaded.
        <Pill
          variant="control"
          size="md"
          onClick={() => {
            forget(`imaging-reports:${this.props.patientId}`)
            this.setState({ error: undefined })
          }}
        >
          Try again
        </Pill>
      </div>
    )
  }
}
