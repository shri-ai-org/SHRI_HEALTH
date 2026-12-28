import { describe, expect, it } from 'vitest'

import { consultationTypeLabel } from '../src/utils/consultationType'

// Vimal 8146244042: "Teleconsult" reads "Video visit" everywhere on screen; stored values stay as they are.
describe('consultation type on screen', () => {
  it('never says Teleconsult', () => {
    expect(consultationTypeLabel('Teleconsult only')).toBe('Video visits only')
    expect(consultationTypeLabel('Outpatient + Teleconsult')).toBe('In person and video visits')
    expect(consultationTypeLabel('Outpatient')).toBe('In person')
  })
})
