import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'

import { CreditsPage, IMAGE_CREDITS, sourceUrl } from './CreditsPage'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('Credits page (Vimal, 30 Dec)', () => {
  it('names every image source with its license, and offers the source code', async () => {
    vi.stubGlobal('__BUILD_COMMIT__', 'f038254b')
    render(<MemoryRouter><CreditsPage /></MemoryRouter>)
    expect(screen.getByRole('heading', { level: 1, name: 'Credits' })).toBeTruthy()
    for (const c of IMAGE_CREDITS) {
      expect(screen.getByText(c.who)).toBeTruthy()
      expect(c.licenseUrl).toMatch(/^https:\/\/creativecommons\.org\//)
    }
    expect(screen.getByRole('link', { name: 'Source code' }).getAttribute('href')).toBe('https://github.com/shri-ai-org/SHRI_HEALTH/tree/f038254b')
    expect(sourceUrl('unknown')).toBe('https://github.com/shri-ai-org/SHRI_HEALTH')
    expect(document.body.textContent).toContain('This material contains content from LOINC®')
    expect(await axeViolations()).toEqual([])
  })
})
