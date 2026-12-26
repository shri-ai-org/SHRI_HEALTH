// @vitest-environment node
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

// Read from disk, as tokens.test.ts reads index.css: the test run doesn't process CSS imports.
const css = readFileSync(new URL('./sessionPages.css', import.meta.url), 'utf8')

/** The colour a rule of sessionPages.css sets for `property`. */
function colour(selector: string, property: string): string {
  const block = new RegExp(`(?:^|\\n)${selector.replace(/[.]/g, '\\.')}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? ''
  const value = new RegExp(`(?:^|[;\\s])${property}:\\s*(#[0-9a-f]{6})`, 'i').exec(block)?.[1]
  if (!value) throw new Error(`${selector} sets no ${property}`)
  return value
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}

const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi! + 0.05) / (lo! + 0.05)
}

describe('the pages shown before the app (#635 0.3)', () => {
  const card = colour('.shri-ended-card', 'background')

  it('keep their text above WCAG AA on their own white card', () => {
    expect(card).toBe('#ffffff')
    expect(contrast(colour('.shri-ended-title', 'color'), card)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(colour('.shri-ended-text', 'color'), card)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(colour('.shri-ended-note', 'color'), card)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(colour('.shri-ended-link', 'color'), card)).toBeGreaterThanOrEqual(4.5)
  })

  it('draw "Sign in" as a solid button whose text and edge stand out', () => {
    const button = colour('.shri-ended-button', 'background')
    expect(contrast(colour('.shri-ended-button', 'color'), button)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(button, card)).toBeGreaterThanOrEqual(3)
    expect(contrast(colour('.shri-ended-button:hover', 'background'), card)).toBeGreaterThanOrEqual(3)
  })

  it('stay light in dark mode, so the browser never paints white text on them', () => {
    expect(css).toMatch(/\.shri-ended-card\s*\{[^}]*color-scheme:\s*light/)
  })
})
