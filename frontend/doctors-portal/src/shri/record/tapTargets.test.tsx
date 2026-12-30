import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { TextLink } from './bits'

afterEach(cleanup)

// Live test 28 Dec: at 390 the chart's "See all" links were 28 px tall. Below 1024 they are 44 px.
describe('the chart’s text links', () => {
  it('are 44 px tall below 1024 and keep their 28 px look above it', () => {
    render(<TextLink>See all</TextLink>)
    const link = screen.getByRole('button', { name: 'See all' })
    expect(link.className).toContain('h-[28px]')
    expect(link.className).toContain('max-[1023px]:h-[44px]')
  })
})
