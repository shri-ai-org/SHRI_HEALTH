// SHRI_HEALTH data layer: the AI analysis page of one scan (D132, D133, D137).
//   studies     ⇐ listPatientImagingStudies, then listImagingAnalyses for each: only a study with an
//                 analysis has an AI page
//   slices      ⇐ the DICOMweb proxy of that one study (search, series, metadata, one frame at a time),
//                 so every read passes the API's chart check and is audited
//   acknowledge ⇐ acknowledgeImagingAnalysis: the research-use notice (D133 rule 1)
// The findings card is the server's fixed template, shown as sent. A role, clinic or server without
// the feature gets an empty list, and the Overview's card then works as it did before.

import { useEffect, useState } from 'react'

import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { acknowledgeImagingAnalysis, createImagingAnalysis, listImagingAnalyses } from '../../src/api/generated/endpoints/ai/ai'
import {
  getImagingStudy,
  listPatientImagingStudies,
  retrieveDicomwebFrames,
  retrieveDicomwebSeriesMetadata,
  searchDicomwebSeries,
  searchDicomwebStudies,
} from '../../src/api/generated/endpoints/imaging/imaging'
import type { ImagingAnalysis, ImagingAnalysisKind, ImagingStudy } from '../../src/api/generated/model'

/** Off unless the build sets VITE_FEATURE_SCAN_AI=on. */
export function scanAiOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_SCAN_AI === 'on'
}

export type ScanStudy = ImagingStudy

export interface AnalysedScan {
  study: ScanStudy
  /** Newest first. */
  analyses: ImagingAnalysis[]
}

/** The page's title: from the stored analysis, never from the picture. It names what was looked for, so it never reads as a finding (running, failed, unacknowledged or nothing found). */
export const KIND_TITLE: Record<ImagingAnalysisKind, string> = {
  bleed: 'CT brain bleed analysis',
  perfusion: 'CT brain perfusion analysis',
  ischemic: 'MRI stroke analysis',
  lung: 'CT lung nodule analysis',
}

export function modalityName(modalities: readonly string[]): string {
  if (modalities.includes('MR')) return 'MRI'
  if (modalities.includes('CT')) return 'CT'
  return modalities.join(', ') || 'Scan'
}

/** The analysis the page shows: the newest finished one, otherwise the newest of any status. */
export function shownAnalysis(analyses: readonly ImagingAnalysis[]): ImagingAnalysis | undefined {
  return analyses.find((a) => a.status === 'succeeded') ?? analyses[0]
}

/** Nothing outlined on a chest CT: never "no nodules found", which the model can't say (D144). */
export const NOTHING_OUTLINED = 'The model outlined nothing. This does not mean there are no nodules.'

/**
 * A finished result's lines as every screen shows them: the server's fixed card as sent, then for a
 * stroke scan that the large vessels were not assessed, and for a chest CT with more nodules than the
 * card lists, how many there are. Undefined: the result has nothing that can be shown.
 */
export function resultLines(a: Pick<ImagingAnalysis, 'kind' | 'findings' | 'findingsCard'>): string[] | undefined {
  const card = a.findingsCard
  const count = a.findings?.noduleCount
  if (!card) return a.kind === 'lung' && count === 0 ? [NOTHING_OUTLINED] : undefined
  const lines = card.lines.map((l) => l.text)
  if (a.kind === 'lung') return count !== undefined && count > lines.length ? [...lines, `${count} nodules outlined; the largest ${lines.length} are listed.`] : lines
  return card.largeVesselOcclusion === 'not-assessed' ? [...lines, 'Large vessel occlusion: not assessed'] : lines
}

/** No AI here: the switch is off, the role may not read it, or the server has no model. */
function unavailableHere(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false
  return e.status === 403 || e.status === 404 || e.status === 503 || e.code === 'feature-disabled'
}

/**
 * What to show when the scan's images are refused: the chart's sealed card (`restricted`, D37),
 * that they aren't available (`hidden`: the role or the clinic doesn't have this), or that they
 * couldn't be loaded.
 */
