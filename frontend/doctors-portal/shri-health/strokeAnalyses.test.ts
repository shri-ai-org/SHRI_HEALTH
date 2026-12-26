import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { StrokeAnalyses } from '../src/shri/imaging/StrokeAnalyses'
import { ANALYSIS_POLL_MS, kindsFor, loadStudyAnalyses, runtimeText, strokeAnalysesOn } from './imagingAnalyses'

// A study's stroke analyses (D133, D137; #635 Stage 3): the list, the run buttons, the research-use
// notice that hides the values until a clinician acknowledges it, and the server's findings card shown
// as sent. Plain stand-ins for the generated client; opaque IDs and synthetic values only.
let listAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 200, data: { items: [] } })
let createAnswer: () => Promise<unknown> = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'queued' } })
let ackAnswer: (id: string) => Promise<unknown> = () => Promise.reject(new Error('unset'))
const calls: string[] = []
vi.mock('../../src/api/generated/endpoints/ai/ai', () => ({
  listImagingAnalyses: (params: { imagingStudyId: string }) => {
    calls.push(`list ${params.imagingStudyId}`)
    return listAnswer()
  },
  createImagingAnalysis: (body: { imagingStudyId: string; kind: string }, headers: Record<string, string>) => {
    calls.push(`create ${body.imagingStudyId} ${body.kind} ${headers['Idempotency-Key'] ? 'key' : 'no-key'}`)
    return createAnswer()
  },
  acknowledgeImagingAnalysis: (id: string) => {
    calls.push(`acknowledge ${id}`)
    return ackAnswer(id)
  },
}))
let permissions = new Set(['imaging-analyses:read', 'imaging-analyses:create'])
vi.mock('./opd', () => ({ hasPermission: (p: string) => permissions.has(p) }))

const apiError = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const NOTICE = 'Research use only, not for diagnosis.'
const by = { id: 'u1', displayName: 'Dr Test Doctor' }
const base = { imagingStudyId: 's1', patientId: 'p1', precomputed: false, requestedBy: by, researchUseNotice: NOTICE }
const card = {
  template: 'ct-bleed-1',
  title: 'Shri AI Stroke Pathway: CT bleed',
  lines: [{ measure: 'bleed-volume', label: 'Bleed volume', valueMl: 37.55, text: 'Bleed volume: 37.6 mL' }],
  largeVesselOcclusion: 'not-assessed',
  limits: ['Thin or spread-out bleeds may be missed.'],
  credits: ['Bleed outline by TotalSegmentator, open source'],
}
const done = (extra: object = {}) => ({
  ...base, id: 'a1', kind: 'bleed', status: 'succeeded', requestedAt: '2026-12-21T10:00:00Z', completedAt: '2026-12-21T10:09:00Z',
  model: { name: 'TotalSegmentator cerebral_bleed', version: '2.18.0', license: 'Apache-2.0' }, runtimeSeconds: 501,
  findings: { bleedVolumeMl: 37.55 }, findingsCard: card, overlaySeriesUid: '2.25.9', ...extra,
})
const list = (...items: unknown[]) => () => Promise.resolve({ status: 200, data: { items } })
const show = (modalities = ['CT']) => render(createElement(StrokeAnalyses, { imagingStudyId: 's1', modalities }))
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

