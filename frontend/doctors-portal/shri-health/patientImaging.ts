// SHRI_HEALTH data layer: everything imaged for a patient, as the tabs of the imaging viewer on the
// visit page and the chart Overview: every imaging report and every stored study, newest first.
//   studies  ⇐ listPatientImagingStudies (summaries: opening one, which the API records as a
//              viewing, happens only when its tab is picked: getImagingStudy)
//   analyses ⇐ listImagingAnalyses for each CT or MRI, while VITE_FEATURE_SCAN_AI is on
// A study belongs to its report through `reportId`; a report without a study keeps its own pictures.

import { useCallback, useEffect, useState } from 'react'

import { ApiError } from '../../src/api/client'
import { listImagingAnalyses } from '../../src/api/generated/endpoints/ai/ai'
import { getImagingStudy, listPatientImagingStudies } from '../../src/api/generated/endpoints/imaging/imaging'
import type { ImagingAnalysis, ImagingStudySummary } from '../../src/api/generated/model'
import type { ImagingReportRow } from './results'
import { modalityName, scanAiOn, type ScanStudy } from './scanAi'

export interface PatientScan {
  study: ImagingStudySummary
  /** Newest first. */
  analyses: ImagingAnalysis[]
  /** The analyses could not be read: said so, never shown as "none". */
  analysesFailed?: boolean
}

export interface ImagingTab {
  key: string
  title: string
  /** The kind of scan in a word: CT, MRI, X-ray. */
  type?: string
  at?: string
  report?: ImagingReportRow
  scan?: PatientScan
}

/** The study type, read from its name when it starts with one. */
const TYPES: [RegExp, string][] = [
  [/^CT\b/i, 'CT'],
  [/^(MRI?|MR)\b/i, 'MRI'],
  [/^(XR|X-ray)\b/i, 'X-ray'],
  [/^(US|Ultrasound)\b/i, 'Ultrasound'],
]
export function studyType(name: string): string | undefined {
  return TYPES.find(([re]) => re.test(name.trim()))?.[1]
}

const MODALITY: Record<string, string> = { CT: 'CT', MR: 'MRI', DX: 'X-ray', CR: 'X-ray', MG: 'Mammogram', US: 'Ultrasound', OP: 'Photograph', XC: 'Photograph' }
const typeOf = (s: ImagingStudySummary) => s.modalities.map((m) => MODALITY[m]).find(Boolean) ?? modalityName(s.modalities)

/** One tab per study, and one per report that has none; newest first, undated last. */
export function imagingTabs(reports: readonly ImagingReportRow[], scans: readonly PatientScan[]): ImagingTab[] {
  const tabs: ImagingTab[] = scans.map((scan) => {
    const report = reports.find((r) => r.id === scan.study.reportId)
    return {
      key: scan.study.id,
      title: report?.name ?? scan.study.description ?? typeOf(scan.study),
      type: typeOf(scan.study),
      at: scan.study.startedAt ?? report?.studiedAt,
      report,
      scan,
    }
  })
  for (const r of reports) if (!tabs.some((t) => t.report?.id === r.id)) tabs.push({ key: r.id, title: r.name, type: studyType(r.name), at: r.studiedAt, report: r })
  return tabs.sort((a, b) => (b.at ?? '').localeCompare(a.at ?? ''))
}

export const hasPictures = (t: ImagingTab) => Boolean(t.scan) || (t.report?.images.length ?? 0) > 0
export const hasResult = (t: ImagingTab) => Boolean(t.scan?.analyses.some((a) => a.status === 'succeeded'))

/** Which tab opens: the newest with an AI result, else the newest with pictures, else the newest. */
export function openingTab(tabs: readonly ImagingTab[]): ImagingTab | undefined {
  return tabs.find(hasResult) ?? tabs.find(hasPictures) ?? tabs[0]
}

/** The analysis a scan is offered, from its own words: a bleed on a head CT, lung nodules on a chest CT (D133, D144); nothing on any other scan, or on one that names both. */
export function analysisFor(t: ImagingTab): 'bleed' | 'lung' | undefined {
  if (!t.scan?.study.modalities.includes('CT')) return undefined
  const about = `${t.title} ${t.scan.study.description ?? ''}`
  const head = /\b(head|brain|skull)\b/i.test(about)
  const chest = /\b(chest|thorax|lungs?)\b/i.test(about)
  return head === chest ? undefined : head ? 'bleed' : 'lung'
}

const refusedHere = (e: unknown) => e instanceof ApiError && (e.status === 403 || e.status === 404 || e.status === 503 || e.code === 'feature-disabled')

