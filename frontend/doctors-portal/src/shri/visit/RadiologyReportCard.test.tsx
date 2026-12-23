import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { NoteSection } from '../../../../src/api/generated/model'
import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { AiFeatureDown } from '../../../shri-health/aiStatus'
import { useClinical } from '../../../shri-health/clinical'
import { layoutFrom, radiologyReportOn, TEMPLATE_KEY_BY_CODE, templateNotesOn } from '../../../shri-health/noteTemplates'
import { RadiologyReportCard } from './RadiologyReportCard'

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

describe('the radiology report rules (W13)', () => {
  it('is off unless the build turns it on, and turns template notes on', () => {
    expect(radiologyReportOn({})).toBe(false)
    expect(radiologyReportOn({ VITE_FEATURE_RADIOLOGY_REPORT: 'on' })).toBe(true)
    expect(templateNotesOn({ VITE_FEATURE_RADIOLOGY_REPORT: 'on' })).toBe(true)
    expect(templateNotesOn({})).toBe(false)
  })

  it('lays the report out as the template has it', () => {
    const section = (code: string, title: string, required: boolean) => ({ id: code, code, title, text: '', required, entrySource: 'ai' }) as unknown as NoteSection
    const layout = layoutFrom(
      [section('55111-9', 'Exam', true), section('18785-6', 'Reason for study', false), section('18834-2', 'Comparison', false), section('18782-3', 'Findings', true), section('19005-8', 'Impression', true)],
      TEMPLATE_KEY_BY_CODE,
    )
    expect(layout.map((l) => [l.key, l.required])).toEqual([
      ['exam', true],
      ['studyReason', false],
      ['comparison', false],
      ['findings', true],
      ['impression', true],
    ])
  })
})

describe('RadiologyReportCard', () => {
  const draftWithAi = vi.fn()
  beforeEach(() => {
    draftWithAi.mockReset().mockResolvedValue(['findings', 'impression'])
    useClinical.setState({ draftWithAi })
  })
  afterEach(cleanup)

  const dictate = (text: string) => fireEvent.change(screen.getByLabelText(/Your read/), { target: { value: text } })

  it('drafts from the dictation with the RADIOLOGY template', async () => {
    render(<RadiologyReportCard encounterId="e1" />)
    const button = screen.getByRole('button', { name: 'Draft report' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    dictate('CT head without contrast. No acute hemorrhage. Impression: normal study.')
    fireEvent.click(button)
    await waitFor(() => expect(draftWithAi).toHaveBeenCalledWith('e1', 'CT head without contrast. No acute hemorrhage. Impression: normal study.', { templateCode: 'RADIOLOGY' }))
  })

  it('keeps the dictation and says why when drafting is off', async () => {
    draftWithAi.mockRejectedValue(new AiFeatureDown('AI drafting is turned off for this practice.'))
    render(<RadiologyReportCard encounterId="e1" />)
    dictate('Chest X-ray, two views. Clear lungs.')
    fireEvent.click(screen.getByRole('button', { name: 'Draft report' }))
    expect((await screen.findByRole('alert')).textContent).toBe('AI drafting is turned off for this practice.')
    expect((screen.getByLabelText(/Your read/) as HTMLTextAreaElement).value).toBe('Chest X-ray, two views. Clear lungs.')
  })

  it('says "Not available for your role" on 403', async () => {
    draftWithAi.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'Forbidden', status: 403 } as never))
    render(<RadiologyReportCard encounterId="e1" />)
    dictate('Chest X-ray, two views. Clear lungs.')
    fireEvent.click(screen.getByRole('button', { name: 'Draft report' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Not available for your role.')
  })

  it('has no axe violations', async () => {
    render(<RadiologyReportCard encounterId="e1" />)
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
