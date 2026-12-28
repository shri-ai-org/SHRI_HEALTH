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

// Vimal (review of 4a6a43f1): scan the front office's source so "Teleconsult" can't come back in shown text.
// The stored values ('Teleconsult', 'Outpatient + Teleconsult', 'Teleconsult only') stay; consultationTypeLabel shows them.
const sources = import.meta.glob(['../src/**/*.{ts,tsx}', './**/*.{ts,tsx}', '!../src/**/*.test.{ts,tsx}', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>

describe('front office source', () => {
  it('has no shown text that says teleconsult', () => {
    const found: string[] = []
    for (const [file, text] of Object.entries(sources)) {
      const code = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/.*$/gm, '')
      // Drop the stored values in quotes, then any word that still starts with "teleconsult" is shown text.
      const rest = code.replace(/(['"])(Teleconsult|Outpatient \+ Teleconsult|Teleconsult only)\1/g, '')
      for (const line of rest.split('\n')) if (/(?<![A-Za-z_$])Teleconsult|\b(a|an|any|no|the|offer|offers) teleconsults?\b/.test(line)) found.push(`${file}: ${line.trim()}`)
    }
    expect(found).toEqual([])
  })
})
