// SHRI_HEALTH: what an AI outline measures, worked out here from the outline and the CT the page reads
// (no model runs and nothing is sent anywhere). Sizes as given for the radiology report's own measurement:
// on the largest connected area, the slice where length × width is greatest, length being the longest
// line across it and width the widest across that line, both between pixel centres; height is every slice
// the area is on. Checked against that method in the tests.

import { headMiddle, sidesOf } from './outlineSide'
import type { OutlineSide } from './pathway'
import { forSlice, type ScanImages, type Series, type Slice } from './scanAi'

/** An area under this is a speck: in the volume, not in the number of areas or slices. */
export const SPECK_ML = 0.1
/** The outline must add up to the stored result's volume, or nothing measured from it is shown. */
const AGREE_ML = 0.5
const AGREE_SHARE = 0.03
/** Fewer pixels than this on a slice give no size. */
const ENOUGH = 20
/** More pixels than this are left alone, so a very long scan can't freeze the page or fill its memory. */
const MOST_VOXELS = 32_000_000

export interface OutlineMeasures {
  volumeMl: number
  /** Separate areas of `SPECK_ML` or more; the smaller ones are `specks`. */
  areas: number
  specks: number
  largestMl: number
  /** Length, width and height of the largest area, in cm; absent when it is too small to measure. */
  sizeCm?: [number, number, number]
  /** Slices with an area on them, and how many the scan has. */
  slices: number
  of: number
  /** The scan's slice (from 0) where the largest area covers most. */
  largestSlice: number
  /** Where the whole outline lies, and the part of it on the patient's right, 0 to 1; absent when that can't be told. */
  side?: OutlineSide
  rightShare?: number
  /** Mean of the CT's own values inside the largest area, in Hounsfield units. */
  densityHu?: number
}

/** One outlined slice: where it is in the scan and which pixels are marked. */
export interface Marked {
  /** The scan's slice, from 0, head first. */
  at: number
  mask: Uint8Array
}

const gapOf = (image: Series) => {
  const gaps = image.slices.slice(1).map((s, i) => Math.abs(image.slices[i]!.z - s.z)).sort((a, b) => a - b)
  return gaps[Math.floor(gaps.length / 2)] ?? 0
}

/** The hull's corners of a set of points (Andrew's monotone chain). */
function hull(points: [number, number][]): [number, number][] {
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const turn = (o: number[], a: number[], b: number[]) => (a[0]! - o[0]!) * (b[1]! - o[1]!) - (a[1]! - o[1]!) * (b[0]! - o[0]!)
  const half = (from: [number, number][]) => {
    const out: [number, number][] = []
    for (const q of from) {
      while (out.length > 1 && turn(out.at(-2)!, out.at(-1)!, q) <= 0) out.pop()
      out.push(q)
    }
    return out.slice(0, -1)
  }
  return [...half(p), ...half([...p].reverse())]
}

/** Longest line across the points and the width across that line, in mm. */
export function lengthAndWidth(points: [number, number][]): [number, number] | undefined {
  if (points.length < ENOUGH) return undefined
  const h = hull(points)
  let length = 0
  let along: [number, number] = [1, 0]
  for (let i = 0; i < h.length; i++) {
    for (let j = i + 1; j < h.length; j++) {
      const d: [number, number] = [h[j]![0] - h[i]![0], h[j]![1] - h[i]![1]]
      const l = Math.hypot(...d)
      if (l > length) [length, along] = [l, [d[0] / l, d[1] / l]]
    }
  }
  if (length === 0) return undefined
  const across = h.map((q) => q[1] * along[0] - q[0] * along[1])
  return [length, Math.max(...across) - Math.min(...across)]
}

