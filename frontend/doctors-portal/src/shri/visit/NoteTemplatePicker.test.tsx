import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { NoteSection, NoteTemplate } from '../../../../src/api/generated/model'
import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { useClinical } from '../../../shri-health/clinical'
import { isTemplateLayout, layoutFrom, offersPrefill, smartHpOn, TEMPLATE_KEY_BY_CODE } from '../../../shri-health/noteTemplates'
import { NoteTemplatePicker } from './NoteTemplatePicker'
import { templateSeeds } from './VisitNote'

const loadNoteTemplates = vi.hoisted(() => vi.fn())
vi.mock('../../../shri-health/noteTemplates', async (actual) => ({ ...(await actual<object>()), loadNoteTemplates }))

const template = (id: string, code: string, name: string): NoteTemplate => ({ id, code, name, noteTypeLoinc: '34117-2', sections: [], active: true, createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z' })
const TEMPLATES = [template('t-soap', 'SOAP', 'SOAP note'), template('t-new', 'NEW-VISIT', 'New patient visit'), template('t-fu', 'FOLLOW-UP', 'Follow-up visit'), template('t-proc', 'PROCEDURE', 'Procedure note'), template('t-rad', 'RADIOLOGY', 'Radiology report')]

describe('the smart H&P rules (W14)', () => {
  it('is off unless the build turns it on', () => {
    expect(smartHpOn({})).toBe(false)
    expect(smartHpOn({ VITE_FEATURE_SMART_HP: 'on' })).toBe(true)
  })

  it('offers "Fill from the chart" for New patient visit and Annual physical only', () => {
    expect(offersPrefill('NEW-VISIT')).toBe(true)
    expect(offersPrefill('ANNUAL')).toBe(true)
    expect(offersPrefill('FOLLOW-UP')).toBe(false)
    expect(offersPrefill('SOAP')).toBe(false)
  })

  it('lays the note out in the template order and marks what came from the chart', () => {
    const section = (code: string, title: string, entrySource: NoteSection['entrySource'], required = false) => ({ id: code, code, title, text: '', required, entrySource }) as NoteSection
    const layout = layoutFrom([section('10154-3', 'Chief complaint', 'clinician', true), section('11348-0', 'Past medical history', 'imported'), section('99999-9', 'Unknown', 'clinician')], TEMPLATE_KEY_BY_CODE)
    expect(layout).toEqual([
      { key: 'chiefComplaint', title: 'Chief complaint', required: true, fromChart: false },
      { key: 'pastHistory', title: 'Past medical history', required: false, fromChart: true },
      // A code we don't know still shows, under the server's title, so nothing is signed unseen.
      { key: 'section:99999-9', title: 'Unknown', required: false, fromChart: false },
    ])
    expect(isTemplateLayout(layout)).toBe(true)
    expect(isTemplateLayout([{ key: 'section:99999-9', title: 'Unknown', required: false, fromChart: false }])).toBe(true)
    expect(isTemplateLayout([{ key: 'subjective', title: 'Subjective', required: true, fromChart: false }])).toBe(false)
    expect(templateSeeds(layout).map((s) => [s.key, s.label, s.optional, s.tag])).toEqual([
      ['chiefComplaint', 'Chief complaint', false, undefined],
      ['pastHistory', 'Past medical history', true, 'from the chart'],
      ['section:99999-9', 'Unknown', true, undefined],
    ])
  })

  it('shows every section of an Annual physical, immunizations included', () => {
    const codes = ['10154-3', '10164-2', '11348-0', '10160-0', '48765-2', '10187-3', '29545-1', '11369-6', '51847-2']
    const layout = layoutFrom(codes.map((code) => ({ id: code, code, title: code, text: '', required: false, entrySource: 'clinician' }) as NoteSection), TEMPLATE_KEY_BY_CODE)
    expect(layout).toHaveLength(codes.length)
    expect(layout.find((l) => l.title === '11369-6')?.key).toBe('immunizations')
  })
})

describe('NoteTemplatePicker', () => {
  const startNote = vi.fn()
  beforeEach(() => {
    startNote.mockReset().mockResolvedValue(undefined)
    useClinical.setState({ startNote })
    loadNoteTemplates.mockReset().mockResolvedValue(TEMPLATES)
  })
  afterEach(cleanup)

  it('lists the templates (not the procedure note or the radiology report), SOAP first chosen, no chart box for SOAP', async () => {
    render(<NoteTemplatePicker encounterId="e1" />)
    expect(((await screen.findByRole('radio', { name: 'SOAP note' })) as HTMLInputElement).checked).toBe(true)
    expect(screen.getAllByRole('radio')).toHaveLength(3)
    expect(screen.queryByRole('checkbox', { name: /Fill from the chart/ })).toBeNull()
  })

  it('sends prefillFromChart for New patient visit, on by default', async () => {
    render(<NoteTemplatePicker encounterId="e1" />)
    fireEvent.click(await screen.findByRole('radio', { name: 'New patient visit' }))
    expect((screen.getByRole('checkbox', { name: /Fill from the chart/ }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Start note' }))
    await waitFor(() => expect(startNote).toHaveBeenCalledWith('e1', 't-new', true))
  })

  it('leaves the chart out when the box is cleared', async () => {
    render(<NoteTemplatePicker encounterId="e1" />)
    fireEvent.click(await screen.findByRole('radio', { name: 'New patient visit' }))
    fireEvent.click(screen.getByRole('checkbox', { name: /Fill from the chart/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Start note' }))
    await waitFor(() => expect(startNote).toHaveBeenCalledWith('e1', 't-new', false))
  })

  it('says so when the note could not be started', async () => {
    startNote.mockRejectedValue(new Error('500'))
    render(<NoteTemplatePicker encounterId="e1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Start note' }))
    expect((await screen.findByRole('alert')).textContent).toContain("couldn't be started")
  })

  it('offers Retry when the templates fail to load', async () => {
    loadNoteTemplates.mockRejectedValueOnce(new Error('network'))
    render(<NoteTemplatePicker encounterId="e1" />)
    expect((await screen.findByRole('alert')).textContent).toContain("couldn't be loaded")
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('radio', { name: 'SOAP note' })).toBeTruthy()
  })

  it('shows nothing without permission to read the templates (the note starts as SOAP)', async () => {
    loadNoteTemplates.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'Forbidden', status: 403 } as never))
    const { container } = render(<NoteTemplatePicker encounterId="e1" />)
    await waitFor(() => expect(container.innerHTML).toBe(''))
  })

  it('has no axe violations', async () => {
    render(<NoteTemplatePicker encounterId="e1" />)
    fireEvent.click(await screen.findByRole('radio', { name: 'New patient visit' }))
    await waitFor(async () => expect(await axeViolations()).toEqual([]))
  })
})
