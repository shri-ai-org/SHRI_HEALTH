import { describe, expect, it } from 'vitest'

import css from './tokens.css?raw'

// Live test 28 Dec: "Switch to dark theme" left the page backdrop light grey (#cbd0db).
const value = (selector: string, name: string) => {
  const block = css.slice(css.indexOf(`${selector} {`))
  return block.slice(0, block.indexOf('}')).match(new RegExp(`${name}:\\s*([^;]+);`))?.[1]?.trim()
}

describe('page backdrop', () => {
  it('is the dark surface in the dark theme', () => {
    expect(value("html.shri-active[data-theme='dark']", '--page-bg')).toBe(value("html[data-theme='dark'] .shri-root", '--surface'))
  })
})
