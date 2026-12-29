import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

import { describe, expect, it } from 'vitest'

// The MA rooming workflow says "Complete rooming" and "Ready for clinician" (Minalini, 29 Dec), never
// "Mark roomed" or the status "Roomed". Comments are stripped first. The backend's `roomed` value and the
// code names (markRoomed) stay. The doctors' portal says "Ready" (Vimal, 8181040529).
const ROOT = join(__dirname, '..', '..')
const DIRS = ['front-office/src', 'front-office/shri-health', 'src/features', 'src/design-system', 'doctors-portal/src', 'doctors-portal/shri-health']
const OLD = /Mark (as )?roomed|marked roomed|['"`>]\s*Roomed\b|^\s*Roomed\b|Waiting or roomed|\} roomed/

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (name === 'node_modules' || name === 'generated') return []
    if (statSync(path).isDirectory()) return files(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

function withoutComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
}

describe('the rooming wording', () => {
  it('never shows "Mark roomed" or the status "Roomed"', () => {
    const hits = DIRS.flatMap((d) => files(join(ROOT, d))).flatMap((path) =>
      withoutComments(readFileSync(path, 'utf8'))
        .split('\n')
        .filter((line) => OLD.test(line))
        .map((line) => `${relative(ROOT, path)}: ${line.trim().slice(0, 80)}`),
    )
    expect(hits).toEqual([])
  })
})