async function analysesOf(study: ImagingStudySummary): Promise<Pick<PatientScan, 'analyses' | 'analysesFailed'>> {
  if (!scanAiOn() || !study.modalities.some((m) => m === 'CT' || m === 'MR')) return { analyses: [] }
  try {
    const res = await listImagingAnalyses({ imagingStudyId: study.id, limit: 25 })
    if (res.status !== 200) return { analyses: [], analysesFailed: true }
    return { analyses: [...res.data.items].sort((a, b) => b.requestedAt.localeCompare(a.requestedAt)) }
  } catch (e) {
    return refusedHere(e) ? { analyses: [] } : { analyses: [], analysesFailed: true }
  }
}

export async function loadPatientScans(patientId: string): Promise<PatientScan[]> {
  try {
    const studies: ImagingStudySummary[] = []
    let cursor: string | undefined
    do {
      const res = await listPatientImagingStudies(patientId, { limit: 100, ...(cursor ? { cursor } : {}) })
      if (res.status !== 200) throw new Error('The scans could not be read')
      studies.push(...res.data.items)
      cursor = res.data.nextCursor
    } while (cursor)
    return await Promise.all(studies.filter((s) => s.status !== 'entered-in-error').map(async (study) => ({ study, ...(await analysesOf(study)) })))
  } catch (e) {
    if (refusedHere(e)) return []
    throw e
  }
}

/** Scans asked for before the panel is on screen, for the panel's first read; dropped after half a minute. */
const early = new Map<string, { at: number; scans: Promise<PatientScan[]> }>()
const EARLY_MS = 30_000

/** Start a chart's scans, so the panel doesn't ask only once the rest of the page is there. */
export function warmPatientScans(patientId: string): void {
  if (Date.now() - (early.get(patientId)?.at ?? 0) < EARLY_MS) return
  const scans = loadPatientScans(patientId)
  scans.catch(() => undefined) // the panel that takes it shows the failure
  early.set(patientId, { at: Date.now(), scans })
}

function firstScans(patientId: string): Promise<PatientScan[]> {
  const started = early.get(patientId)
  return started && Date.now() - started.at < EARLY_MS ? started.scans : loadPatientScans(patientId)
}

export type PatientScansRead = { state: 'loading' } | { state: 'failed' } | { state: 'ready'; scans: PatientScan[] }

const POLL_MS = 15_000

/** The patient's scans; read again on request, and by itself while an analysis is queued or running. */
export function usePatientScans(patientId: string): { read: PatientScansRead; replace: (a: ImagingAnalysis) => void; again: () => Promise<void> } {
  const [read, setRead] = useState<PatientScansRead>({ state: 'loading' })
  const again = useCallback(async () => {
    try {
      const scans = await loadPatientScans(patientId)
      setRead({ state: 'ready', scans })
    } catch {
      // What is on screen stays; only a first read that fails says so.
      setRead((r) => (r.state === 'ready' ? r : { state: 'failed' }))
    }
  }, [patientId])
  useEffect(() => {
    let live = true
    setRead({ state: 'loading' })
    firstScans(patientId).then(
      (scans) => live && setRead({ state: 'ready', scans }),
      () => live && setRead({ state: 'failed' }),
    )
    return () => {
      live = false
    }
  }, [patientId])
  const waiting = read.state === 'ready' && read.scans.some((s) => s.analyses.some((a) => a.status === 'queued' || a.status === 'running'))
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => void (document.hidden || again()), POLL_MS)
    return () => window.clearInterval(timer)
  }, [waiting, again])
  const replace = (next: ImagingAnalysis) =>
    setRead((r) => (r.state === 'ready' ? { ...r, scans: r.scans.map((s) => ({ ...s, analyses: s.analyses.map((a) => (a.id === next.id ? next : a)) })) } : r))
  return { read, replace, again }
}

export type StudyRead = { state: 'loading' } | { state: 'failed'; error: unknown } | { state: 'ready'; study: ScanStudy }

/** The picked study in full (its image address and its credit, D131). */
export function useScanStudy(imagingStudyId: string): [StudyRead, () => void] {
  const [read, setRead] = useState<StudyRead>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let live = true
    setRead({ state: 'loading' })
    getImagingStudy(imagingStudyId).then(
      (res) => live && setRead(res.status === 200 ? { state: 'ready', study: res.data } : { state: 'failed', error: undefined }),
      (error: unknown) => live && setRead({ state: 'failed', error }),
    )
    return () => {
      live = false
    }
  }, [imagingStudyId, attempt])
  return [read, () => setAttempt((n) => n + 1)]
}
