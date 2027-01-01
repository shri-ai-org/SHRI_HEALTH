import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, onUnauthenticated, resetFirstCallForTests } from '../../src/api/client'
import type { ImagingAnalysis } from '../../src/api/generated/model'
import { forSlice, framePixels, imageRefusal, largestOutlineSlice, loadFrame, paint, readSeries, scanAiOn, shownAnalysis, type ScanStudy, type Series } from './scanAi'

const tag = (...Value: unknown[]) => ({ Value })
const instance = (sop: string, z: number) => ({
  '00080018': tag(sop),
  '00200032': tag(0, 0, z),
  '00200037': tag(1, 0, 0, 0, 1, 0),
  '00280010': tag(2),
  '00280011': tag(2),
  '00280030': tag(0.5, 0.5),
  '00280100': tag(16),
  '00280103': tag(1),
  '00281052': tag(-1024),
  '00281053': tag(1),
})

describe('the scan AI page', () => {
  it('is off unless the build turns it on', () => {
    expect(scanAiOn({})).toBe(false)
    expect(scanAiOn({ VITE_FEATURE_SCAN_AI: 'on' })).toBe(true)
  })

  it('orders slices head first', () => {
    const s = readSeries('1.2', [instance('a', 1), instance('b', 5), instance('c', 3)])
    expect(s.slices.map((x) => x.sop)).toEqual(['b', 'c', 'a'])
    expect(s).toMatchObject({ rows: 2, columns: 2, bits: 16, signed: true, intercept: -1024, axial: true })
  })

  it('reads one slice per frame of an outline, by position', () => {
    const frame = (z: number) => ({ '00209113': tag({ '00200032': tag(0, 0, z) }) })
    const s = readSeries('1.3', [{ '00080018': tag('o'), '00280010': tag(2), '00280011': tag(2), '00280100': tag(8), '52009230': tag(frame(1), frame(5)) }])
    expect(s.slices).toEqual([
      { sop: 'o', frame: 2, z: 5 },
      { sop: 'o', frame: 1, z: 1 },
    ])
  })

  it('takes the pixel bytes out of a multipart answer, and refuses a short one', () => {
    const body = new TextEncoder().encode('--b\r\nContent-Type: application/octet-stream\r\n\r\nABCD\r\n--b--')
    expect([...framePixels(body, 4)]).toEqual([65, 66, 67, 68])
    expect(() => framePixels(body, 400)).toThrow()
  })

  it('paints greys in the window and marks only the outlined pixels', () => {
    const series = { rows: 1, columns: 2, bits: 16, signed: true, slope: 1, intercept: 0 } as Series
    const pixels = new Uint8Array(new Int16Array([40, 40]).buffer)
    const out = paint(series, pixels, { center: 40, width: 80 }, new Uint8Array([0, 255]))
    expect(out[0]).toBe(out[1])
    expect(out[4]).toBeGreaterThan(out[5]!)
  })

  it('shows the newest finished analysis, or else the newest', () => {
    const a = (id: string, status: string) => ({ id, status }) as ImagingAnalysis
    expect(shownAnalysis([a('2', 'failed'), a('1', 'succeeded')])?.id).toBe('1')
    expect(shownAnalysis([a('2', 'failed')])?.id).toBe('2')
    expect(shownAnalysis([])).toBeUndefined()
  })

  it('opens on the slice with the largest outline, in the middle without one', async () => {
    const image = readSeries('1.2', [instance('a', 1), instance('b', 2), instance('c', 3), instance('d', 4), instance('e', 5)])
    const outline = readSeries('1.3', [instance('p', 2), instance('q', 4)])
    const masks: Record<string, Uint8Array> = { p: Uint8Array.of(1, 1, 1, 0), q: Uint8Array.of(1, 0, 0, 0) }
    const load = async (_: Series, s: { sop: string }) => masks[s.sop]!
    expect(await largestOutlineSlice(image, outline, load)).toBe(3) // head first: z 5,4,3,2,1
    expect(await largestOutlineSlice(image, undefined, load)).toBe(2)
    expect(await largestOutlineSlice(image, outline, () => Promise.reject(new Error('no')))).toBe(3) // the outline's own middle
  })
})

