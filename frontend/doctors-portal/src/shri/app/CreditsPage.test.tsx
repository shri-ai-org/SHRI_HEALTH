import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import * as shared from '../../../../src/lib/credits'
import { axeViolations } from '../../../../src/test/axe'

import { CreditsPage, IMAGE_CREDITS, SOFTWARE_CREDITS, SOURCE_CODE_URL } from './CreditsPage'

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
  it('lists the same credits and source link as the other two apps', () => {
    expect(IMAGE_CREDITS).toEqual(shared.IMAGE_CREDITS)
    expect(SOFTWARE_CREDITS).toEqual(shared.SOFTWARE_CREDITS)
    expect(SOURCE_CODE_URL).toBe(shared.SOURCE_CODE_URL)
  })
})
