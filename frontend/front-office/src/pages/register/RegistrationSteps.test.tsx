import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { RegisterFromPortalPage } from './RegisterFromPortalPage'

// Vimal's review of 8 Dec: language starts as English, the provider starts empty, Skip on the
// all-optional pages (clears and moves on), and never on Consent Forms. The page's own checks are
// passed here so Next moves on; the lists load empty. Synthetic only.
vi.mock('../../../shri-health/registration', async (actual) => ({
  ...(await actual<object>()),
  hasErrors: () => false,
  loadPayers: () => Promise.resolve([]),
  loadProviders: () => Promise.resolve([{ value: 'p-1', label: 'Dr. Test Provider' }]),
  loadConsentRequirements: () => Promise.resolve([]),
}))

const PAGES = ['Basic Information', 'Choices', 'Additional Information', 'Medication and Allergy', 'Past Medical History', 'Family History', 'Social Medical History', 'Surgical History', 'Hospitalization/Procedure', 'Consent Forms']

afterEach(cleanup)

async function open() {
  const user = userEvent.setup()
  const view = render(
    <MemoryRouter>
      <RegisterFromPortalPage />
    </MemoryRouter>,
  )
  return { user, ...view }
}
const next = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Next' }))
const skip = () => screen.queryByRole('button', { name: 'Skip' })

describe('registration steps', () => {
  it('starts with English as the language and no provider chosen', async () => {
    const { user } = await open()
    await next(user)
    expect((screen.getByLabelText('Language') as HTMLSelectElement).value).toBe('en')
    expect((screen.getByLabelText('Provider') as HTMLSelectElement).value).toBe('')
  })

  it('offers Skip only on the all-optional pages, never on Basic Information or Consent Forms', async () => {
    const { user } = await open()
    const withSkip: string[] = []
    for (const [index, title] of PAGES.entries()) {
      if (skip()) withSkip.push(title)
      if (index < PAGES.length - 1) await next(user)
    }
    expect(withSkip).toEqual(PAGES.slice(1, 9))
    // The last page reached is Consent Forms, and it has no Skip.
    expect(screen.getAllByText('Consent Forms').length).toBeGreaterThan(0)
    expect(skip()).toBeNull()
  })

  it('Skip clears the page and jumps over the optional pages to Consent Forms', async () => {
    const { user, container } = await open()
    for (let i = 0; i < 3; i++) await next(user)
    const info = () => container.querySelector<HTMLTextAreaElement>('#reg-medicationInfo')!
    await user.type(info(), 'Synthetic note')
    expect(info().value).toBe('Synthetic note')
    await user.click(skip()!)
    expect(container.querySelector('#reg-medicationInfo')).toBeNull()
    expect(screen.getByText('Financial Policy')).toBeTruthy()
    expect(skip()).toBeNull()
    // Back through the skipped pages to the one that was cleared.
    for (let i = 0; i < 6; i++) await user.click(screen.getByRole('button', { name: 'Previous' }))
    expect(info().value).toBe('')
  })

  it('Skip from the first optional page also lands on Consent Forms', async () => {
    const { user } = await open()
    await next(user)
    await user.click(skip()!)
    expect(screen.getByText('Financial Policy')).toBeTruthy()
  })
})
