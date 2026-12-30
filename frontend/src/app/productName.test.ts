import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

import { describe, expect, it } from 'vitest'

// The product is shown as "Shri-AI Health" (Minalini, 29 Dec). This scan keeps the old name out of shown text in
// all three apps and the design system. Comments are stripped first, so a note about the old name is fine.
// Identifiers stay as they are (SHRI_HEALTH, shri-health, the sh- tokens).
const ROOT = join(__dirname, '..', '..')
const DIRS = ['src', 'front-office/src', 'front-office/shri-health', 'doctors-portal/src', 'doctors-portal/shri-health', 'e2e']
const PAGES = ['index.html', 'portal.html', 'front-office/index.html', 'doctors-portal/index.html']
const OLD = /Shri Health|SHRI HEALTH|SHRI Health|Shri health|Shri-Health/
// Kept on purpose: the speech service's model id is compared and sent with dictated text, not shown as a name.
const KEPT = [/STREAM_MODEL = 'Shri Health speech service'/]

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (name === 'node_modules' || name === 'generated') return []
    if (statSync(path).isDirectory()) return files(path)
    return /\.(tsx?|html)$/.test(name) ? [path] : []
  })
}

function withoutComments(source: string): string {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
}

describe('the product name', () => {
  it('is never shown as "Shri Health"', () => {
    const all = [...DIRS.flatMap((d) => files(join(ROOT, d))), ...PAGES.map((p) => join(ROOT, p))].filter((p) => p !== __filename)
    const hits = all.flatMap((path) =>
      withoutComments(readFileSync(path, 'utf8'))
        .split('\n')
        .filter((line) => OLD.test(line) && !KEPT.some((k) => k.test(line)))
        .map((line) => `${relative(ROOT, path)}: ${line.trim().slice(0, 80)}`),
    )
    expect(hits).toEqual([])
  })
})