export function imageRefusal(e: unknown): 'restricted' | 'hidden' | 'failed' {
  if (!(e instanceof ApiError)) return 'failed'
  if (e.code === 'break-glass-required') return 'restricted'
  return e.status === 403 || e.code === 'feature-disabled' ? 'hidden' : 'failed'
}

export async function loadAnalysedScans(patientId: string): Promise<AnalysedScan[]> {
  try {
    const res = await listPatientImagingStudies(patientId, { limit: 50 })
    if (res.status !== 200) return []
    const found = await Promise.all(
      res.data.items
        .filter((s) => s.status !== 'entered-in-error')
        .map(async (summary) => {
          const list = await listImagingAnalyses({ imagingStudyId: summary.id, limit: 25 })
          const analyses = list.status === 200 ? [...list.data.items].sort((a, b) => b.requestedAt.localeCompare(a.requestedAt)) : []
          if (analyses.length === 0) return undefined
          // The full study has the UID the images are read by, and the credit (D131).
          const read = await getImagingStudy(summary.id)
          return read.status === 200 ? { study: read.data, analyses } : undefined
        }),
    )
    return found.filter((s) => s !== undefined).sort((a, b) => (b.study.startedAt ?? '').localeCompare(a.study.startedAt ?? ''))
  } catch (e) {
    if (unavailableHere(e)) return []
    throw e
  }
}

export type ScansRead = { state: 'loading' } | { state: 'failed' } | { state: 'ready'; scans: AnalysedScan[] }

export function useAnalysedScans(patientId: string, on: boolean = scanAiOn()): [ScansRead, (a: ImagingAnalysis) => void] {
  const [read, setRead] = useState<ScansRead>(on ? { state: 'loading' } : { state: 'ready', scans: [] })
  useEffect(() => {
    if (!on) return
    let live = true
    setRead({ state: 'loading' })
    loadAnalysedScans(patientId).then(
      (scans) => live && setRead({ state: 'ready', scans }),
      () => live && setRead({ state: 'failed' }),
    )
    return () => {
      live = false
    }
  }, [patientId, on])
  const replace = (next: ImagingAnalysis) =>
    setRead((r) =>
      r.state === 'ready' ? { ...r, scans: r.scans.map((s) => ({ ...s, analyses: s.analyses.map((a) => (a.id === next.id ? next : a)) })) } : r,
    )
  return [read, replace]
}

export async function acknowledgeScanAnalysis(imagingAnalysisId: string): Promise<ImagingAnalysis> {
  const res = await acknowledgeImagingAnalysis(imagingAnalysisId, { 'Idempotency-Key': newIdempotencyKey() })
  if (res.status !== 200) throw new Error('The acknowledgement could not be saved')
  return res.data
}

/**
 * "Run stroke CT analysis" (D133) queues one bleed analysis of a head CT; "Run lung nodule analysis"
 * (D144) shows a chest CT's result, which is computed ahead of time. The server decides whether it can; its refusal is what the screen says. Nothing is ever made up here.
 */
export async function runScanAnalysis(imagingStudyId: string, kind: ImagingAnalysisKind): Promise<void> {
  const res = await createImagingAnalysis({ imagingStudyId, kind }, { 'Idempotency-Key': newIdempotencyKey() })
  if (res.status !== 202) throw new Error('The analysis could not be started')
}

// ---- Slices ---------------------------------------------------------------------------------

export interface Slice {
  sop: string
  /** The frame to ask for, from 1 (an outline keeps every slice in one instance). */
  frame: number
  /** Position along the body, in mm; the outline is matched to the scan by it. */
  z: number
  /** Its own size, where it isn't the series' (the two views of a mammogram). */
  shape?: Pick<Series, 'rows' | 'columns' | 'spacing'>
}

export interface Series {
  seriesUid: string
  rows: number
  columns: number
  /** Row and column spacing in mm, for the right shape on screen. */
  spacing: [number, number]
  bits: 8 | 16
  signed: boolean
  slope: number
  intercept: number
  window?: { center: number; width: number }
  /** Colour pictures (photographs, some ultrasound): three bytes a pixel. */
  rgb?: boolean
  /** The lowest value is white, not black (some X-rays). */
  inverted?: boolean
  /** A CT whose values are Hounsfield units, as its own header says. */
  hounsfield?: boolean
  /** Rows run left to right and columns front to back, so the patient's right is on the left. */
  axial: boolean
  slices: Slice[]
}

