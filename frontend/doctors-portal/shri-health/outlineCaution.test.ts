import { describe, expect, it } from 'vitest'

import { OUTLINE_CAUTION, outlineCaution } from '../src/shri/imaging/ScanSlices'

const UID = '2.25.94754453985907733050745137262999769556'
const stored = { precomputed: true, findings: { bleedVolumeMl: 37.55 } }

describe('the caution under the outline', () => {
  it('says what was seen only on the stored result it was written for', () => {
    expect(outlineCaution(UID, stored)).toContain('about 5 of the 37.5 mL')
  })

  it('never says it on a new run, another volume, another scan or no result', () => {
    expect(outlineCaution(UID, { ...stored, precomputed: false })).toBe(OUTLINE_CAUTION)
    expect(outlineCaution(UID, { precomputed: true, findings: { bleedVolumeMl: 36.1 } })).toBe(OUTLINE_CAUTION)
    expect(outlineCaution('2.25.1', stored)).toBe(OUTLINE_CAUTION)
    expect(outlineCaution(UID)).toBe(OUTLINE_CAUTION)
  })
})