describe('the slice a scan with an outline opens on', () => {
  const frames = (n: number) => Array.from({ length: n }, (_, i) => ({ sop: String(i), frame: 1, z: n - i }))
  const series = (n: number) => ({ slices: frames(n) }) as unknown as Series
  /** An outline of `n` slices, largest at `peak`. */
  const mask = (peak: number) => vi.fn((_: Series, s: { sop: string }) => Promise.resolve(new Uint8Array(200).fill(1, 0, Math.max(1, 150 - 2 * Math.abs(Number(s.sop) - peak)))))

  it.each([[80, 57], [80, 3], [80, 79], [166, 90], [9, 4], [1, 0]])('of %i outline images, finds the largest near %i without reading them all', async (n, peak) => {
    const load = mask(peak)
    const found = await largestOutlineSlice(series(n), series(n), load)
    expect(Math.abs(found - peak)).toBeLessThanOrEqual(3)
    expect(load.mock.calls.length).toBeLessThanOrEqual(16)
  })

  it('does not wait for images that never come', async () => {
    expect(await largestOutlineSlice(series(80), series(80), () => new Promise(() => {}), 5)).toBe(40)
  })
})

describe('one image of a scan', () => {
  const study = { id: 'study-1', studyInstanceUid: '1.2' } as ScanStudy
  const series = readSeries('1.2.1', [instance('1.2.1.1', 1)])
  const answer = (res: Response) => vi.stubGlobal('fetch', vi.fn(async () => res))
  const refusal = (status: number, code: string) =>
    new Response(JSON.stringify({ type: 'about:blank', title: code, status, code }), {
      status,
      headers: { 'Content-Type': 'application/problem+json' },
    })
  const read = () => loadFrame(study, series, series.slices[0]!)

  afterEach(() => {
    vi.unstubAllGlobals()
    resetFirstCallForTests()
  })

  it('reads the pixels through the shared client', async () => {
    const head = new TextEncoder().encode('--b\r\nContent-Type: application/octet-stream\r\n\r\n')
    answer(new Response(Uint8Array.of(...head, 1, 2, 3, 4, 5, 6, 7, 8), { headers: { 'Content-Type': 'multipart/related; boundary=b' } }))
    expect([...(await read())]).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
  })

  // Carol Hendricks's mammogram (31 Dec): two views of different widths in one series.
  it.each([['narrower', 1], ['wider', 3]])('reads a view %s than the first at its own size', async (_, columns) => {
    const view = { ...instance('1.2.1.2', 1), '00280011': tag(columns), '00280030': tag(0.1, 0.2), '00200013': tag(2) }
    const two = readSeries('1.2.1', [{ ...instance('1.2.1.1', 1), '00200013': tag(1) }, view])
    expect(two.slices.map((s) => s.shape)).toEqual([undefined, { rows: 2, columns, spacing: [0.1, 0.2] }])
    expect(forSlice(two, two.slices[0]!)).toMatchObject({ columns: 2, spacing: [0.5, 0.5] })
    expect(forSlice(two, two.slices[1]!)).toMatchObject({ rows: 2, columns, spacing: [0.1, 0.2] })
    const head = new TextEncoder().encode('--b\r\nContent-Type: application/octet-stream\r\n\r\n')
    const bytes = Array.from({ length: 2 * columns * 2 }, (_x, i) => i + 1)
    answer(new Response(Uint8Array.of(...head, ...bytes), { headers: { 'Content-Type': 'multipart/related; boundary=b' } }))
    expect([...(await loadFrame(study, two, two.slices[1]!))]).toEqual(bytes)
  })

  it('tells the session layer when the session has ended (401)', async () => {
    const ended = vi.fn()
    const stop = onUnauthenticated(ended)
    answer(refusal(401, 'session-expired'))
    await expect(read()).rejects.toMatchObject({ status: 401, code: 'session-expired' })
    expect(ended).toHaveBeenCalledTimes(1)
    stop()
  })

  it('tells a restricted chart from a missing permission (403)', async () => {
    answer(refusal(403, 'break-glass-required'))
    const restricted = await read().catch((e: unknown) => e)
    expect(restricted).toBeInstanceOf(ApiError)
    expect(imageRefusal(restricted)).toBe('restricted')
    answer(refusal(403, 'permission-denied'))
    expect(imageRefusal(await read().catch((e: unknown) => e))).toBe('hidden')
    answer(refusal(503, 'service-unavailable'))
    expect(imageRefusal(await read().catch((e: unknown) => e))).toBe('failed')
  })
})