type Dataset = Record<string, { Value?: unknown[] } | undefined>

const values = (d: Dataset | undefined, tag: string): unknown[] => d?.[tag]?.Value ?? []
const text = (d: Dataset, tag: string) => String(values(d, tag)[0] ?? '')
const num = (d: Dataset, tag: string, fallback: number) => {
  const n = Number(values(d, tag)[0])
  return Number.isFinite(n) && values(d, tag).length > 0 ? n : fallback
}
const item = (d: Dataset | undefined, tag: string) => values(d, tag)[0] as Dataset | undefined

const shapeOf = (d: Dataset): NonNullable<Slice['shape']> => {
  const spacing = values(d, '00280030').map(Number)
  return { rows: num(d, '00280010', 0), columns: num(d, '00280011', 0), spacing: spacing.length === 2 ? [spacing[0]!, spacing[1]!] : [1, 1] }
}

/** The series as this slice needs it read and drawn: with the slice's own size. */
export const forSlice = (series: Series, slice: Slice): Series => (slice.shape ? { ...series, ...slice.shape } : series)

/** The series as the viewer needs it, from its DICOMweb metadata, slices ordered by position. */
export function readSeries(seriesUid: string, instances: Dataset[]): Series {
  const first = instances[0]
  if (!first) throw new Error('The series has no images')
  const slices: Slice[] = []
  const shape = shapeOf(first)
  for (const d of instances) {
    const sop = text(d, '00080018')
    const mine = shapeOf(d)
    const own = mine.rows !== shape.rows || mine.columns !== shape.columns || mine.spacing.join() !== shape.spacing.join() ? { shape: mine } : {}
    const perFrame = values(d, '52009230') as Dataset[]
    if (perFrame.length > 0) {
      perFrame.forEach((f, i) => slices.push({ sop, frame: i + 1, z: Number(values(item(f, '00209113'), '00200032')[2] ?? i), ...own }))
    } else {
      slices.push({ sop, frame: 1, z: Number(values(d, '00200032')[2] ?? num(d, '00200013', slices.length)), ...own })
    }
  }
  const positions = slices.map((s) => s.z)
  if (Math.max(...positions) - Math.min(...positions) > 0.01) slices.sort((a, b) => b.z - a.z) // head first
  else {
    // Side or front views share one height: they go in the order they were taken.
    const taken = new Map(instances.map((d) => [text(d, '00080018'), num(d, '00200013', 0)]))
    slices.sort((a, b) => taken.get(a.sop)! - taken.get(b.sop)! || a.frame - b.frame)
  }
  const orientation = values(first, '00200037').map((v) => Math.round(Number(v)))
  const center = num(first, '00281050', NaN)
  const width = num(first, '00281051', NaN)
  return {
    seriesUid,
    ...shape,
    bits: num(first, '00280100', 16) === 8 ? 8 : 16,
    signed: num(first, '00280103', 0) === 1,
    slope: num(first, '00281053', 1),
    intercept: num(first, '00281052', 0),
    ...(Number.isFinite(center) && Number.isFinite(width) ? { window: { center, width } } : {}),
    ...(num(first, '00280002', 1) === 3 ? { rgb: true } : {}),
    ...(text(first, '00280004') === 'MONOCHROME1' ? { inverted: true } : {}),
    ...(text(first, '00080060') === 'CT' && text(first, '00281054') === 'HU' ? { hounsfield: true } : {}),
    axial: orientation.join(',') === '1,0,0,0,1,0',
    slices,
  }
}

export interface ScanImages {
  image: Series
  /** The AI's outline, in its own series; absent when the result has none. */
  outline?: Series
  /** Every picture series of the scan, the one with most images first. */
  choices: SeriesChoice[]
}

export interface SeriesChoice {
  uid: string
  name: string
  count: number
}

