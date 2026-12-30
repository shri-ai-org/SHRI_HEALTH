import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// The front-office redesign's token sheet (VITE_FEATURE_FO_REDESIGN): every rule must sit under
// :root.fo-v2, a class only the switch adds, so with it off the front office looks as before.
describe('front-office redesign tokens', () => {
  it('scopes every rule of the token sheet to :root.fo-v2, so the flag-off look is unchanged', () => {
    const css = readFileSync(join(__dirname, '..', '..', 'front-office', 'src', 'styles', 'fo-v2.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
    const selectors = [...css.matchAll(/([^{}]+)\{/g)].flatMap((m) => (m[1] ?? '').split(',').map((s: string) => s.trim())).filter(Boolean)
    expect(selectors.length).toBeGreaterThan(5)
    for (const selector of selectors) expect(selector.startsWith(':root.fo-v2')).toBe(true)
    // No remote fonts and no visible gradient of its own.
    expect(css).not.toMatch(/@import|fonts\.googleapis|url\(/)
    expect(css.replace(/[^{}]+\{/g, '{')).not.toMatch(/radial-gradient|linear-gradient\(\s*\d+deg/)
  })
})
