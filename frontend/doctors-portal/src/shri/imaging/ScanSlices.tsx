/**
 * SHRI_HEALTH: a scan's slices from our own API (D132), drawn on a canvas: every slice by wheel, keys,
 * slider or finger (Stage), window presets, and the AI's outline on or off. View only; nothing is
 * kept or written. The picture always belongs to the study passed in, so one scan's outline can't sit
 * on another's. Slices are read as they are needed, with ten read ahead on either side.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import {
  fullWindow,
  imageRefusal,
  loadFrame,
  largestOutlineSlice,
  loadScanImages,
  paint,
  type ScanImages,
  type Series,
  type Slice,
  type ScanStudy,
  type Window,
} from '../../../shri-health/scanAi'
import { Segmented } from '../ui/Segmented'
import { PictureFailed, PictureLoading, Retry, useStalled } from './LoadState'
import { Stage } from './Stage'

interface Preset {
  key: string
  label: string
  window: Window
}
const BONE: Preset = { key: 'bone', label: 'Bone', window: { center: 500, width: 3000 } }
const HEAD: Preset[] = [
  { key: 'brain', label: 'Brain', window: { center: 40, width: 80 } },
  { key: 'subdural', label: 'Subdural', window: { center: 75, width: 215 } },
  BONE,
]
const SOFT: Preset = { key: 'soft', label: 'Soft tissue', window: { center: 40, width: 400 } }
const LUNG: Preset = { key: 'lung', label: 'Lung', window: { center: -600, width: 1500 } }

/** The windows a CT is read in, from what was scanned. The first one opens. */
export function ctWindows(about: string): Preset[] {
  if (/\b(chest|thorax|lungs?)\b/i.test(about)) return [LUNG, SOFT, BONE]
  if (/\b(abdomen|pelvis|spine|neck)\b/i.test(about)) return [SOFT, LUNG, BONE]
  return HEAD
}

/** Slices read ahead on either side of the one on screen. */
const AHEAD = 10
/** Slices kept, so a long scan doesn't fill the browser's memory. */
const KEEP = 240

export const OUTLINE_CAUTION = "The AI outline can include small areas that aren't the finding and miss some that are: check it against the scan."

/**
 * What we saw on one stored result: the seeded, precomputed bleed result of one scan, known by the
 * scan and its volume. A new run of the same scan never gets it. Belongs with the result once it has
 * a field for it.
 */
const RESULT_CAUTIONS = [
  {
    // Lorraine Harrington's 2021 head CT: 32.5 mL of the 37.55 mL is one clot, the rest small separate spots.
    studyUid: '2.25.94754453985907733050745137262999769556',
    bleedVolumeMl: 37.55,
    text: 'In this result, about 5 of the 37.5 mL are small separate spots away from the main clot. The ones at the front look like normal brain, not blood.',
  },
]

export function outlineCaution(studyUid: string, result?: Pick<ImagingAnalysis, 'precomputed' | 'findings'>): string {
  const seen = result?.precomputed
    ? RESULT_CAUTIONS.find((c) => c.studyUid === studyUid && c.bleedVolumeMl === result.findings?.bleedVolumeMl)
    : undefined
  return seen ? `${seen.text} ${OUTLINE_CAUTION}` : OUTLINE_CAUTION
}

type Load = { state: 'loading' } | { state: 'failed' } | { state: 'ready'; images: ScanImages }

