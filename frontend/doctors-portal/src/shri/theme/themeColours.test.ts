/**
 * Every colour a doctors' portal screen names in a class must exist in this portal's theme (#635 0.4).
 *
 * Tailwind writes no CSS for a colour its theme doesn't define, so a class such as `bg-brand` or
 * `text-ink-subtle` (the shared design system's names, not this portal's) silently does nothing:
 * the follow-up screen's button was white text with no background. This test reads the class
 * strings of every screen under src/shri and fails on a colour that is neither one of the
 * portal's `sh-` tokens (theme/tokens.css), nor Tailwind's own palette, nor an arbitrary value.
 */
import { describe, expect, it } from 'vitest'

// Every screen's source, read by Vite (no file system access needed); tests are left out.
const SOURCES = import.meta.glob<string>(['../**/*.tsx', '!../**/*.test.tsx'], { query: '?raw', import: 'default', eager: true })

const PALETTE = new Set(
  ('white black transparent current inherit slate gray zinc neutral stone red orange amber yellow lime green ' +
    'emerald teal cyan sky blue indigo violet purple fuchsia pink rose').split(' '),
)
// Utilities that share a colour prefix but take no colour.
const NOT_COLOUR = new Set(
  ('xs sm base lg xl 2xl 3xl 4xl 5xl 6xl 7xl 8xl 9xl left right center justify start end wrap nowrap balance pretty ' +
    'clip ellipsis none solid dashed dotted double hidden collapse separate spacing inset fixed local scroll repeat ' +
    'no cover contain auto top bottom origin linear radial conic blend x y t b l r s e').split(' '),
)
const UTILITY = /(?:^|:)(text|bg|border|ring|fill|stroke|divide|placeholder|decoration|caret|accent)-([a-z][a-z0-9-]*)$/

/** The class strings of a file: className="…", className={`…`} and the strings inside cn(…) and cva(…). */
function classStrings(source: string): string[] {
  const out: string[] = []
  for (const m of source.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)) out.push(m[1] ?? m[2] ?? '')
  for (const m of source.matchAll(/\b(?:cn|cva|clsx)\(([^)]*)\)/g)) {
    for (const s of m[1].matchAll(/'([^']*)'|"([^"]*)"|`([^`]*)`/g)) out.push(s[1] ?? s[2] ?? s[3] ?? '')
  }
  return out
}

function unknownColours(classes: string): string[] {
  return classes.split(/\s+/).filter((token: string) => {
    const m = UTILITY.exec(token.replace(/\/\d+$/, ''))
    if (!m) return false
    const name = m[2]
    const head = name.split('-')[0]
    return !(name.startsWith('sh-') || PALETTE.has(head) || NOT_COLOUR.has(name) || NOT_COLOUR.has(head) || /^\d/.test(name))
  })
}

describe("the doctors' portal theme", () => {
  it('defines every colour a screen uses in its classes', () => {
    const found = Object.entries(SOURCES).flatMap(([path, source]) =>
      classStrings(source).flatMap((classes) => unknownColours(classes).map((token) => `${path}: ${token}`)),
    )
    expect(Object.keys(SOURCES).length).toBeGreaterThan(100)
    expect(found).toEqual([])
  })

  it('catches a colour from another app’s design system', () => {
    expect(unknownColours('rounded bg-brand px-3 text-white')).toEqual(['bg-brand'])
    expect(unknownColours('text-sm text-ink-subtle hover:bg-sh-hover')).toEqual(['text-ink-subtle'])
    expect(unknownColours('bg-sh-primary text-sh-on-primary border-red-500/40 text-[13px] text-sm')).toEqual([])
  })
})
