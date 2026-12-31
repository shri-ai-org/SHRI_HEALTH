import { describe, expect, it } from 'vitest'

import type { ImagingAnalysis } from '../../src/api/generated/model'
import { headMiddle, sidesOf } from './outlineSide'
import type { OutlineMeasures } from './outlineMeasures'
import { checked, comparedLine, compareWithReport, sideIn, sizeDiffers, sizeIn, tell, volumeIn, type OutlineSide } from './pathway'
import { impressionPoints, reportParts } from './reportText'
import type { Series } from './scanAi'

const bleed = (bleedVolumeMl: number) => ({ kind: 'bleed', findings: { bleedVolumeMl } }) as unknown as ImagingAnalysis
const check = (volume: number, impression: string, findings = '', side: OutlineSide = 'right', size?: [number, number, number]) => compareWithReport(bleed(volume), { impression, text: `Findings: ${findings}\n\nImpression: ${impression}` }, side, size)
/** "Side: Right | Right", with * where the row is marked as different. */
const rows = (c: ReturnType<typeof compareWithReport>) => c.rows.map((r) => `${r.differs ? '*' : ''}${r.label}: ${r.report} | ${r.ai}`)

describe('compareWithReport', () => {
  it('puts side, volume and size next to each other, and says what was compared and what was not looked at', () => {
    const c = check(37.5, 'Large acute hematoma, right temporal region.', 'Acute intraparenchymal hematoma in the right temporal region, 5.4 × 3.3 cm in the axial plane and 6.0 cm craniocaudal. It is irregular; measured volume 38 mL.', 'right', [5.13, 3.24, 5.6])
    expect(rows(c)).toEqual(['Side: Right | Right', 'Volume: 38 mL | 37.5 mL', 'Size: 5.4 × 3.3 × 6.0 cm | 5.1 × 3.2 × 5.6 cm'])
    expect(comparedLine(c)).toBe('Compared: side, volume and size only; thin bleeds can be missed. Not assessed: large vessel occlusion, midline shift, spread into the ventricles.')
  })

  it('marks only the rows that differ', () => {
    const c = check(60, 'Acute left putaminal hemorrhage, 3 x 2 x 2 cm, about 18 mL, without blood in the ventricles.', '', 'right', [6.1, 4, 5])
    expect(rows(c)).toEqual(['*Side: Left | Right', '*Volume: 18 mL | 60 mL', '*Size: 3 × 2 × 2 cm | 6.1 × 4.0 × 5.0 cm'])
    expect(rows(check(17, 'Acute left putaminal hemorrhage, about 18 mL.'))).toEqual(['*Side: Left | Right', 'Volume: 18 mL | 17 mL', 'Size: Not stated | Not measured'])
  })

  it('never compares what the report does not state', () => {
    const c = check(180.8, 'Acute bleed: blood filling all the ventricles, with blood around the brainstem.')
    expect(rows(c)).toEqual(['Side: Not stated | Right', 'Volume: Not stated | 180.8 mL', 'Size: Not stated | Not measured'])
    expect(comparedLine(c)).toMatch(/^Nothing could be compared; thin bleeds can be missed\./)
    expect(check(12.9, 'Acute bleed: one small, solid clot at the outer edge of the left temporal lobe.', '', 'left').compared).toEqual(['side'])
    expect(check(4, 'Normal study.').compared).toEqual([])
    // An outline in the middle is no difference.
    expect(rows(check(37, 'Right temporal hematoma.', '', 'unclear'))[0]).toBe('Side: Right | Not clear')
    expect(check(37, 'Right temporal hematoma.', '', 'unclear').compared).toEqual([])
  })

  it('marks a bleed only one of the two describes', () => {
    expect(rows(check(12.9, 'No acute intracranial hemorrhage.'))).toEqual(['*Bleed: None described | Outlined'])
    expect(rows(check(0, 'No acute infarct, hemorrhage or mass.'))).toEqual(['Bleed: None described | None outlined'])
    expect(rows(check(0, 'Right temporal hematoma.'))).toEqual(['*Bleed: Described | None outlined'])
    // Not ruled out: a new clause, or "no new".
    expect(check(30, 'No fracture, and a right temporal hematoma.').compared).toEqual(['side'])
    expect(check(30, 'No new hemorrhage around the right temporal hematoma.').compared).toEqual(['side'])
  })

  it('reads one size from a report, in two or three directions, and none when it gives several', () => {
    expect(sizeIn(['a clot, about 4 × 6 × 6 cm (38 mL)'])).toEqual([4, 6, 6])
    expect(sizeIn(['a lesion of 12 x 9 mm'])).toEqual([1.2, 0.9])
    expect(sizeIn(['2 x 1 cm on the right, 3 x 2 cm on the left'])).toBeUndefined()
    // More than 1 cm and more than 20% away, longest with longest whatever the order.
    expect(sizeDiffers([5.1, 3.2, 5.6], [4, 6, 6])).toBe(false)
    expect(sizeDiffers([5.1, 3.2, 5.6], [3.3, 6, 7.2])).toBe(true)
    expect(sizeDiffers([5.1, 3.2, 9], [5, 3])).toBe(false)
  })

  it('compares each perfusion volume with its own words', () => {
    const a = { kind: 'perfusion', findings: { coreVolumeMl: 12, atRiskVolumeMl: 80 } } as unknown as ImagingAnalysis
    const c = compareWithReport(a, { text: 'Findings: Perfusion: core 11 mL, penumbra 40 mL.', impression: undefined }, 'unclear')
    expect(rows(c)).toEqual(['Core volume: 11 mL | 12 mL', '*At-risk volume: 40 mL | 80 mL'])
    expect(comparedLine(c)).toBe('Compared: core volume and at-risk volume only; small areas can be missed. Not assessed: large vessel occlusion, midline shift, bleeding.')
  })

  it('compares a lung result by whether there is a nodule, never by number or size', () => {
    const lung = (impression: string, noduleCount?: number) => compareWithReport({ kind: 'lung', findings: { noduleCount } } as unknown as ImagingAnalysis, { impression, text: `Impression: ${impression}` }, 'unclear')
    const both = lung('Solid nodule in the right upper lobe, 8 mm.', 3)
    expect(rows(both)).toEqual(['Lung nodule: Described | 3 outlined'])
    expect(comparedLine(both)).toBe('Compared: whether there is a lung nodule only; number and sizes are not compared; small nodules can be missed, and sizes can measure too small. Not assessed: whether a nodule is cancer.')
    expect(rows(lung('No pulmonary nodules.', 2))).toEqual(['*Lung nodule: None described | 2 outlined'])
    expect(lung('No pulmonary nodules. Right thyroid nodule.', 0)).toMatchObject({ rows: [{ differs: false }], compared: ['lung nodule'] })
    expect(rows(lung('Solid nodule in the right upper lobe, 8 mm.', 0))).toEqual(['*Lung nodule: Described | None outlined'])
    expect(lung('Clear lungs.', 2).compared).toEqual([])
    expect(lung('Solid nodule in the right upper lobe.').compared).toEqual([])
  })

  it('takes "no nodule" from the findings when the impression says nothing about it', () => {
    // Maria Gonzalez's screening CT (31 Dec).
    const report = { impression: 'Lung-RADS 1: negative. Continue yearly screening.', text: 'Findings: The lungs are clear. No emphysema evident. No pulmonary nodule. No consolidation or pleural effusion.\n\nImpression: 1. Lung-RADS 1: negative. Continue yearly screening.' }
    const lung = (noduleCount: number) => compareWithReport({ kind: 'lung', findings: { noduleCount } } as unknown as ImagingAnalysis, report, 'unclear')
    expect(lung(0)).toMatchObject({ rows: [{ differs: false }], compared: ['lung nodule'] })
    expect(rows(lung(2))).toEqual(['*Lung nodule: None described | 2 outlined'])
    expect(rows(check(12.9, 'Old left infarct.', 'No hemorrhage.'))).toEqual(['*Bleed: None described | Outlined'])
    // A bleed in the impression still counts, whatever the findings rule out.
    expect(check(30, 'Right temporal hematoma.', 'No intraventricular hemorrhage.').compared).toEqual(['side'])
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

describe('sidesOf', () => {
  // A 20 x 4 head in columns 4 to 19 of a 24-wide frame: its middle is not the frame's.
  const rows = 4
  const columns = 24
  const image = { rows, columns, bits: 16, signed: true, slope: 1, intercept: 0, axial: true } as Series
  const pixels = new Uint8Array(new Int16Array(rows * columns).map((_, i) => (i % columns >= 4 && i % columns <= 19 ? 40 : -1000)).buffer)
  const outline = (on: number[]) => new Uint8Array(rows * columns).map((_, i) => (on.includes(i % columns) ? 1 : 0))
  const head = headMiddle(image, pixels)!
  it('counts from the middle of the head, not of the frame', () => {
    expect([[6, 7], [14, 15], [6, 7, 15, 16], [11, 12], [], [5, 6, 7, 8, 16]].map((c) => sidesOf([outline(c)], columns, head).side)).toEqual(['right', 'left', 'both', 'unclear', 'unclear', 'unclear'])
    expect(headMiddle({ ...image, axial: false }, pixels)).toBeUndefined()
  })
  it('counts every slice, not only the one with most on it', () => {
    // Most of one slice is on the right, but more of the whole is on the left.
    expect(sidesOf([outline([5, 6, 7]), outline([15, 16]), outline([15, 16])], columns, head)).toEqual({ side: 'both', rightShare: 3 / 7 })
  })
  it('gives no share when most of it is by the middle', () => {
    expect(sidesOf([outline([11, 12])], columns, head).rightShare).toBeUndefined()
  })
})

describe('tell', () => {
  const m: OutlineMeasures = { volumeMl: 37.55, areas: 8, specks: 41, largestMl: 32.51, sizeCm: [5.126, 3.242, 5.6], slices: 82, of: 166, largestSlice: 93, rightShare: 0.913, densityHu: 60.3 }
  const words = (t: ReturnType<typeof tell>) => [...t!.headline, ...t!.summary, ...t!.tiles.map((x) => `${x.label} ${x.value}`)].join(' ')

  it('says a bleed in fixed sentences from what was measured, from the whole outline', () => {
    const t = tell(bleed(37.546), 'right', m)!
    expect(t.headline).toEqual(['Bleed detected', 'Right side', '37.5 mL'])
    expect(t.summary).toEqual([
      'The AI outlined a bleed of 37.5 mL in 8 separate areas.',
      'The largest holds 32.5 mL and measures 5.1 × 3.2 × 5.6 cm (length × width × height).',
      '91% of the volume is on the right side and 9% on the left.',
      "The outline spans 82 of the scan's 166 slices and is largest on slice 94.",
      'The mean density of the largest area is 60 HU.',
      '41 specks under 0.1 mL are in the volume but not counted as areas.',
    ])
    expect(t.tiles.map((x) => x.value)).toEqual(['37.5 mL', 'Right', '8', '60 HU', '5.1 × 3.2 × 5.6 cm', '82 of 166', '94'])
  })

  it('leaves out what it does not know, and says a single area as one', () => {
    expect(tell(bleed(37.546), undefined, undefined)).toMatchObject({ headline: ['Bleed detected', '37.5 mL'], summary: ['The AI outlined a bleed of 37.5 mL.'] })
    const one = tell(bleed(4), 'left', { volumeMl: 4, areas: 1, specks: 0, largestMl: 4, slices: 9, of: 30, largestSlice: 11, rightShare: 0 })!
    expect(one.summary).toEqual(['The AI outlined a bleed of 4 mL in one area.', 'All of it is on the left side.', "The outline spans 9 of the scan's 30 slices and is largest on slice 12."])
    expect(tell({ kind: 'bleed' } as unknown as ImagingAnalysis, 'left', m)).toBeUndefined()
  })

  it('gives each other kind only what it measures', () => {
    const told = (kind: string, findings: object, measures?: OutlineMeasures) => tell({ kind, findings } as unknown as ImagingAnalysis, 'left', measures)!
    expect(told('ischemic', { lesionVolumeMl: 21.4 }, { ...m, areas: 1, densityHu: undefined }).headline).toEqual(['Ischemic lesion detected', 'Left side', '21.4 mL'])
    expect(words(told('ischemic', { lesionVolumeMl: 21.4 }, { ...m, densityHu: undefined }))).not.toMatch(/HU|density/)
    const perfusion = told('perfusion', { coreVolumeMl: 12, atRiskVolumeMl: 80 })
    expect(perfusion).toMatchObject({ headline: ['Perfusion change detected', 'Core 12 mL', 'At risk 80 mL'], outlined: false })
    const lung = told('lung', { noduleCount: 3, nodules: [{ number: 1, diameterMm: 15.2, volumeMl: 1.24 }, { number: 2, diameterMm: 9, volumeMl: 0.4 }] }, m)
    expect(lung.headline).toEqual(['3 lung nodules detected', 'Largest 15 mm'])
    expect(lung.summary.join(' ')).toBe('The AI outlined 3 nodules on this scan. The largest is 15 mm across at its longest and 1.2 mL in volume. The other is 9 mm across. The largest 2 of 3 are listed.')
    expect(words(lung)).not.toMatch(/HU|cancer|benign/)
  })

  it('never reads nothing outlined as nothing there', () => {
    expect(tell(bleed(0), 'unclear', undefined)).toMatchObject({ headline: ['No bleed outlined'], summary: ["The AI outlined nothing. This does not mean there isn't a bleed."], tiles: [] })
    expect(tell({ kind: 'lung', findings: { noduleCount: 0 } } as unknown as ImagingAnalysis, 'unclear', undefined)!.summary).toEqual(['The model outlined nothing. This does not mean there are no nodules.'])
  })

  it('names no lobe, age, severity or advice', () => {
    const all = [tell(bleed(37.5), 'right', m), tell({ kind: 'ischemic', findings: { lesionVolumeMl: 9 } } as unknown as ImagingAnalysis, 'both', m)].map(words).join(' ')
    expect(all).not.toMatch(/\b(lobe|temporal|acute|chronic|old|severe|large|small|should|recommend\w*|urgent|surgery)\b/i)
  })

  it('shows what was measured only when it adds up to the stored volume', () => {
    expect(checked(bleed(37.546), m)).toBe(m)
    expect(checked(bleed(50), m)).toBe('failed')
    expect(checked(bleed(37.5), 'failed')).toBe('failed')
    expect(checked({ kind: 'perfusion', findings: { coreVolumeMl: 1, atRiskVolumeMl: 36.5 } } as unknown as ImagingAnalysis, m)).toBe('failed')
  })
})
