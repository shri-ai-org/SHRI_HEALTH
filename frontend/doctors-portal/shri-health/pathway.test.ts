import { describe, expect, it } from 'vitest'

import type { ImagingAnalysis } from '../../src/api/generated/model'
import { outlineSide } from './outlineSide'
import { comparedLine, compareWithReport, sideIn, volumeIn, type OutlineSide } from './pathway'
import { impressionPoints, reportParts } from './reportText'
import type { Series } from './scanAi'

const bleed = (bleedVolumeMl: number) => ({ kind: 'bleed', findings: { bleedVolumeMl } }) as unknown as ImagingAnalysis
const check = (volume: number, impression: string, findings = '', side: OutlineSide = 'right') => compareWithReport(bleed(volume), { impression, text: `Findings: ${findings}\n\nImpression: ${impression}` }, side)

describe('compareWithReport', () => {
  it('finds no difference when side and volume agree, and says what was compared', () => {
    const c = check(37.5, 'Large acute hematoma, right temporal region.', 'Acute intraparenchymal hematoma in the right temporal region, 5.4 × 3.3 cm in the axial plane. It is irregular; measured volume 38 mL.')
    expect(c.differences).toEqual([])
    expect(comparedLine(c)).toBe('Compared: bleed side and volume only; thin bleeds can be missed.')
  })

  it('lists a different side and a different volume', () => {
    const c = check(60, 'Acute left putaminal hemorrhage, about 18 mL, without blood in the ventricles.')
    expect(c.differences).toEqual(['Side: on the left in the report, on the right in the AI outline.', 'Bleed volume: 18 mL in the report, 60 mL by the AI.'])
  })

  it('never says "no differences" for what the report does not state', () => {
    const c = check(180.8, 'Acute bleed: blood filling all the ventricles, with blood around the brainstem.')
    expect(c.compared).toEqual([])
    expect(comparedLine(c)).toBe("Nothing could be compared; the report doesn't give one side; the report gives no single bleed volume; thin bleeds can be missed.")
    const one = check(12.9, 'Acute bleed: one small, solid clot at the outer edge of the left temporal lobe.', '', 'left')
    expect(comparedLine(one)).toBe('Compared: bleed side only; the report gives no single bleed volume; thin bleeds can be missed.')
    expect(check(4, 'Normal study.').compared).toEqual([])
    expect(check(37, 'Right temporal hematoma.', '', 'unclear').compared).toEqual([])
  })

  it('names a bleed only one of the two describes', () => {
    expect(check(12.9, 'No acute intracranial hemorrhage.').differences).toEqual(['The report describes no bleed; the AI outlined 12.9 mL.'])
    expect(check(0, 'No acute infarct, hemorrhage or mass.').differences).toEqual([])
    expect(check(0, 'Right temporal hematoma.').differences).toEqual(['The report describes a bleed; the AI outlined none.'])
    // Not ruled out: a new clause, or "no new".
    expect(check(30, 'No fracture, and a right temporal hematoma.').compared).toEqual(['bleed side'])
    expect(check(30, 'No new hemorrhage around the right temporal hematoma.').compared).toEqual(['bleed side'])
  })

  it('compares each perfusion volume with its own words', () => {
    const a = { kind: 'perfusion', findings: { coreVolumeMl: 12, atRiskVolumeMl: 80 } } as unknown as ImagingAnalysis
    const c = compareWithReport(a, { text: 'Findings: Perfusion: core 11 mL, penumbra 40 mL.', impression: undefined }, 'unclear')
    expect(c.differences).toEqual(['At-risk volume: 40 mL in the report, 80 mL by the AI.'])
    expect(comparedLine(c)).toBe('Compared: core volume and at-risk volume only; small areas can be missed.')
  })

  it('compares a lung result by whether there is a nodule, never by number or size', () => {
    const lung = (impression: string, noduleCount?: number) => compareWithReport({ kind: 'lung', findings: { noduleCount } } as unknown as ImagingAnalysis, { impression, text: `Impression: ${impression}` }, 'unclear')
    const both = lung('Solid nodule in the right upper lobe, 8 mm.', 3)
    expect(both.differences).toEqual([])
    expect(comparedLine(both)).toBe('Compared: whether there is a lung nodule only; number and sizes are not compared; small nodules can be missed, and sizes can measure too small.')
    expect(lung('No pulmonary nodules.', 2).differences).toEqual(['The report describes no lung nodule; the AI outlined 2.'])
    expect(lung('No pulmonary nodules. Right thyroid nodule.', 0)).toMatchObject({ differences: [], compared: ['whether there is a lung nodule'] })
    expect(lung('Solid nodule in the right upper lobe, 8 mm.', 0).differences).toEqual(['The report describes a lung nodule; the AI outlined none.'])
    expect(lung('Clear lungs.', 2).compared).toEqual([])
    expect(lung('Solid nodule in the right upper lobe.').compared).toEqual([])
  })

  it('takes "no nodule" from the findings when the impression says nothing about it', () => {
    // Maria Gonzalez's screening CT (31 Dec).
    const report = { impression: 'Lung-RADS 1: negative. Continue yearly screening.', text: 'Findings: The lungs are clear. No emphysema evident. No pulmonary nodule. No consolidation or pleural effusion.\n\nImpression: 1. Lung-RADS 1: negative. Continue yearly screening.' }
    const lung = (noduleCount: number) => compareWithReport({ kind: 'lung', findings: { noduleCount } } as unknown as ImagingAnalysis, report, 'unclear')
    expect(lung(0)).toMatchObject({ differences: [], compared: ['whether there is a lung nodule'], notCompared: [] })
    expect(lung(2).differences).toEqual(['The report describes no lung nodule; the AI outlined 2.'])
    expect(check(12.9, 'Old left infarct.', 'No hemorrhage.').differences).toEqual(['The report describes no bleed; the AI outlined 12.9 mL.'])
    // A bleed in the impression still counts, whatever the findings rule out.
    expect(check(30, 'Right temporal hematoma.', 'No intraventricular hemorrhage.').compared).toEqual(['bleed side'])
  })

  it('reads one side and one volume, or none', () => {
    expect(['more on the right', 'both side fissures, more on the right', 'midline clot into the left ventricle', 'right and left', 'right clot, no midline shift'].map((t) => sideIn([t]))).toEqual(['right', 'both', undefined, undefined, 'right'])
    expect([volumeIn(['clot of 38 mL']), volumeIn(['38 mL and later 20 mL']), volumeIn(['glucose 5 mL/min'])]).toEqual([38, undefined, undefined])
  })
})

