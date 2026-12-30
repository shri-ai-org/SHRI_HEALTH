// D146: the hints in the doctors' portal's fields never say "example" or call anything a demo. A page scan misses them
// while a form is closed, so this reads the source. "e.g." marks a hint, so a grey "500 mg" never looks like a dose.
import { describe, expect, it } from 'vitest'

const BANNED = /\b(synthetic|demo|samples?|examples?|simulated|illustrative|artificial|precomputed)\b/i
const sources = import.meta.glob<string>('../src/shri/**/*.tsx', { query: '?raw', import: 'default', eager: true })

const hints = Object.entries(sources).filter(([f]) => !f.includes('.test.') && !f.includes('/dev/'))
  .flatMap(([f, text]) => [...text.matchAll(/[pP]laceholder=(?:"([^"]*)"|\{([^}]*)\})/g)].map((m) => ({ file: f, hint: m[1] ?? m[2] ?? '' })))

describe('field hints (D146)', () => {
  it('are found in the source', () => { expect(hints.length).toBeGreaterThan(30) })
  it('use none of the words the screens leave out', () => { expect(hints.filter((h) => BANNED.test(h.hint))).toEqual([]) })
  it('mark a hinted amount with "e.g.", so it never looks like a dose already entered', () => {
    expect(hints.filter((h) => /\d ?(mg|mcg|g|mL|units?|tablets?)\b/i.test(h.hint) && !h.hint.includes('e.g.'))).toEqual([])
  })
})
