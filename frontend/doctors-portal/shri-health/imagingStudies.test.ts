import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { imageViewerOn, loadImagingStudy, loadPatientImagingStudies, studyPagePath, viewerSrc } from './imagingStudies'

// A patient's imaging studies (D132): the list, one study with its newest AI outline, and the
// viewer's addresses. Plain stand-ins for the generated client; opaque IDs only. Synthetic only.
let listAnswers: Array<() => Promise<unknown>> = []
const listCalls: unknown[] = []
let studyAnswer: () => Promise<unknown> = () => Promise.reject(new Error('unset'))
let analysesAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 200, data: { items: [] } })
vi.mock('../../src/api/generated/endpoints/imaging/imaging', () => ({
  listPatientImagingStudies: (_patientId: unknown, params: unknown) => {
    listCalls.push(params)
    return (listAnswers.shift() ?? (() => Promise.resolve({ status: 200, data: { items: [] } })))()
  },
  getImagingStudy: () => studyAnswer(),
}))
vi.mock('../../src/api/generated/endpoints/ai/ai', () => ({ listImagingAnalyses: () => analysesAnswer() }))

const summary = (id: string, status = 'available') => ({ id, patientId: 'p1', status, modalities: ['CT'], seriesCount: 1, instanceCount: 10 })
const page = (items: unknown[], nextCursor?: string) => () => Promise.resolve({ status: 200, data: { items, ...(nextCursor ? { nextCursor } : {}) } })
const study = { id: 's1', patientId: 'p1', studyInstanceUid: '2.25.123', status: 'available', modalities: ['CT', 'SEG'] }
const analysis = (id: string, status: string, completedAt: string, overlaySeriesUid?: string) => ({
  id, imagingStudyId: 's1', status, requestedAt: '2026-12-01T00:00:00Z', completedAt, ...(overlaySeriesUid ? { overlaySeriesUid } : {}),
})
const apiError = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const denied = () => Promise.reject(apiError(403, 'permission-denied'))

beforeEach(() => {
  listAnswers = []
  listCalls.length = 0
  analysesAnswer = () => Promise.resolve({ status: 200, data: { items: [] } })
})

describe('loadPatientImagingStudies', () => {
  it('reads every page and keeps only the studies on the chart', async () => {
    listAnswers = [page([summary('a'), summary('b', 'entered-in-error')], 'c2'), page([summary('c')])]
    const read = await loadPatientImagingStudies('p1')
    expect(read).toEqual({ items: [summary('a'), summary('c')], denied: false })
    expect(listCalls).toEqual([{ limit: 100 }, { limit: 100, cursor: 'c2' }])
  })

  it('stops after five pages', async () => {
    listAnswers = Array.from({ length: 7 }, (_, n) => page([summary(`s${n}`)], `c${n}`))
    expect((await loadPatientImagingStudies('p1')).items).toHaveLength(5)
    expect(listCalls).toHaveLength(5)
  })

  it('reads none for a role without the permission', async () => {
    listAnswers = [denied]
    expect(await loadPatientImagingStudies('p1')).toEqual({ items: [], denied: true })
  })

  it('passes any other failure on', async () => {
    listAnswers = [() => Promise.reject(apiError(500, 'internal-error'))]
    await expect(loadPatientImagingStudies('p1')).rejects.toBeInstanceOf(ApiError)
  })
})

describe('loadImagingStudy', () => {
  it('reads the study and its newest finished outline', async () => {
    studyAnswer = () => Promise.resolve({ status: 200, data: study })
    analysesAnswer = () => Promise.resolve({ status: 200, data: { items: [
      analysis('old', 'succeeded', '2026-12-02T00:00:00Z', '2.25.9'),
      analysis('failed', 'failed', '2026-12-04T00:00:00Z'),
      analysis('new', 'succeeded', '2026-12-03T00:00:00Z', '2.25.10'),
      analysis('no-outline', 'succeeded', '2026-12-05T00:00:00Z'),
    ] } })
    const read = await loadImagingStudy('s1')
    expect(read.state).toBe('ready')
    expect(read.state === 'ready' && read.outline?.id).toBe('new')
  })

  it('shows no outline when the role cannot read analyses', async () => {
    studyAnswer = () => Promise.resolve({ status: 200, data: study })
    analysesAnswer = denied
    const read = await loadImagingStudy('s1')
    expect(read).toEqual({ state: 'ready', study, outline: undefined })
  })

  it('reads an unknown or other-clinic study as not found', async () => {
    studyAnswer = () => Promise.reject(apiError(404, 'not-found'))
    expect(await loadImagingStudy('s1')).toEqual({ state: 'not-found' })
  })

  it('reads a study the role may not open as denied', async () => {
    studyAnswer = denied
    expect(await loadImagingStudy('s1')).toEqual({ state: 'denied' })
  })
})

describe('addresses', () => {
  it('opens the viewer with opaque IDs only', () => {
    const src = viewerSrc({ id: 's1', studyInstanceUid: '2.25.123' })
    expect(src).toMatch(/viewer\/viewer\?imagingStudyId=s1&StudyInstanceUIDs=2\.25\.123$/)
  })

  it('links to the study page with the patient and the DICOM flag', () => {
    expect(studyPagePath('p 1', 's/1')).toBe('/radiology/study/s%2F1/view?patient=p%201&dicom=1')
  })
})

describe('the viewer switch', () => {
  it('is off unless the build turns it on', () => {
    expect(imageViewerOn({})).toBe(false)
    expect(imageViewerOn({ VITE_FEATURE_IMAGE_VIEWER: 'on' })).toBe(true)
  })
})