describe('reportParts', () => {
  it('splits a report at its headings and loses nothing', () => {
    expect(reportParts('Technique: CT.\n\nFindings: A clot.\nSecond line.\n\nFindings: More.\n\nCritical result: Called at 11:52.\n\nImpression: 1. One.')).toEqual({ Technique: 'CT.', Findings: 'A clot.\nSecond line.\n\nMore.', 'Critical result': 'Called at 11:52.', Impression: '1. One.' })
    expect(reportParts('Plain words with no heading.')).toEqual({ Findings: 'Plain words with no heading.' })
  })
  it('numbers the impression once', () => {
    expect(impressionPoints('1. A 5.4 cm clot. 2. No aneurysm.')).toEqual(['A 5.4 cm clot.', 'No aneurysm.'])
    expect(impressionPoints('A clot of 5. No more.\nSecond.')).toEqual(['A clot of 5. No more.', 'Second.'])
  })
})

describe('outlineSide', () => {
  // A 20 x 4 head in columns 4 to 19 of a 24-wide frame: its middle is not the frame's.
  const rows = 4
  const columns = 24
  const image = { rows, columns, bits: 16, signed: true, slope: 1, intercept: 0, axial: true } as Series
  const pixels = new Uint8Array(new Int16Array(rows * columns).map((_, i) => (i % columns >= 4 && i % columns <= 19 ? 40 : -1000)).buffer)
  const outline = (on: number[]) => new Uint8Array(rows * columns).map((_, i) => (on.includes(i % columns) ? 1 : 0))
  it('counts from the middle of the head, not of the frame', () => {
    expect([[6, 7], [14, 15], [6, 7, 15, 16], [11, 12], [], [5, 6, 7, 8, 16]].map((c) => outlineSide(image, pixels, outline(c)))).toEqual(['right', 'left', 'both', 'unclear', 'unclear', 'unclear'])
    expect(outlineSide({ ...image, axial: false }, pixels, outline([6]))).toBe('unclear')
  })
})
