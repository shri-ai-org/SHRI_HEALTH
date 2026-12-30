import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'

import { CreditsPage, IMAGE_CREDITS } from './CreditsPage'

afterEach(() => { cleanup() })

describe('Credits page (Vimal, 30 Dec)', () => {
  it('names every image source with its license, and offers the source code', async () => {
    render(<MemoryRouter><CreditsPage /></MemoryRouter>)
    expect(screen.getByRole('heading', { level: 1, name: 'Credits' })).toBeTruthy()
    for (const c of IMAGE_CREDITS) {
      expect(screen.getByText(c.who)).toBeTruthy()
      expect(c.licenseUrl).toMatch(/^https:\/\/creativecommons\.org\//)
    }
    expect(screen.getByRole('link', { name: 'Source code' }).getAttribute('href')).toBe('/source.tar.gz')
    expect(document.body.textContent).toContain('This material contains content from LOINC®')
    expect(await axeViolations()).toEqual([])
  })
})
