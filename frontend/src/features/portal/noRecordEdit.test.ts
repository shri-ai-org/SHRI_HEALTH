import { describe, expect, it } from 'vitest'

// Vimal's review, 8 Dec: editing a stored registration is for the front office only. The patient
// portal asks for changes (a change request the desk reviews); it never edits the record itself.
const SOURCES = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>

describe('the patient portal', () => {
  it('has no direct edit of the patient record and no "Edit details" option', () => {
    const files = Object.keys(SOURCES)
    expect(files.length).toBeGreaterThan(10)
    const offenders = files.filter((f) => /\bupdatePatient\b|Edit details/.test(SOURCES[f]!))
    expect(offenders).toEqual([])
  })
})