async function metadata(studyId: string, studyUid: string, seriesUid: string, signal?: AbortSignal): Promise<Series> {
  const res = await retrieveDicomwebSeriesMetadata(studyId, studyUid, seriesUid, { signal })
  if (res.status !== 200) throw new Error('The scan could not be read')
  return readSeries(seriesUid, res.data as unknown as Dataset[])
}

/**
 * One series of the scan (the one with most images unless another is picked) and, when asked for, the
 * outline's. The outline was drawn on the main series, so it is never put on another.
 */
export async function loadScanImages(study: ScanStudy, overlaySeriesUid?: string, seriesUid?: string, signal?: AbortSignal): Promise<ScanImages> {
  // Opening the study first: the API records the viewing before any image is sent (D132).
  await searchDicomwebStudies(study.id, { signal })
  const res = await searchDicomwebSeries(study.id, study.studyInstanceUid, { signal })
  if (res.status !== 200) throw new Error('The scan could not be read')
  const choices = (res.data as unknown as Dataset[])
    .map((d) => ({ uid: text(d, '0020000E'), name: text(d, '0008103E'), count: num(d, '00201209', 0), modality: text(d, '00080060') }))
    .filter((s) => s.uid && s.uid !== overlaySeriesUid && s.modality !== 'SEG')
    .sort((a, b) => b.count - a.count)
    .map(({ uid, name, count }, i) => ({ uid, name: name || `Series ${i + 1}`, count }))
  const series = choices.find((c) => c.uid === seriesUid) ?? choices[0]
  if (!series) throw new Error('The scan has no images')
  // Asked for together: over the internet each one after the other is another wait.
  const [image, outline] = await Promise.all([
    metadata(study.id, study.studyInstanceUid, series.uid, signal),
    overlaySeriesUid && series === choices[0] ? metadata(study.id, study.studyInstanceUid, overlaySeriesUid, signal) : undefined,
  ])
  return { image, choices, ...(outline ? { outline } : {}) }
}

/** The bytes of each frame, in order, from the `multipart/related` answer: every part has the same length. */
export function framesPixels(body: Uint8Array, length: number, count: number): Uint8Array[] {
  const out: Uint8Array[] = []
  for (let i = 0; i + 3 < body.length && out.length < count; i++) {
    if (body[i] === 13 && body[i + 1] === 10 && body[i + 2] === 13 && body[i + 3] === 10) {
      if (body.length < i + 4 + length) break
      out.push(body.slice(i + 4, i + 4 + length))
      i += 3 + length
    }
  }
  if (out.length < count) throw new Error('The image could not be read')
  return out
}

export const framePixels = (body: Uint8Array, length: number): Uint8Array => framesPixels(body, length, 1)[0]!

/** Several frames of one instance in one request (the API takes at most 100). */
export async function loadFrames(study: ScanStudy, series: Series, slices: readonly Slice[], signal?: AbortSignal): Promise<Uint8Array[]> {
  const [slice] = slices
  if (!slice) return []
  const res = await retrieveDicomwebFrames(study.id, study.studyInstanceUid, series.seriesUid, slice.sop, slices.map((s) => s.frame).join(','), {
    bytes: true,
    signal,
    headers: { Accept: 'multipart/related; type="application/octet-stream"; transfer-syntax=1.2.840.10008.1.2.1' },
  })
  const body: unknown = res.data
  if (!(body instanceof ArrayBuffer)) throw new Error('The image could not be read')
  const { rows, columns } = forSlice(series, slice)
  return framesPixels(new Uint8Array(body), rows * columns * (series.bits / 8) * (series.rgb ? 3 : 1), slices.length)
}

export const loadFrame = async (study: ScanStudy, series: Series, slice: Slice, signal?: AbortSignal): Promise<Uint8Array> => (await loadFrames(study, series, [slice], signal))[0]!

/** Outline images read at once while looking for its largest slice. */
const LOOK = 8