export function ScanSlices({
  study,
  overlaySeriesUid,
  about = '',
  onSlice,
  caution = OUTLINE_CAUTION,
  height,
}: {
  study: ScanStudy
  /** The outline's series; leave out to show the scan alone. */
  overlaySeriesUid?: string
  /** What was scanned, in the report's words; it picks a CT's windows. */
  about?: string
  /** What to check on the outline; see outlineCaution. */
  caution?: string
  onSlice?: (dataUrl: string, number: number, of: number, axial: boolean) => void
  height?: string
}) {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [seriesUid, setSeriesUid] = useState<string | undefined>()
  const [index, setIndex] = useState(0)
  /** The slice whose picture is on screen; until it matches `index` the frame says it is loading. */
  const [drawn, setDrawn] = useState<number | undefined>()
  const ct = study.modalities.includes('CT')
  const presets = ctWindows(`${about} ${study.description ?? ''}`)
  const [preset, setPreset] = useState<string | undefined>()
  const [outlineOn, setOutlineOn] = useState(true)
  const [failedSlice, setFailedSlice] = useState(false)
  const [refused, setRefused] = useState<unknown>()
  /** One more for each Retry: the whole scan, or only the slice on screen. */
  const [attempt, setAttempt] = useState(0)
  const [sliceAttempt, setSliceAttempt] = useState(0)
  /** Ends every read still under way when the page is left or the scan changes, so they never slow the next one. */
  const reads = useRef(new AbortController())
  const canvas = useRef<HTMLCanvasElement>(null)
  const frames = useRef(new Map<string, Promise<Uint8Array>>())
  const own = useRef<{ series: string; window: Window } | undefined>(undefined)
  const move = useCallback((next: (i: number) => number) => setIndex(next), [])
  const cachedFrame = (series: Series, s: Slice) => {
    const key = `${series.seriesUid}/${s.sop}/${s.frame}`
    let found = frames.current.get(key)
    if (found) frames.current.delete(key)
    else {
      const mine = frames.current
      found = loadFrame(study, series, s, reads.current.signal)
      found.catch(() => mine.delete(key))
    }
    // Last used goes last, so the oldest leaves first.
    frames.current.set(key, found)
    if (frames.current.size > KEEP) frames.current.delete(frames.current.keys().next().value!)
    return found
  }

  useEffect(() => {
    let live = true
    frames.current = new Map()
    const mine = new AbortController()
    reads.current = mine
    setLoad({ state: 'loading' })
    setDrawn(undefined)
    setRefused(undefined)
    setFailedSlice(false)
    loadScanImages(study, overlaySeriesUid, seriesUid, mine.signal)
      .then(async (images) => {
        // With the outline shown, open on the slice where it is largest; without it, in the middle.
        const open = await largestOutlineSlice(images.image, images.outline, (series, slice) => cachedFrame(series, slice))
        if (!live) return
        setIndex(open)
        setLoad({ state: 'ready', images })
      })
      .catch((e: unknown) => {
        if (!live) return
        if (imageRefusal(e) === 'failed') setLoad({ state: 'failed' })
        else setRefused(e)
      })
    return () => {
      live = false
      mine.abort()
    }
  }, [study, overlaySeriesUid, seriesUid, attempt])

  const images = load.state === 'ready' ? load.images : undefined

  useEffect(() => {
    if (!images) return
    const { image, outline } = images
    const slice = image.slices[index]
    if (!slice) return
    let live = true
    const over = outline && outlineOn ? outline.slices.find((s) => Math.abs(s.z - slice.z) < 0.5) : undefined
    Promise.all([cachedFrame(image, slice), over && outline ? cachedFrame(outline, over) : Promise.resolve(undefined)]).then(
      ([pixels, mask]) => {
        const ctx = canvas.current?.getContext('2d')
        if (!live || !canvas.current || !ctx) return
        // A picture with no window of its own keeps the one its first slice gave, so brightness doesn't jump.
        if (own.current?.series !== image.seriesUid) own.current = { series: image.seriesUid, window: image.window ?? fullWindow(image, pixels) }
        const window = ct ? (presets.find((w) => w.key === preset) ?? presets[0]!).window : own.current.window
        const data = ctx.createImageData(image.columns, image.rows)
        data.data.set(paint(image, pixels, window, mask))
        ctx.putImageData(data, 0, 0)
        setFailedSlice(false)
        setDrawn(index)
        onSlice?.(canvas.current.toDataURL('image/png'), index + 1, image.slices.length, image.axial)
        // Read ahead, nearest first, once this one is on screen.
        for (let by = 1; by <= AHEAD; by++) {
          for (const n of [index + by, index - by]) {
            const near = image.slices[n]
            if (near) void cachedFrame(image, near).catch(() => undefined)
          }
        }
      },
      (e: unknown) => {
        if (!live) return
        if (imageRefusal(e) !== 'failed') return setRefused(e)
        // Never another slice's picture under this one's number.
        canvas.current?.getContext('2d')?.clearRect(0, 0, image.columns, image.rows)
        setFailedSlice(true)
      },
    )
    return () => {
      live = false
    }
    // onSlice only reports what was drawn; drawing again for a new callback would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [images, index, preset, outlineOn, ct, study, sliceAttempt])

  const sliceStalled = useStalled(images !== undefined && drawn !== index && !failedSlice, `${index}/${sliceAttempt}`)
  function retrySlice() {
    // The read that hangs is ended and forgotten, so Retry asks again.
    reads.current.abort()
    reads.current = new AbortController()
    frames.current = new Map()
    setFailedSlice(false)
    setSliceAttempt((n) => n + 1)
  }

  if (refused !== undefined) {
    // A restricted chart: the route shows its own sealed card, as for every other read (D37).
    if (imageRefusal(refused) === 'restricted') throw refused
    return <p className="text-[13px] text-sh-text-2">Result unavailable. There are no images you can open for this scan.</p>
  }
  const box = height ?? 'h-[min(70vh,640px)] min-h-[320px]'
  const retry = () => setAttempt((n) => n + 1)
  if (load.state === 'failed') return <PictureFailed what="The scan" onRetry={retry} className={box} />
  if (!images) return <PictureLoading key={attempt} what="The scan" onRetry={retry} className={box} />

  const { image, outline, choices } = images
  const width = image.columns * image.spacing[1]
  const tall = image.rows * image.spacing[0]
  return (
    <Stage
      label={`${about || study.description || 'Scan'}: slice ${index + 1} of ${image.slices.length}`}
      count={image.slices.length}
      index={index}
      onIndex={move}
      height={height}
      overlay={
        <>
          {image.axial && (
            <>
              <span aria-hidden="true" className="pointer-events-none absolute left-[10px] top-1/2 text-[13px] font-semibold text-white/80">R</span>
              <span aria-hidden="true" className="pointer-events-none absolute right-[10px] top-1/2 text-[13px] font-semibold text-white/80">L</span>
            </>
          )}
          {drawn !== index && !failedSlice && <span className="pointer-events-none absolute bottom-[8px] left-[10px] rounded-full bg-black/70 px-[8px] py-[2px] text-[12px] text-white">Loading slice {index + 1}…</span>}
        </>
      }
      controls={
        <>
          {choices.length > 1 && (
            <label className="flex min-w-0 items-center gap-[8px] text-[13px] text-sh-text-2">
              Series
              <select value={image.seriesUid} onChange={(e) => setSeriesUid(e.target.value)} className="h-[36px] min-w-0 max-w-[240px] rounded-[10px] border border-sh-line bg-sh-card px-[10px] text-[13px] text-sh-text">
                {choices.map((c) => (
                  <option key={c.uid} value={c.uid}>
                    {c.name} ({c.count})
                  </option>
                ))}
              </select>
            </label>
          )}
          {ct && <Segmented label="Window" value={(presets.find((w) => w.key === preset) ?? presets[0]!).key} onChange={setPreset} options={presets.map((w) => ({ key: w.key, label: w.label }))} />}
          {outline && (
            <label className="flex min-h-[36px] items-center gap-[8px] text-[14px] text-sh-text">
              <input type="checkbox" checked={outlineOn} onChange={(e) => setOutlineOn(e.target.checked)} className="size-[16px] accent-[var(--accent)]" />
              Show the AI outline
            </label>
          )}
        </>
      }
      note={
        <>
          {(failedSlice || sliceStalled) && (
            <p role="alert" className="flex flex-wrap items-center gap-[10px] text-[14px] text-sh-text">
              {failedSlice ? `Slice ${index + 1} couldn’t be loaded.` : `Slice ${index + 1} is taking longer than usual.`}
              <Retry onRetry={retrySlice} />
            </p>
          )}
          {outline && outlineOn && <p className="text-[13px] text-sh-text-2">{caution}</p>}
        </>
      }
    >
      <canvas
        ref={canvas}
        width={image.columns}
        height={image.rows}
        role="img"
        aria-label={`Slice ${index + 1} of ${image.slices.length}`}
        aria-busy={drawn !== index}
        className="max-h-full max-w-full"
        style={{ aspectRatio: `${width} / ${tall}`, height: '100%', width: 'auto', objectFit: 'contain' }}
      />
    </Stage>
  )
}
