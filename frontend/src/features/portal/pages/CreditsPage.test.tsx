import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { axeViolations } from '../../../test/axe'
import { PortalRouter } from '../router'
import { CreditsPage } from './CreditsPage'

describe('Credits page', () => {
  it('names the page and offers the source code of the running build', async () => {
    render(
      <PortalRouter>
        <CreditsPage />
      </PortalRouter>,
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Credits' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Source code' })).toHaveAttribute('href', '/source.tar.gz')
    expect(await axeViolations()).toEqual([])
  })
})