/**
 * The image slice to open on: where the outline covers most. A look at a few images spread over the
 * outline, then a few around the best of them: never all of it, which kept the doctor in front of an
 * empty box for 20 seconds and more (Lorraine's scan, 30 Dec). When they can't be read, or not within
 * `patience`, the outline's middle; the middle of the scan when there is no outline or it marks nothing.
 */
export async function largestOutlineSlice(
  image: Series,
  outline: Series | undefined,
  load: (series: Series, slice: Slice) => Promise<Uint8Array>,
  patience = 4000,
): Promise<number> {
  const middle = Math.floor(image.slices.length / 2)
  if (!outline || outline.slices.length === 0) return middle
  const areas = new Map<number, number>()
  const look = (at: number[]) =>
    Promise.all(
      at.filter((i) => !areas.has(i)).map(async (i) => areas.set(i, (await load(outline, outline.slices[i]!)).reduce((n, v) => n + (v > 0 ? 1 : 0), 0))),
    )
  const best = () => [...areas].reduce((a, b) => (b[1] > a[1] || (b[1] === a[1] && b[0] < a[0]) ? b : a))[0]
  const at = (i: number) => {
    const found = image.slices.findIndex((s) => Math.abs(s.z - outline.slices[i]!.z) < 0.5)
    return found < 0 ? middle : found
  }
  const search = async () => {
    const last = outline.slices.length - 1
    const step = Math.max(1, Math.ceil(last / (LOOK - 1)))
    await look(Array.from({ length: LOOK }, (_, i) => Math.min(last, i * step)).filter((v, i, all) => all.indexOf(v) === i))
    const around = best()
    const by = Math.max(1, Math.ceil(step / (LOOK / 2 + 1)))
    await look(Array.from({ length: LOOK + 1 }, (_, i) => around + (i - LOOK / 2) * by).filter((i) => i >= 0 && i <= last && Math.abs(i - around) < step))
    const most = best()
    return areas.get(most) ? at(most) : middle
  }
  let timer: ReturnType<typeof setTimeout> | undefined
  const enough = new Promise<number>((done) => {
    timer = setTimeout(() => done(at(Math.floor(outline.slices.length / 2))), patience)
  })
  try {
    return await Promise.race([search(), enough])
  } catch {
    return at(Math.floor(outline.slices.length / 2))
  } finally {
    clearTimeout(timer)
  }
}

export interface Window {
  center: number
  width: number
}

const rawAt = (series: Series, view: DataView, i: number) =>
  series.bits === 8 ? view.getUint8(i) : series.signed ? view.getInt16(i * 2, true) : view.getUint16(i * 2, true)

/** The window a picture without one of its own is shown in: from its darkest to its brightest point. */
export function fullWindow(series: Series, pixels: Uint8Array): Window {
  const view = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength)
  let low = Infinity
  let high = -Infinity
  for (let i = 0; i < series.rows * series.columns; i++) {
    const v = rawAt(series, view, i) * series.slope + series.intercept
    if (v < low) low = v
    if (v > high) high = v
  }
  return { center: (low + high) / 2, width: Math.max(1, high - low) }
}

/** The pixels (RGBA) for one slice in a window, with the outline painted over it. */
export function paint(series: Series, pixels: Uint8Array, window: Window, outline?: Uint8Array): Uint8ClampedArray {
  const size = series.rows * series.columns
  const out = new Uint8ClampedArray(size * 4)
  const view = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength)
  const low = window.center - window.width / 2
  for (let i = 0; i < size; i++) {
    if (series.rgb) {
      out.set([pixels[i * 3]!, pixels[i * 3 + 1]!, pixels[i * 3 + 2]!, 255], i * 4)
      continue
    }
    const scaled = ((rawAt(series, view, i) * series.slope + series.intercept - low) / window.width) * 255
    const grey = series.inverted ? 255 - scaled : scaled
    const marked = outline !== undefined && outline[i]! > 0
    out[i * 4] = marked ? grey * 0.45 + 140 : grey
    out[i * 4 + 1] = marked ? grey * 0.45 + 30 : grey
    out[i * 4 + 2] = marked ? grey * 0.45 + 30 : grey
    out[i * 4 + 3] = 255
  }
  return out
}
