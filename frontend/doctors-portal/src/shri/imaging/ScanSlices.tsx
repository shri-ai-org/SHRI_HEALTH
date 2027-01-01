/**
 * SHRI_HEALTH: a scan's slices from our own API (D132), drawn on a canvas: every slice by wheel, keys,
 * slider or finger (Stage), window presets, and the AI's outline on or off. View only; nothing is
 * kept or written. The picture always belongs to the study passed in, so one scan's outline can't sit
 * on another's. Slices are read as they are needed, with ten read ahead on either side.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import {
  forSlice,
  fullWindow,
  imageRefusal,
  loadFrame,
  loadFrames,
  largestOutlineSlice,
  loadScanImages,
  paint,
  type ScanImages,
  type Series,
  type Slice,
  type ScanStudy,
  type Window,
} from '../../../shri-health/scanAi'
import { measureOutline, type OutlineMeasures } from '../../../shri-health/outlineMeasures'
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

/** Outlines already measured on this page, so coming back to a scan doesn't read them again. */
const measuredBefore = new Map<string, OutlineMeasures>()

type Load = { state: 'loading' } | { state: 'failed' } | { state: 'ready'; images: ScanImages }

export function ScanSlices({
  study,
  overlaySeriesUid,
  about = '',
  onSlice,
  onMeasured,
  jump,
  height,
}: {
  study: ScanStudy
  /** The outline's series; leave out to show the scan alone. */
  overlaySeriesUid?: string
  /** What was scanned, in the report's words; it picks a CT's windows. */
  about?: string
  onSlice?: (dataUrl: string, number: number, of: number, axial: boolean) => void
  /** The outline measured, once all of it is read; `failed` when it can't be. */
  onMeasured?: (m: OutlineMeasures | 'failed') => void
  /** Go to this slice (from 0) of the scan the outline is on; a new object each time it is asked for. */
  jump?: { slice: number }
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
    const measureOnce = async (opened: Slice, images: ScanImages) => {
      const uid = images.outline!.seriesUid
      const before = measuredBefore.get(uid)
      if (before) return onMeasured?.(before)
      let told = false
      try {
        // The picture on screen comes first; the outline is read behind it.
        await cachedFrame(images.image, opened)
        await measureOutline(
          images,
          { many: (series, slices) => loadFrames(study, series, slices, mine.signal), one: (series, slice) => loadFrame(study, series, slice, mine.signal) },
          (m) => {
            if (!live) return
            told = true
            if (m.densityHu !== undefined || !images.image.hounsfield) measuredBefore.set(uid, m)
            onMeasured?.(m)
          },
          images.image.hounsfield === true,
        )
      } catch {
        // The density alone may fail: the outline's own measures stay.
        if (live && !told) onMeasured?.('failed')
      }
    }
    loadScanImages(study, overlaySeriesUid, seriesUid, mine.signal)
      .then(async (images) => {
        // With the outline shown, open on the slice where it is largest; without it, in the middle.
        const open = await largestOutlineSlice(images.image, images.outline, (series, slice) => cachedFrame(series, slice))
        if (!live) return
        setIndex(open)
        setLoad({ state: 'ready', images })
        if (images.outline && onMeasured) void measureOnce(images.image.slices[open]!, images)
      })
      .catch((e: unknown) => {
        if (!live) return
        if (overlaySeriesUid) onMeasured?.('failed')
        if (imageRefusal(e) === 'failed') setLoad({ state: 'failed' })
        else setRefused(e)
      })
    return () => {
      live = false
      mine.abort()
    }
    // onMeasured only reports what was read; reading again for a new callback would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [study, overlaySeriesUid, seriesUid, attempt])

  const images = load.state === 'ready' ? load.images : undefined
  const place = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!jump || !images) return
    // The outline lies on the main series: back to it, where it opens on the same largest slice.
    if (images.image.seriesUid !== images.choices[0]!.uid) setSeriesUid(undefined)
    else setIndex(Math.min(images.image.slices.length - 1, jump.slice))
    place.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
    // Only when asked: a scan that loads later opens on its own slice.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jump])

  useEffect(() => {
    if (!images) return
    const { image, outline } = images
    const slice = image.slices[index]
    if (!slice) return
    let live = true
    const picture = forSlice(image, slice)
    const over = outline && outlineOn ? outline.slices.find((s) => Math.abs(s.z - slice.z) < 0.5) : undefined
    Promise.all([cachedFrame(image, slice), over && outline ? cachedFrame(outline, over) : Promise.resolve(undefined)]).then(
      ([pixels, mask]) => {
        const ctx = canvas.current?.getContext('2d')
        if (!live || !canvas.current || !ctx) return
        // A picture with no window of its own keeps the one its first slice gave, so brightness doesn't jump.
        if (own.current?.series !== image.seriesUid) own.current = { series: image.seriesUid, window: image.window ?? fullWindow(picture, pixels) }
        const window = ct ? (presets.find((w) => w.key === preset) ?? presets[0]!).window : own.current.window
        const data = ctx.createImageData(picture.columns, picture.rows)
        data.data.set(paint(picture, pixels, window, mask))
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
        canvas.current?.getContext('2d')?.clearRect(0, 0, picture.columns, picture.rows)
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
  const shown = image.slices[index]
  const picture = shown ? forSlice(image, shown) : image
  const width = picture.columns * picture.spacing[1]
  const tall = picture.rows * picture.spacing[0]
  return (
    <div ref={place}>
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
        </>
      }
    >
      <canvas
        ref={canvas}
        width={picture.columns}
        height={picture.rows}
        role="img"
        aria-label={`Slice ${index + 1} of ${image.slices.length}`}
        aria-busy={drawn !== index}
        className="max-h-full max-w-full"
        style={{ aspectRatio: `${width} / ${tall}`, height: '100%', width: 'auto', objectFit: 'contain' }}
      />
    </Stage>
    </div>
  )
}
