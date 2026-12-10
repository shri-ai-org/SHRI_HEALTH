import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { RegisterFromPortalPage } from './RegisterFromPortalPage'

// Bugs 2 and 3: a page with a mandatory field never moves on while it is empty, and Register waits
// for consent. Lists load empty; one synthetic consent requirement. Synthetic only (D12).
Element.prototype.scrollIntoView = vi.fn()

let basicValid = false
vi.mock('../../../shri-health/registration', async (actual) => {
  const real = await actual<typeof import('../../../shri-health/registration')>()
  return {
    ...real,
    basicInfoErrors: (...args: Parameters<typeof real.basicInfoErrors>) => (basicValid ? {} : real.basicInfoErrors(...args)),
    loadPayers: () => Promise.resolve([]),
    loadProviders: () => Promise.resolve([]),
    loadConsentRequirements: () => Promise.resolve([{ id: 'c-1', title: 'Financial policy', version: '1' }]),
  }
})

afterEach(() => {
  cleanup()
  basicValid = false
})

function open() {
  const user = userEvent.setup()
  render(
    <MemoryRouter>
      <RegisterFromPortalPage />
    </MemoryRouter>,
  )
  return user
}

describe('registration rules', () => {
  it('Next on an empty mandatory page stays, shows the errors, and focuses the first invalid field', async () => {
    const user = open()
    expect(screen.queryByRole('button', { name: 'Skip' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    const first = screen.getAllByLabelText(/First name/i)[0]!
    expect(first.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getAllByRole('alert').length).toBeGreaterThan(0)
    await waitFor(() => expect(document.activeElement).toBe(first))
    // Still on Basic Information: no Skip, and Next is never silently disabled.
    expect(screen.queryByRole('button', { name: 'Skip' })).toBeNull()
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(false)
    expect(await axeViolations()).toEqual([])
  })

  it('Consent Forms has no Skip and holds Register until the consent is ticked', async () => {
    basicValid = true
    const user = open()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Skip' }))
    expect(screen.getByText('Financial Policy')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Skip' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    const consent = screen.getByRole('checkbox')
    expect(consent.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText('The patient must agree to the consents before registering.')).toBeTruthy()
    await user.click(consent)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.queryByText('Financial Policy')).toBeNull()
  })
})
