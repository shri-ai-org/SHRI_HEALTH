import { describe, expect, it, vi } from 'vitest'

import { lengthAndWidth, measure, measureOutline, type OutlineMeasures } from './outlineMeasures'
import { framesPixels, type ScanImages, type Series, type Slice } from './scanAi'

// Made-up shapes of known size on a small scan; no image file.
const ROWS = 60
const COLUMNS = 80
const slice = (i: number): Slice => ({ sop: `s${i}`, frame: 1, z: 100 - i * 2 })
const series = (over: Partial<Series> = {}): Series => ({ seriesUid: 'ct', rows: ROWS, columns: COLUMNS, spacing: [1, 1], bits: 16, signed: true, slope: 1, intercept: -1000, axial: true, hounsfield: true, slices: Array.from({ length: 20 }, (_, i) => slice(i)), ...over })
const mask = (on: (r: number, c: number) => boolean) => Uint8Array.from({ length: ROWS * COLUMNS }, (_, i) => (on(Math.floor(i / COLUMNS), i % COLUMNS) ? 1 : 0))
const box = (r0: number, r1: number, c0: number, c1: number) => (r: number, c: number) => r >= r0 && r <= r1 && c >= c0 && c <= c1

describe('measure', () => {
  it('measures the largest area, counts the others and keeps specks apart', () => {
    const big = box(10, 40, 5, 25)
    const small = box(20, 27, 60, 67)
    const marked = [
      { at: 4, mask: mask(big) },
      { at: 5, mask: mask((r, c) => big(r, c) || small(r, c)) },
      { at: 6, mask: mask((r, c) => box(15, 30, 5, 25)(r, c) || (r === 50 && c === 70)) },
    ]
    const { measures: m } = measure(series(), marked)!
    // 1 × 1 × 2 mm pixels: 31 × 21 twice, then 16 × 21.
    expect(m.largestMl).toBeCloseTo((651 * 2 + 336) * 0.002)
    expect(m.volumeMl).toBeCloseTo((651 * 2 + 336 + 64 + 1) * 0.002)
    expect(m).toMatchObject({ areas: 2, specks: 1, slices: 3, of: 20, largestSlice: 4 })
    // The longest line runs corner to corner (30 by 20 pixels); three slices of 2 mm.
    expect(m.sizeCm![0]).toBeCloseTo(Math.hypot(30, 20) / 10)
    expect(m.sizeCm![2]).toBeCloseTo(0.6)
  })

  it('joins slices only when they are next to each other, and pixels only by a side', () => {
    const a = mask(box(10, 20, 10, 20))
    expect(measure(series(), [{ at: 3, mask: a }, { at: 5, mask: a }])!.measures.areas).toBe(2)
    expect(measure(series(), [{ at: 3, mask: a }, { at: 4, mask: a }])!.measures.areas).toBe(1)
    const corners = mask((r, c) => box(10, 20, 10, 20)(r, c) || box(21, 31, 21, 31)(r, c))
    expect(measure(series(), [{ at: 3, mask: corners }])!.measures.areas).toBe(2)
    expect(measure(series(), [{ at: 3, mask: mask(() => false) }])).toBeUndefined()
  })

  it('measures a rectangle’s longest line and the width across it, and nothing on a few pixels', () => {
    const points = Array.from({ length: 41 * 11 }, (_, i): [number, number] => [Math.floor(i / 11), i % 11])
    const [length, width] = lengthAndWidth(points)!
    expect(length).toBeCloseTo(Math.hypot(40, 10))
    expect(width).toBeCloseTo((2 * 40 * 10) / Math.hypot(40, 10))
    expect(lengthAndWidth(points.slice(0, 19))).toBeUndefined()
  })
})

describe('measureOutline', () => {
  const outline = series({ seriesUid: 'ai', bits: 8, hounsfield: undefined, slices: Array.from({ length: 20 }, (_, i) => ({ sop: 'one', frame: i + 1, z: 100 - i * 2 })) })
  // The head fills columns 20 to 59; the outline is 60 HU on its left, in a head of 30 HU.
  const inside = box(20, 35, 24, 35)
  const ct = () => new Uint8Array(Int16Array.from({ length: ROWS * COLUMNS }, (_, i) => (inside(Math.floor(i / COLUMNS), i % COLUMNS) ? 1060 : i % COLUMNS >= 20 && i % COLUMNS < 60 ? 1030 : 0)).buffer)
  const read = () => ({ many: vi.fn(async (_: Series, s: Slice[]) => s.map((x) => mask((r, c) => x.frame >= 8 && x.frame <= 12 && inside(r, c)))), one: vi.fn(async () => ct()) })

  it('reads the outline in one request, then only the CT it covers, and reports twice', async () => {
    const r = read()
    const told: OutlineMeasures[] = []
    await measureOutline({ image: series(), outline, choices: [] } as ScanImages, r, (m) => told.push(m), true)
    expect(r.many).toHaveBeenCalledTimes(1)
    // The largest slice for the head's middle, then the outline's five.
    expect(r.one).toHaveBeenCalledTimes(6)
    expect(told).toHaveLength(2)
    expect(told[0]!.densityHu).toBeUndefined()
    expect(told[1]).toMatchObject({ areas: 1, slices: 5, largestSlice: 7, side: 'right', rightShare: 1, densityHu: 60 })
  })

  it('reads nothing at all when the outline is too large for the page', async () => {
    const r = read()
    const big = { rows: 1300, columns: 1300 }
    await expect(measureOutline({ image: series(big), outline: { ...outline, ...big }, choices: [] } as ScanImages, r, () => undefined, true)).rejects.toThrow('too large')
    expect(r.many).not.toHaveBeenCalled()
  })

  it('gives no density unless the scan is in Hounsfield units, and nothing for an outline of another shape', async () => {
    const told: OutlineMeasures[] = []
    await measureOutline({ image: series({ hounsfield: undefined }), outline, choices: [] } as ScanImages, read(), (m) => told.push(m), true)
    expect(told).toHaveLength(1)
    await expect(measureOutline({ image: series(), outline: { ...outline, rows: 30 }, choices: [] } as ScanImages, read(), () => undefined, true)).rejects.toThrow()
    await expect(measureOutline({ image: series({ slices: [slice(0)] }), outline, choices: [] } as ScanImages, read(), () => undefined, true)).rejects.toThrow()
  })

  it('takes several pictures from one answer, whatever bytes they hold, and refuses a short one', () => {
    const head = [...new TextEncoder().encode('--b\r\nContent-Type: application/octet-stream\r\n\r\n')]
    const one = [13, 10, 13, 10]
    const two = [1, 2, 3, 4]
    const body = Uint8Array.from([...head, ...one, 13, 10, ...head, ...two, 13, 10, ...new TextEncoder().encode('--b--')])
    expect(framesPixels(body, 4, 2).map((p) => [...p])).toEqual([one, two])
    expect(() => framesPixels(body, 4, 3)).toThrow()
  })
})
