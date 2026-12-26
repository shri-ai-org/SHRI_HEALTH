// SHRI_HEALTH data layer: a patient's imaging studies (D132), read only, for "Open in viewer" on the
// record's Imaging reports tab and the visit's side panel, and for the image viewer page
// (S-15-04 with ?dicom=1, src/shri/imaging/viewer/ApiDicomStudy.tsx):
//   studies    ⇐ listPatientImagingStudies(patientId, { limit, cursor }): newest first, studies on the chart only
//   one study  ⇐ getImagingStudy(imagingStudyId): its Study Instance UID and its image credit (D131)
//   AI outline ⇐ listImagingAnalyses({ imagingStudyId }): the newest finished analysis with an outline,
//                for the research-use label (D133); none when the role can't read analyses
// The images themselves are read by the viewer (OHIF, /clinician/viewer/) from the API's DICOMweb
// proxy for the study, which applies the chart check and audits the study opened (D132).

import { ApiError } from '../../src/api/client'
import { listImagingAnalyses } from '../../src/api/generated/endpoints/ai/ai'
import { getImagingStudy, listPatientImagingStudies } from '../../src/api/generated/endpoints/imaging/imaging'
import type { ImagingAnalysis, ImagingStudy, ImagingStudySummary } from '../../src/api/generated/model'

import { read } from './resource'
import type { ReadList } from './results'

const PAGE = 100
/** Pages read at most (500 studies): a list longer than that is not one a screen can show. */
const MAX_PAGES = 5

/**
 * The viewer's screens show only where the build sets VITE_FEATURE_IMAGE_VIEWER=on, so that no
 * "Open in viewer" appears before the web server serves the viewer (D132).
 */
export function imageViewerOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_IMAGE_VIEWER === 'on'
}

/** The patient's imaging studies on the chart, newest first (suspends until read); none, and no read, with the viewer off. */
export function usePatientImagingStudies(patientId: string): ReadList<ImagingStudySummary> {
  return read(`imaging-studies:${patientId}`, () => (imageViewerOn() ? loadPatientImagingStudies(patientId) : Promise.resolve({ items: [], denied: false })))
}

/** Reads the patient's available studies, page by page; a role without the permission reads none. */
export async function loadPatientImagingStudies(patientId: string): Promise<ReadList<ImagingStudySummary>> {
  const items: ImagingStudySummary[] = []
  let cursor: string | undefined
  try {
    for (let page = 0; page < MAX_PAGES; page++) {
      const res = await listPatientImagingStudies(patientId, { limit: PAGE, ...(cursor ? { cursor } : {}) })
      if (res.status !== 200) throw new Error('The imaging studies could not be read')
      items.push(...res.data.items.filter((s) => s.status === 'available'))
      cursor = res.data.nextCursor
      if (!cursor) break
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 403 && e.code === 'permission-denied') return { items: [], denied: true }
    throw e
  }
  return { items, denied: false }
}

export type StudyRead = { state: 'ready'; study: ImagingStudy; outline?: ImagingAnalysis } | { state: 'not-found' } | { state: 'denied' }

/**
 * One study and its newest AI outline (suspends until read). An unknown study, or one at another
 * clinic or facility, is "not found" (the API's 404), never another patient's.
 */
export function useImagingStudy(imagingStudyId: string): StudyRead {
  return read(`imaging-study:${imagingStudyId}`, () => loadImagingStudy(imagingStudyId))
}

/** Reads one study and its newest AI outline. */
export async function loadImagingStudy(imagingStudyId: string): Promise<StudyRead> {
  let study: ImagingStudy
  try {
    const res = await getImagingStudy(imagingStudyId)
    if (res.status !== 200) throw new Error('The imaging study could not be read')
    study = res.data
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return { state: 'not-found' }
    if (e instanceof ApiError && e.status === 403 && e.code === 'permission-denied') return { state: 'denied' }
    throw e
  }
  return { state: 'ready', study, outline: await newestOutline(imagingStudyId) }
}

/** The newest succeeded analysis with an outline series, or none (also when the role can't read analyses). */
async function newestOutline(imagingStudyId: string): Promise<ImagingAnalysis | undefined> {
  try {
    const res = await listImagingAnalyses({ imagingStudyId, limit: 25 })
    if (res.status !== 200) return undefined
    return res.data.items
      .filter((a) => a.status === 'succeeded' && a.overlaySeriesUid)
      .sort((a, b) => (b.completedAt ?? b.requestedAt).localeCompare(a.completedAt ?? a.requestedAt))[0]
  } catch (e) {
    if (e instanceof ApiError && (e.status === 403 || e.status === 404)) return undefined
    throw e
  }
}

/** The viewer's address for one study: opaque IDs only (D13), on this portal's own origin and base path. */
export function viewerSrc(study: Pick<ImagingStudy, 'id' | 'studyInstanceUid'>): string {
  const q = new URLSearchParams({ imagingStudyId: study.id, StudyInstanceUIDs: study.studyInstanceUid })
  return `${import.meta.env.BASE_URL}viewer/viewer?${q.toString()}`
}

/** The doctors' portal's page for one study: the viewer in the portal's frame, with its labels. */
export function studyPagePath(patientId: string, imagingStudyId: string): string {
  return `/radiology/study/${encodeURIComponent(imagingStudyId)}/view?patient=${encodeURIComponent(patientId)}&dicom=1`
}
