/**
 * SHRI_HEALTH: a scan's slices from our own API (D132), drawn on a canvas: a slider through the
 * slices, window presets, and the AI's outline on or off. View only; nothing is kept or written.
 * The picture always belongs to the study passed in, so one scan's outline can't sit on another's.
 */

import { useEffect, useRef, useState } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import {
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
import { Skeleton } from '../ui/primitives'

const CT_WINDOWS: { key: string; label: string; window: Window }[] = [
  { key: 'brain', label: 'Brain', window: { center: 40, width: 80 } },
  { key: 'subdural', label: 'Subdural', window: { center: 75, width: 215 } },
  { key: 'bone', label: 'Bone', window: { center: 500, width: 3000 } },
]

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
  compact = false,
  onSlice,
  caution = OUTLINE_CAUTION,
}: {
  study: ScanStudy
  /** The outline's series; leave out to show the scan alone. */
  overlaySeriesUid?: string
  /** The card's still picture: one slice, no controls. */
  compact?: boolean
  /** What to check on the outline; see outlineCaution. */
  caution?: string
  onSlice?: (dataUrl: string, number: number, of: number, axial: boolean) => void
}) {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [index, setIndex] = useState<number | undefined>()
  const [preset, setPreset] = useState('brain')
  const [outlineOn, setOutlineOn] = useState(true)
  const [failedSlice, setFailedSlice] = useState(false)
  const [refused, setRefused] = useState<unknown>()
  const canvas = useRef<HTMLCanvasElement>(null)
  const frames = useRef(new Map<string, Promise<Uint8Array>>())
  const cachedFrame = (series: Series, s: Slice) => {
    const key = `${series.seriesUid}/${s.sop}/${s.frame}`
    let found = frames.current.get(key)
    if (!found) {
      found = loadFrame(study, series, s)
      frames.current.set(key, found)
      found.catch(() => frames.current.delete(key))
    }
    return found
  }

  useEffect(() => {
    let live = true
    frames.current = new Map()
    setLoad({ state: 'loading' })
    setIndex(undefined)
    setRefused(undefined)
    loadScanImages(study, compact ? undefined : overlaySeriesUid)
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
    }
  }, [study, overlaySeriesUid, compact])

  const images = load.state === 'ready' ? load.images : undefined
  const ct = study.modalities.includes('CT')

  useEffect(() => {
    if (!images || index === undefined) return
    const { image, outline } = images
    const slice = image.slices[index]
    if (!slice) return
    let live = true
    const over = outline && outlineOn ? outline.slices.find((s) => Math.abs(s.z - slice.z) < 0.5) : undefined
    Promise.all([cachedFrame(image, slice), over && outline ? cachedFrame(outline, over) : Promise.resolve(undefined)]).then(
      ([pixels, mask]) => {
        const ctx = canvas.current?.getContext('2d')
        if (!live || !canvas.current || !ctx) return
        const window = ct ? CT_WINDOWS.find((w) => w.key === preset)!.window : (image.window ?? { center: 512, width: 1024 })
        const data = ctx.createImageData(image.columns, image.rows)
        data.data.set(paint(image, pixels, window, mask))
        ctx.putImageData(data, 0, 0)
        setFailedSlice(false)
        onSlice?.(canvas.current.toDataURL('image/png'), index + 1, image.slices.length, image.axial)
      },
      (e: unknown) => {
        if (!live) return
        if (imageRefusal(e) === 'failed') setFailedSlice(true)
        else setRefused(e)
      },
    )
    return () => {
      live = false
    }
    // onSlice only reports what was drawn; drawing again for a new callback would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [images, index, preset, outlineOn, ct, study])

  if (refused !== undefined) {
    // A restricted chart: the route shows its own sealed card, as for every other read (D37).
    if (imageRefusal(refused) === 'restricted') throw refused
    return <p className="text-[13px] text-sh-text-2">Result unavailable. There are no images you can open for this scan.</p>
  }
  if (load.state === 'failed') return <p className="text-[13px] text-sh-text-2">The scan couldn't be loaded.</p>
  if (!images || index === undefined) return <Skeleton className={compact ? 'h-[300px] w-full rounded-[16px] sm:h-[360px]' : 'h-[420px] w-full rounded-[16px]'} />

  const { image, outline } = images
  const width = image.columns * image.spacing[1]
  const height = image.rows * image.spacing[0]
  return (
    <div className="flex min-w-0 flex-col gap-[10px]">
      <div className={`relative flex items-center justify-center overflow-hidden rounded-[16px] bg-black ${compact ? 'h-[300px] sm:h-[360px]' : 'h-[60vh] min-h-[320px]'}`}>
        <canvas
          ref={canvas}
          width={image.columns}
          height={image.rows}
          role="img"
          aria-label={`Slice ${index + 1} of ${image.slices.length}`}
          className="max-h-full max-w-full"
          style={{ aspectRatio: `${width} / ${height}`, height: '100%', width: 'auto', objectFit: 'contain' }}
        />
        {!compact && image.axial && (
          <>
            <span aria-hidden="true" className="absolute left-[10px] top-1/2 text-[13px] font-semibold text-white/80">R</span>
            <span aria-hidden="true" className="absolute right-[10px] top-1/2 text-[13px] font-semibold text-white/80">L</span>
          </>
        )}
      </div>
      {failedSlice && <p role="alert" className="text-[13px] text-sh-text">This slice couldn't be loaded.</p>}
      {!compact && (
        <>
          <label className="flex items-center gap-[10px] text-[13px] tabular-nums text-sh-text-2">
            <span className="shrink-0">
              Slice {index + 1} of {image.slices.length}
            </span>
            <input
              type="range"
              min={1}
              max={image.slices.length}
              value={index + 1}
              onChange={(e) => setIndex(Number(e.target.value) - 1)}
              className="min-w-0 flex-1 accent-[var(--accent)]"
            />
          </label>
          <div className="flex flex-wrap items-center gap-[12px]">
            {ct && (
              <Segmented
                label="Window"
                value={preset}
                onChange={setPreset}
                options={CT_WINDOWS.map((w) => ({ key: w.key, label: w.label }))}
              />
            )}
            {outline && (
              <label className="flex items-center gap-[8px] text-[14px] text-sh-text">
                <input type="checkbox" checked={outlineOn} onChange={(e) => setOutlineOn(e.target.checked)} className="size-[16px] accent-[var(--accent)]" />
                Show the AI outline
              </label>
            )}
          </div>
          {outline && outlineOn && <p className="text-[13px] text-sh-text-2">{caution}</p>}
        </>
      )}
    </div>
  )
}
