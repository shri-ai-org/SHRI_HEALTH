import { describe, expect, it } from 'vitest'

import type { PatientOverview } from '../../src/api/generated/model'
import { conceptText, latest, overviewLines, summary, trendTitle, worsening } from './overview'

const base: PatientOverview = { patientId: 'p1', generatedAt: '2026-12-21T17:00:00Z', trends: [], unavailable: [] }

describe('patient overview lines (#635 Stage 2)', () => {
  it('names a concept by text, then a coding display, then its code', () => {
    expect(conceptText({ text: 'Hypertension' })).toBe('Hypertension')
    expect(conceptText({ codings: [{ system: 's', code: 'I10' }, { system: 's', code: 'X', display: 'Essential hypertension' }] })).toBe('Essential hypertension')
    expect(conceptText({ codings: [{ system: 's', code: 'I10' }] })).toBe('I10')
  })

  it('leaves out entered-in-error entries and marks parts the server could not read', () => {
    const o = {
      ...base,
      unavailable: ['visits'],
      problems: [
        { id: 'a', patientId: 'p1', code: { text: 'Hypertension' }, verificationStatus: 'confirmed', entrySource: 'clinician', recordedAt: '2026-01-01T00:00:00Z' },
        { id: 'b', patientId: 'p1', code: { text: 'Wrong' }, verificationStatus: 'entered-in-error', entrySource: 'clinician', recordedAt: '2026-01-01T00:00:00Z' },
      ],
    } as PatientOverview
    const lines = overviewLines(o)
    expect(lines.problems).toEqual(['Hypertension'])
    expect(lines.visits).toBeUndefined()
    expect(summary(lines.visits, 'No past visits')).toBe('Not available for your role')
  })

  it('summarizes the first two items, then a count', () => {
    expect(summary([], 'None recorded')).toBe('None recorded')
    expect(summary(['A', 'B', 'C', 'D'], '')).toBe('A, B, +2')
  })

  it('shows the newest reading, with a blood pressure pair', () => {
    const point = { source: 'vital-sign', recordId: 'r', unit: 'mmHg' } as const
    const t = { kind: 'vital-sign', code: '85354-9', display: 'BP', unit: 'mmHg', points: [
      { ...point, effectiveAt: '2026-06-01T00:00:00Z', value: '150', secondValue: '92' },
      { ...point, effectiveAt: '2026-12-01T00:00:00Z', value: '142', secondValue: '88' },
    ] } as unknown as Parameters<typeof latest>[0]
    expect(latest(t)).toBe('142/88 mmHg')
    expect(latest({ ...t, points: [] })).toBe('No readings')
  })
  it('marks a trend that moved the bad way since the reading before, and lists dated readings newest first', () => {
    const pt = (value: string, effectiveAt: string) => ({ value, effectiveAt, unit: '%', source: 'lab-result', recordId: 'r' })
    const t = (code: string, a: string, b: string) => ({ kind: 'lab', code, display: code, unit: '%', points: [pt(a, '2026-06-01T17:00:00Z'), pt(b, '2026-12-01T17:00:00Z')] }) as unknown as Parameters<typeof worsening>[0]
    expect(worsening(t('4548-4', '7.1', '7.8'))).toBe(true) // A1c up
    expect(worsening(t('13457-7', '118', '82'))).toBe(false) // LDL down
    expect(worsening(t('33914-3', '78', '71'))).toBe(true) // eGFR down
    expect(worsening(t('4548-4', '7.8', '7.8'))).toBe(false)
    expect(trendTitle(t('4548-4', '7.1', '7.8')).split('\n')[0]).toMatch(/2026: 7\.8 %$/)
  })
  it('says a part is not available for the role, care gaps included, rather than none', () => {
    const o = { ...base, unavailable: ['care-gaps'], careGaps: [] } as PatientOverview
    const lines = overviewLines(o)
    expect(lines.careGaps).toBeUndefined()
    expect(summary(lines.careGaps, 'No open care gaps')).toBe('Not available for your role')
    expect(summary(overviewLines({ ...base, careGaps: [] }).careGaps, 'No open care gaps')).toBe('No open care gaps')
  })
})
