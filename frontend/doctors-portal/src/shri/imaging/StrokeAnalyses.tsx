/**
 * SHRI_HEALTH: a study's stroke analyses (D133, D137; #635 Stage 3), in the study card of the
 * visit's side panel and under the image viewer. MD and APP run an analysis on the study (bleed or
 * perfusion on a head CT, the ischemic lesion on a brain MRI); the job is queued and this list reads
 * again every 15 seconds until it's done.
 *
 * Research use only, not for diagnosis. A finished result's values stay hidden until a clinician who
 * can run analyses acknowledges the notice; then the findings card shows exactly what the server's
 * fixed template says (its lines, "Large vessel occlusion: not assessed", its limits and credits),
 * with the model's provenance. A result computed ahead of time says "Precomputed". Nothing here
 * writes to the chart, a note or an order. A role or clinic the feature is off for sees nothing, and
 * nothing shows at all unless the build sets VITE_FEATURE_STROKE_ANALYSES=on.
 */

import { Activity, Brain, RotateCcw, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '../../../../src/api/client'
import type { ImagingAnalysis, ImagingAnalysisKind } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import {
  ANALYSIS_POLL_MS,
  KIND_LABEL,
  STATUS_LABEL,
  acknowledgeStudyAnalysis,
  hiddenBy,
  isPending,
  kindsFor,
  loadStudyAnalyses,
  mayRunAnalyses,
  runStudyAnalysis,
  runtimeText,
  strokeAnalysesOn,
  type AnalysesRead,
} from '../../../shri-health/imagingAnalyses'
import { Pill, PillTag } from '../ui/primitives'

/** The words every result carries (D133); the API sends the same text as researchUseNotice. */
const NOTICE = 'Research use only, not for diagnosis.'

/** Why the server refused a run on this study (409 invalid-state-transition), per kind. */
const WRONG_STUDY: Record<ImagingAnalysisKind, string> = {
  bleed: 'A bleed analysis needs a head CT.',
  perfusion: 'A perfusion analysis needs a head CT with a perfusion series.',
  ischemic: 'An ischemic lesion analysis needs a brain MRI with its diffusion series (DWI and ADC).',
}

type Load = { state: 'loading' } | { state: 'failed' } | AnalysesRead

type StudyProps = { imagingStudyId: string; modalities: readonly string[] }

/** The section where a study is shown (the visit's side panel and the viewer), behind its flag. */
export function StrokeAnalyses(props: StudyProps) {
  return strokeAnalysesOn() ? <StudyAnalyses {...props} /> : null
}

function StudyAnalyses({ imagingStudyId, modalities }: StudyProps) {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const alive = useRef(true)
  const refresh = useCallback(async () => {
    try {
      const next = await loadStudyAnalyses(imagingStudyId)
      if (alive.current) setLoad(next)
    } catch {
      if (alive.current) setLoad((l) => (l.state === 'ready' ? l : { state: 'failed' }))
    }
  }, [imagingStudyId])

  useEffect(() => {
    alive.current = true
    void refresh()
    return () => {
      alive.current = false
    }
  }, [refresh])

  const pending = load.state === 'ready' && load.items.some(isPending)
  useEffect(() => {
    if (!pending) return
    const t = window.setInterval(() => void refresh(), ANALYSIS_POLL_MS)
    return () => window.clearInterval(t)
  }, [pending, refresh])

  if (load.state === 'hidden') return null
  // Someone who can only read results, on a study with none, has nothing to see here.
  if (load.state === 'ready' && load.items.length === 0 && !mayRunAnalyses()) return null
  return (
    <section aria-label="Stroke analysis" className="flex flex-col gap-[10px]">
      <div className="flex flex-wrap items-center gap-[8px]">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">Stroke analysis</h3>
        <PillTag tone="warn" size="xs" icon={TriangleAlert}>
          Research use only
        </PillTag>
      </div>
      {load.state === 'loading' && <p className="text-[13px] text-sh-text-2">Reading this study's analyses…</p>}
      {load.state === 'failed' && (
        <div role="alert" className="flex flex-wrap items-center gap-[8px] text-[13px] text-sh-text">
          The stroke analyses could not be read.
          <Pill size="sm" variant="control" icon={RotateCcw} onClick={() => void refresh()}>
            Try again
          </Pill>
        </div>
      )}
      {load.state === 'ready' && (
        <>
          <RunActions imagingStudyId={imagingStudyId} modalities={modalities} items={load.items} onRun={refresh} onHidden={() => setLoad({ state: 'hidden' })} />
          {load.items.length === 0 ? (
            <p className="text-[13px] text-sh-text-2">No analysis has been run on this study.</p>
          ) : (
            <ul className="flex flex-col gap-[10px]">
              {load.items.map((a) => (
                <li key={a.id}>
                  <AnalysisCard a={a} onChanged={(next) => setLoad((l) => (l.state === 'ready' ? { ...l, items: l.items.map((x) => (x.id === next.id ? next : x)) } : l))} />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

function RunActions({
  imagingStudyId,
  modalities,
  items,
  onRun,
  onHidden,
}: {
  imagingStudyId: string
  modalities: readonly string[]
  items: ImagingAnalysis[]
  onRun: () => Promise<void>
  onHidden: () => void
}) {
  const [busy, setBusy] = useState<ImagingAnalysisKind | undefined>()
  const [message, setMessage] = useState<string | undefined>()
  const [unavailable, setUnavailable] = useState<ImagingAnalysisKind[]>([])
  const kinds = kindsFor(modalities).filter((k) => !unavailable.includes(k))
  if (!mayRunAnalyses() || kindsFor(modalities).length === 0) return null

  const run = async (kind: ImagingAnalysisKind) => {
    setBusy(kind)
    setMessage(undefined)
    try {
      await runStudyAnalysis(imagingStudyId, kind)
      await onRun()
    } catch (e) {
      if (e instanceof ApiError && e.status === 503) {
        // No model for this kind on this server: that button goes; the others stay.
        setUnavailable((u) => [...u, kind])
        setMessage(`${KIND_LABEL[kind]} analysis isn't available on this server.`)
      } else if (hiddenBy(e)) onHidden()
      else if (e instanceof ApiError && e.status === 409 && e.code === 'invalid-state-transition') setMessage(WRONG_STUDY[kind])
      else setMessage('The analysis could not be started. Try again in a moment.')
    } finally {
      setBusy(undefined)
    }
  }

  return (
    <div className="flex flex-col gap-[6px]">
      {kinds.length > 0 && (
        <div className="flex flex-wrap gap-[8px]">
          {kinds.map((k) => {
            const running = items.some((a) => a.kind === k && isPending(a))
            return (
              <Pill key={k} size="sm" variant="control" icon={k === 'ischemic' ? Brain : Activity} disabled={busy !== undefined || running} onClick={() => void run(k)}>
                {busy === k ? 'Starting…' : running ? `${KIND_LABEL[k]}: in progress` : `Run ${KIND_LABEL[k].toLowerCase()} analysis`}
              </Pill>
            )
          })}
        </div>
      )}
      {message && (
        <p role="status" className="text-[13px] text-sh-text">
          {message}
        </p>
      )}
    </div>
  )
}

function AnalysisCard({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  return (
    <article aria-label={`${KIND_LABEL[a.kind]} analysis`} className="flex flex-col gap-[8px] rounded-[14px] bg-sh-inner px-[12px] py-[10px] text-[13px] text-sh-text">
      <header className="flex flex-wrap items-center gap-[6px]">
        <span className="text-[14px] font-semibold">{KIND_LABEL[a.kind]}</span>
        <PillTag tone={a.status === 'failed' ? 'crit' : a.status === 'succeeded' ? 'norm' : 'pend'} size="xs">
          {STATUS_LABEL[a.status]}
        </PillTag>
        {a.precomputed && (
          <PillTag tone="neu" size="xs">
            Precomputed
          </PillTag>
        )}
        <span className="text-[12px] tabular-nums text-sh-text-2">
          {formatClinicDateTime(a.requestedAt)} · {a.requestedBy.displayName}
        </span>
      </header>
      {isPending(a) && (
        <p className="text-[13px] text-sh-text-2">
          {a.status === 'queued' ? 'Waiting its turn: one imaging job runs at a time.' : 'Running. It can take several minutes; this list updates by itself.'}
        </p>
      )}
      {a.status === 'failed' && <p className="text-[13px] text-sh-text">{a.failureReason ?? "The analysis didn't finish."}</p>}
      {a.status === 'succeeded' && (a.acknowledgedAt ? <Result a={a} /> : <Notice a={a} onChanged={onChanged} />)}
    </article>
  )
}

/** Before anyone acknowledged it: the notice only, and the values stay hidden (D133 rule 1). */
function Notice({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const acknowledge = async () => {
    setBusy(true)
    setFailed(false)
    try {
      onChanged(await acknowledgeStudyAnalysis(a.id))
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div role="note" className="flex flex-col gap-[8px] rounded-[12px] border border-sh-warn bg-sh-warn-bg px-[12px] py-[10px]">
      <p className="flex items-start gap-[8px] text-[13px]/[1.5]">
        <TriangleAlert size={15} className="mt-[2px] shrink-0 text-sh-warn-fg" aria-hidden="true" />
        <span>
          <span className="font-semibold">{a.researchUseNotice ?? NOTICE}</span> The result stays hidden until a clinician acknowledges this. It is never written to the chart, a note or
          an order.
        </span>
      </p>
      {mayRunAnalyses() ? (
        <Pill size="sm" variant="primary" className="self-start" disabled={busy} onClick={() => void acknowledge()}>
          {busy ? 'Saving…' : 'I understand: show the result'}
        </Pill>
      ) : (
        <p className="text-[12px] text-sh-text-2">A doctor acknowledges it first; then the result shows here.</p>
      )}
      {failed && (
        <p role="alert" className="text-[12px] text-sh-text">
          The acknowledgement could not be saved. Try again.
        </p>
      )}
    </div>
  )
}

/** The findings card exactly as the server's template wrote it, with its provenance. */
function Result({ a }: { a: ImagingAnalysis }) {
  const card = a.findingsCard
  return (
    <div className="flex flex-col gap-[8px]">
      <p className="text-[12px] font-semibold text-sh-warn-fg">{a.researchUseNotice ?? NOTICE}</p>
      {card ? (
        <>
          <p className="text-[14px] font-semibold">{card.title}</p>
          <ul className="flex flex-col gap-[2px]">
            {card.lines.map((l) => (
              <li key={l.measure} className="tabular-nums">
                {l.text}
              </li>
            ))}
            {card.largeVesselOcclusion === 'not-assessed' && <li>Large vessel occlusion: not assessed</li>}
          </ul>
          {card.limits.length > 0 && (
            <div>
              <p className="text-[12px] font-semibold text-sh-text-2">What it may miss</p>
              <ul className="list-disc pl-[18px] text-[12px]/[1.5] text-sh-text-2">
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
        <p className="text-[13px] text-sh-text-2">This result has no findings card.</p>
      )}
      {a.overlaySeriesUid && <p className="text-[12px] text-sh-text-2">Its outline is in the image viewer, listed with the series as research use only.</p>}
      <p className="text-[12px] tabular-nums text-sh-text-2">
        {a.model ? `${a.model.name} ${a.model.version} (${a.model.license})` : 'Model not recorded'}
        {a.runtimeSeconds !== undefined && ` · ran ${runtimeText(a.runtimeSeconds)}`}
        {a.acknowledgedAt && ` · acknowledged ${formatClinicDateTime(a.acknowledgedAt)}${a.acknowledgedBy ? ` by ${a.acknowledgedBy.displayName}` : ''}`}
      </p>
    </div>
  )
}
