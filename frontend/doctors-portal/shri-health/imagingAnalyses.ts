// SHRI_HEALTH data layer: the stroke imaging analyses of one study (D133, D137; #635 Stage 3), for
// the study card in the visit's side panel and the image viewer page:
//   list        ⇐ listImagingAnalyses({ imagingStudyId }): newest first
//   run         ⇐ createImagingAnalysis({ imagingStudyId, kind }): 202, the job is queued
//   acknowledge ⇐ acknowledgeImagingAnalysis(id): the clinician has read the research-use notice
// Research use only, not for diagnosis: a result's values stay hidden until the clinician
// acknowledges the notice, and nothing here writes to the chart, a note or an order. The findings
// card is the server's fixed template, shown as sent: nothing is computed or reworded here.
// A role the `imaging-analysis` switch is off for (403), a clinic with it off (409 feature-disabled)
// and a server without the model (503) see no stroke analysis at all, never an error.

import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { acknowledgeImagingAnalysis, createImagingAnalysis, listImagingAnalyses } from '../../src/api/generated/endpoints/ai/ai'
import type { ImagingAnalysis, ImagingAnalysisKind } from '../../src/api/generated/model'

import { hasPermission } from './opd'

/** The section is off unless the build sets VITE_FEATURE_STROKE_ANALYSES=on; the server's permission
 * and switches still decide who sees it when it's on. */
export function strokeAnalysesOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_STROKE_ANALYSES === 'on'
}

/** How often the list is read again while a job is queued or running. */
export const ANALYSIS_POLL_MS = 15_000

export const KIND_LABEL: Record<ImagingAnalysisKind, string> = {
  bleed: 'Bleed',
  perfusion: 'Perfusion',
  ischemic: 'Ischemic lesion',
  lung: 'Lung nodules',
}

export const STATUS_LABEL: Record<ImagingAnalysis['status'], string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Done',
  failed: 'Failed',
}

/** The analyses a study's modalities allow: bleed and perfusion on a CT, the ischemic lesion on an
 *  MRI (D133, D137). The server checks the series too (a perfusion series, DWI and ADC) and refuses
 *  the rest with 409, which the screen shows. */
export function kindsFor(modalities: readonly string[]): ImagingAnalysisKind[] {
  const kinds: ImagingAnalysisKind[] = []
  if (modalities.includes('CT')) kinds.push('bleed', 'perfusion')
  if (modalities.includes('MR')) kinds.push('ischemic')
  return kinds
}

/** Running and acknowledging need imaging-analyses:create (MD and APP); RN reads results only. */
export function mayRunAnalyses(has: (permission: string) => boolean = hasPermission): boolean {
  return has('imaging-analyses:create')
}

export function isPending(a: Pick<ImagingAnalysis, 'status'>): boolean {
  return a.status === 'queued' || a.status === 'running'
}

/** A refusal that means "no stroke analysis here": the role's switch, the clinic's switch, or no model. */
export function hiddenBy(e: unknown): boolean {
  return e instanceof ApiError && ((e.status === 403 && e.code === 'permission-denied') || e.code === 'feature-disabled' || e.status === 503)
}

export type AnalysesRead = { state: 'hidden' } | { state: 'ready'; items: ImagingAnalysis[] }

/** The study's analyses, newest first; hidden for a role or clinic the feature is off for. */
export async function loadStudyAnalyses(imagingStudyId: string): Promise<AnalysesRead> {
  try {
    const res = await listImagingAnalyses({ imagingStudyId, limit: 25 })
    if (res.status !== 200) throw new Error('The stroke analyses could not be read')
    const items = [...res.data.items].sort((a, b) => b.requestedAt.localeCompare(a.requestedAt))
    return { state: 'ready', items }
  } catch (e) {
    if (hiddenBy(e)) return { state: 'hidden' }
    throw e
  }
}

/** Queues one analysis. Resolves when the job is accepted; the list shows it queued. */
export async function runStudyAnalysis(imagingStudyId: string, kind: ImagingAnalysisKind): Promise<void> {
  const res = await createImagingAnalysis({ imagingStudyId, kind }, { 'Idempotency-Key': newIdempotencyKey() })
  if (res.status !== 202) throw new Error('The analysis could not be started')
}

/** Records that the clinician read the research-use notice; returns the analysis as it now stands. */
export async function acknowledgeStudyAnalysis(imagingAnalysisId: string): Promise<ImagingAnalysis> {
  const res = await acknowledgeImagingAnalysis(imagingAnalysisId, { 'Idempotency-Key': newIdempotencyKey() })
  if (res.status !== 200) throw new Error('The acknowledgement could not be saved')
  return res.data
}

/** "12 min 4 s": how long the model ran. */
export function runtimeText(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return m === 0 ? `${s} s` : s === 0 ? `${m} min` : `${m} min ${s} s`
}