beforeEach(() => {
  vi.stubEnv('VITE_FEATURE_STROKE_ANALYSES', 'on')
  calls.length = 0
  permissions = new Set(['imaging-analyses:read', 'imaging-analyses:create'])
  listAnswer = list()
  createAnswer = () => Promise.resolve({ status: 202, data: { id: 'op1', status: 'queued' } })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

describe('the flag', () => {
  it('is off unless the build sets VITE_FEATURE_STROKE_ANALYSES=on', () => {
    expect(strokeAnalysesOn({})).toBe(false)
    expect(strokeAnalysesOn({ VITE_FEATURE_STROKE_ANALYSES: 'true' })).toBe(false)
    expect(strokeAnalysesOn({ VITE_FEATURE_STROKE_ANALYSES: 'on' })).toBe(true)
  })

  it('with the flag off, a study shows no stroke analysis and nothing is read', () => {
    vi.stubEnv('VITE_FEATURE_STROKE_ANALYSES', '')
    const { container } = render(createElement(StrokeAnalyses, { imagingStudyId: 's1', modalities: ['CT'] }))
    expect(container.textContent).toBe('')
    expect(calls).toEqual([])
  })
})

describe('the data layer', () => {
  it('offers bleed and perfusion on a CT and the ischemic lesion on an MRI', () => {
    expect(kindsFor(['CT', 'SEG'])).toEqual(['bleed', 'perfusion'])
    expect(kindsFor(['MR'])).toEqual(['ischemic'])
    expect(kindsFor(['US'])).toEqual([])
    expect(runtimeText(501)).toBe('8 min 21 s')
    expect(runtimeText(45)).toBe('45 s')
    expect(runtimeText(600)).toBe('10 min')
  })

  it('lists newest first, and hides the feature for a switched-off role or clinic, never an error', async () => {
    listAnswer = list(done({ id: 'old', requestedAt: '2026-12-20T10:00:00Z' }), done({ id: 'new', requestedAt: '2026-12-21T10:00:00Z' }))
    const read = await loadStudyAnalyses('s1')
    expect(read.state === 'ready' && read.items.map((a) => a.id)).toEqual(['new', 'old'])
    for (const e of [apiError(403, 'permission-denied'), apiError(409, 'feature-disabled'), apiError(503, 'service-unavailable')]) {
      listAnswer = () => Promise.reject(e)
      expect(await loadStudyAnalyses('s1')).toEqual({ state: 'hidden' })
    }
    listAnswer = () => Promise.reject(apiError(500, 'internal-error'))
    await expect(loadStudyAnalyses('s1')).rejects.toThrow()
  })
})

describe('StrokeAnalyses', () => {
  it('shows nothing to a role the feature is off for', async () => {
    listAnswer = () => Promise.reject(apiError(403, 'permission-denied'))
    const { container } = show()
    await settle()
    expect(container.textContent).toBe('')
  })

  it('keeps the values hidden until the doctor acknowledges the research-use notice', async () => {
    listAnswer = list(done())
    ackAnswer = (id) => Promise.resolve({ status: 200, data: done({ id, acknowledgedAt: '2026-12-21T10:12:00Z', acknowledgedBy: by }) })
    show()
    await settle()
    expect(screen.getByText(NOTICE)).toBeTruthy()
    expect(screen.queryByText('Bleed volume: 37.6 mL')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'I understand: show the result' }))
    await settle()
    expect(calls).toContain('acknowledge a1')
    expect(screen.getByText('Shri AI Stroke Pathway: CT bleed')).toBeTruthy()
    expect(screen.getByText('Bleed volume: 37.6 mL')).toBeTruthy()
    expect(screen.getByText('Large vessel occlusion: not assessed')).toBeTruthy()
    expect(screen.getByText('Thin or spread-out bleeds may be missed.')).toBeTruthy()
    expect(screen.getByText('Bleed outline by TotalSegmentator, open source')).toBeTruthy()
    expect(screen.getByText(/TotalSegmentator cerebral_bleed 2\.18\.0 \(Apache-2\.0\) · ran 8 min 21 s · acknowledged .* by Dr Test Doctor/)).toBeTruthy()
    expect(screen.getByText(NOTICE)).toBeTruthy() // the notice stays with the result
  })

  it('lets a nurse read results but never run or acknowledge them', async () => {
    permissions = new Set(['imaging-analyses:read'])
    listAnswer = list(done(), done({ id: 'a2', kind: 'perfusion', acknowledgedAt: '2026-12-21T10:12:00Z', acknowledgedBy: by, findingsCard: { ...card, title: 'Perfusion card' } }))
    show()
    await settle()
    expect(screen.queryByRole('button', { name: /Run .* analysis/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'I understand: show the result' })).toBeNull()
    expect(screen.getByText('A doctor acknowledges it first; then the result shows here.')).toBeTruthy()
    expect(screen.getByText('Perfusion card')).toBeTruthy()
  })

  it('shows a reader nothing on a study with no analyses', async () => {
    permissions = new Set(['imaging-analyses:read'])
    const { container } = show()
    await settle()
    expect(container.textContent).toBe('')
  })

  it('labels a result computed ahead of time "Precomputed"', async () => {
    listAnswer = list(done({ precomputed: true, acknowledgedAt: '2026-12-21T10:12:00Z' }))
    show()
    await settle()
    expect(screen.getByText('Precomputed')).toBeTruthy()
  })

  it('runs an analysis, then reads the list again every 15 seconds while it is pending', async () => {
    show(['CT'])
    await settle()
    expect(screen.getByText('No analysis has been run on this study.')).toBeTruthy()
    vi.useFakeTimers()
    listAnswer = list({ ...base, id: 'a3', kind: 'bleed', status: 'queued', requestedAt: '2026-12-21T11:00:00Z' })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Run bleed analysis' }))
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(calls).toContain('create s1 bleed key')
    expect(screen.getByRole('button', { name: 'Bleed: in progress' })).toHaveProperty('disabled', true)
    expect(screen.getByText('Waiting its turn: one imaging job runs at a time.')).toBeTruthy()
    const before = calls.filter((c) => c.startsWith('list')).length
    listAnswer = list(done({ id: 'a3', requestedAt: '2026-12-21T11:00:00Z' }))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ANALYSIS_POLL_MS)
    })
    expect(calls.filter((c) => c.startsWith('list')).length).toBe(before + 1)
    expect(screen.getByText('Done')).toBeTruthy()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ANALYSIS_POLL_MS * 2)
    })
    expect(calls.filter((c) => c.startsWith('list')).length).toBe(before + 1) // nothing pending: no more reads
  })

  it('says why a run was refused: the wrong study, or no model on this server', async () => {
    show(['CT'])
    await settle()
    createAnswer = () => Promise.reject(apiError(409, 'invalid-state-transition'))
    fireEvent.click(screen.getByRole('button', { name: 'Run perfusion analysis' }))
    await settle()
    expect(screen.getByText('A perfusion analysis needs a head CT with a perfusion series.')).toBeTruthy()
    createAnswer = () => Promise.reject(apiError(503, 'service-unavailable'))
    fireEvent.click(screen.getByRole('button', { name: 'Run bleed analysis' }))
    await settle()
    expect(screen.getByText("Bleed analysis isn't available on this server.")).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Run bleed analysis' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Run perfusion analysis' })).toBeTruthy()
  })

  it('offers only the ischemic lesion on an MRI, and a failure gives its reason', async () => {
    listAnswer = list(done({ id: 'a4', kind: 'ischemic', status: 'failed', findingsCard: undefined, failureReason: 'A model gave no prediction, so the run stopped.' }))
    show(['MR'])
    await settle()
    expect(screen.getByRole('button', { name: 'Run ischemic lesion analysis' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Run bleed analysis' })).toBeNull()
    expect(screen.getByText('A model gave no prediction, so the run stopped.')).toBeTruthy()
  })
})
