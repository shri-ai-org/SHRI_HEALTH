import { act, cleanup, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import axe from 'axe-core'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PATIENTS } from '@/data/kit'

import { ApiDicomStudy } from '../src/shri/imaging/viewer/ApiDicomStudy'

import type { StudyRead } from './imagingStudies'

// The image viewer page (S-15-04 with ?dicom=1, D132): the study in the viewer's frame, its research-use
// notice when an AI outline exists (D133), no image credit (those are on the Credits page), and nothing for a study that isn't
// this patient's. Plain stand-ins for the data layer; opaque IDs, synthetic data only.
const reads = vi.hoisted(() => ({ value: null as StudyRead | null }))
vi.mock('./imagingStudies', async (actual) => ({ ...(await actual<object>()), useImagingStudy: () => reads.value }))
// The stroke analyses under the viewer have their own tests (strokeAnalyses.test.ts).
vi.mock('../src/shri/imaging/StrokeAnalyses', () => ({ StrokeAnalyses: () => null }))

const patientId = PATIENTS[0]!.id
const study = {
  id: 'study-1', patientId, facilityId: 'f1', status: 'available', modalities: ['CT', 'SEG'], description: 'CT head without contrast',
  startedAt: '2026-12-16T08:00:00Z', seriesCount: 2, instanceCount: 167, studyInstanceUid: '2.25.123', dicomwebRoot: '/api/v1/imaging-studies/study-1/dicomweb',
  attribution: { text: 'Example collection, CC BY 4.0', license: 'CC-BY-4.0' },
}
const outline = { id: 'an1', imagingStudyId: 'study-1', status: 'succeeded', requestedAt: '2026-12-16T09:00:00Z', overlaySeriesUid: '2.25.9', researchUseNotice: 'Research use only, not for diagnosis.' }

async function show(read: StudyRead, forPatient = patientId) {
  reads.value = read
  await act(async () => {
    render(createElement(MemoryRouter, null, createElement(ApiDicomStudy, { patientId: forPatient, imagingStudyId: 'study-1' })))
  })
}
afterEach(() => cleanup())

/** axe as src/test/axe.ts runs it, but without entering the viewer's frame (jsdom has no frame window). */
async function axeOutsideFrames(): Promise<string[]> {
  const result = await axe.run(document.body, {
    iframes: false,
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    rules: { 'color-contrast': { enabled: false } },
  })
  return result.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)
}

describe('the image viewer page', () => {
  it('shows the study in the viewer frame, with opaque IDs only in its address and no image credit', async () => {
    await show({ state: 'ready', study } as never)
    const frame = screen.getByTitle('Image viewer: CT head without contrast')
    expect(frame.getAttribute('src')).toMatch(/viewer\/viewer\?imagingStudyId=study-1&StudyInstanceUIDs=2\.25\.123$/)
    expect(document.body.textContent).not.toContain('CC BY')
    expect(document.body.textContent).not.toContain('Research use only')
    expect(await axeOutsideFrames()).toEqual([])
  })

  it('opens at the top of the page, wherever the list was scrolled to', async () => {
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    await show({ state: 'ready', study } as never)
    expect(scrollTo).toHaveBeenCalledWith(0, 0)
    scrollTo.mockRestore()
  })

  it('says "Research use only, not for diagnosis." over the AI outline when the study has one', async () => {
    await show({ state: 'ready', study, outline } as never)
    expect(document.body.textContent).toContain('AI outline')
    expect(document.body.textContent).toContain('Research use only, not for diagnosis.')
  })

  it('shows nothing of a study that is not this patient’s, or that the role may not open', async () => {
    await show({ state: 'ready', study } as never, PATIENTS[1]!.id)
    expect(screen.queryByTitle(/Image viewer/)).toBeNull()
    cleanup()
    await show({ state: 'not-found' })
    expect(screen.queryByTitle(/Image viewer/)).toBeNull()
    cleanup()
    await show({ state: 'denied' })
    expect(screen.queryByTitle(/Image viewer/)).toBeNull()
  })
})