/** The marked slices measured: areas that touch by a side belong together. */
export function measure(image: Series, marked: readonly Marked[]): { measures: OutlineMeasures; largest: Marked[] } | undefined {
  const { rows, columns, spacing } = image
  const size = rows * columns
  const thick = gapOf(image)
  const on = marked.filter((m) => m.mask.some((v) => v > 0)).sort((a, b) => a.at - b.at)
  if (on.length === 0 || thick <= 0 || on.length * size > MOST_VOXELS) return undefined
  const ml = (spacing[0] * spacing[1] * thick) / 1000
  const labels = on.map(() => new Int32Array(size))
  const counts: number[] = [0]
  const todo: number[] = []
  for (let s = 0; s < on.length; s++) {
    for (let i = 0; i < size; i++) {
      if (!on[s]!.mask[i] || labels[s]![i]) continue
      const label = counts.length
      let n = 0
      const take = (sl: number, px: number) => {
        if (!on[sl]!.mask[px] || labels[sl]![px]) return
        labels[sl]![px] = label
        n++
        todo.push(sl * size + px)
      }
      take(s, i)
      while (todo.length > 0) {
        const v = todo.pop()!
        const px = v % size
        const sl = (v - px) / size
        const c = px % columns
        if (c > 0) take(sl, px - 1)
        if (c < columns - 1) take(sl, px + 1)
        if (px >= columns) take(sl, px - columns)
        if (px < size - columns) take(sl, px + columns)
        // Only slices next to each other in the scan touch.
        if (sl > 0 && on[sl]!.at - on[sl - 1]!.at === 1) take(sl - 1, px)
        if (sl < on.length - 1 && on[sl + 1]!.at - on[sl]!.at === 1) take(sl + 1, px)
      }
      counts.push(n)
    }
  }
  const big = counts.reduce((best, n, i) => (n > counts[best]! ? i : best), 0)
  // At least one area counts, however small the whole outline is.
  const kept = new Set(counts.flatMap((n, i) => (i > 0 && (n * ml >= SPECK_ML || i === big) ? [i] : [])))
  let slices = 0
  let widest: [number, number] | undefined
  let most = 0
  let largestSlice = on[0]!.at
  const largest: Marked[] = []
  labels.forEach((l, s) => {
    const points: [number, number][] = []
    const mask = new Uint8Array(size)
    let any = false
    for (let i = 0; i < size; i++) {
      if (!l[i]) continue
      any ||= kept.has(l[i]!)
      if (l[i] !== big) continue
      mask[i] = 1
      points.push([Math.floor(i / columns) * spacing[0], (i % columns) * spacing[1]])
    }
    if (any) slices++
    if (points.length === 0) return
    largest.push({ at: on[s]!.at, mask })
    if (points.length > most) [most, largestSlice] = [points.length, on[s]!.at]
    const found = lengthAndWidth(points)
    if (found && (!widest || found[0] * found[1] > widest[0] * widest[1])) widest = found
  })
  const height = (largest.at(-1)!.at - largest[0]!.at + 1) * thick
  return {
    measures: {
      volumeMl: counts.reduce((a, b) => a + b, 0) * ml,
      areas: kept.size,
      specks: counts.length - 1 - kept.size,
      largestMl: counts[big]! * ml,
      ...(widest ? { sizeCm: [widest[0] / 10, widest[1] / 10, height / 10] } : {}),
      slices,
      of: image.slices.length,
      largestSlice,
    },
    largest,
  }
}

/** The outline adds up to the volume the result holds. */
export const agrees = (measured: number, stored: number) => Math.abs(measured - stored) <= Math.max(AGREE_ML, stored * AGREE_SHARE)

export interface Readers {
  /** Several pictures of one stored instance in one answer. */
  many: (series: Series, slices: Slice[]) => Promise<Uint8Array[]>
  one: (series: Series, slice: Slice) => Promise<Uint8Array>
}

/** The API takes at most this many pictures in one request. */
const AT_ONCE = 100
/** CT slices read side by side: few, so that stepping through the scan stays quick. */
const BESIDE = 3

/**
 * Reads the whole outline and measures it, then the CT inside the largest area for its density. Reports
 * twice: as soon as the outline is measured, and again with the density. Never reports a part of it.
 */
export async function measureOutline(images: ScanImages, read: Readers, report: (m: OutlineMeasures) => void, withDensity: boolean): Promise<void> {
  const { image, outline } = images
  if (!outline || outline.rows !== image.rows || outline.columns !== image.columns || image.slices.some((s) => s.shape)) throw new Error('The outline does not lie on this scan')
  const places = outline.slices.flatMap((s) => {
    const at = image.slices.findIndex((i) => Math.abs(i.z - s.z) < 0.5)
    return at < 0 ? [] : [{ s, at }]
  })
  if (places.length !== outline.slices.length) throw new Error('The outline does not lie on this scan')
  // Checked before anything is read, so a scan that is too long costs no download.
  if (places.length * image.rows * image.columns > MOST_VOXELS) throw new Error('The outline is too large to measure here')
  const marked: Marked[] = []
  for (const sop of new Set(places.map((p) => p.s.sop))) {
    const mine = places.filter((p) => p.s.sop === sop)
    for (let i = 0; i < mine.length; i += AT_ONCE) {
      const part = mine.slice(i, i + AT_ONCE)
      const masks = await read.many(outline, part.map((p) => p.s))
      part.forEach((p, k) => marked.push({ at: p.at, mask: masks[k]! }))
    }
  }
  const found = measure(image, marked)
  if (!found) throw new Error('Nothing is outlined')
  const { measures } = found
  if (image.axial) {
    const slice = image.slices[measures.largestSlice]!
    const head = headMiddle(forSlice(image, slice), await read.one(image, slice))
    if (head) Object.assign(measures, sidesOf(marked.map((m) => m.mask), image.columns, head))
  }
  report(measures)
  if (!withDensity || !image.hounsfield || image.bits !== 16) return
  let sum = 0
  let n = 0
  const left = [...found.largest]
  const work = async () => {
    for (let m = left.shift(); m; m = left.shift()) {
      const slice = image.slices[m.at]!
      const pixels = await read.one(image, slice)
      const { slope, intercept, signed } = forSlice(image, slice)
      const view = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength)
      for (let i = 0; i < m.mask.length; i++) {
        if (!m.mask[i]) continue
        sum += (signed ? view.getInt16(i * 2, true) : view.getUint16(i * 2, true)) * slope + intercept
        n++
      }
    }
  }
  await Promise.all(Array.from({ length: BESIDE }, work))
  report({ ...measures, densityHu: sum / n })
}
