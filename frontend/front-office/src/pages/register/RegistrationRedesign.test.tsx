import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PatientSearch } from '../../components/patient/PatientSearch'
import { RegisterFromPortalPage } from './RegisterFromPortalPage'

// The redesign (VITE_FEATURE_FO_REDESIGN on): registration keeps its steps, checks and buttons;
// only the sections are grouped and the action bar sticks. Synthetic only.
vi.mock('../../../shri-health/foRedesign', () => ({ foRedesignOn: () => true }))
vi.mock('../../../shri-health/registration', async (actual) => ({
  ...(await actual<object>()),
  hasErrors: () => false,
  loadPayers: () => Promise.resolve([]),
  loadProviders: () => Promise.resolve([{ value: 'p-1', label: 'Dr. Test Provider' }]),
  loadConsentRequirements: () => Promise.resolve([]),
}))

afterEach(cleanup)

function open() {
  const user = userEvent.setup()
  const view = render(
    <MemoryRouter>
      <RegisterFromPortalPage />
    </MemoryRouter>,
  )
  return { user, ...view }
}

describe('registration, redesigned', () => {
  it('groups each section under its own heading and keeps the fields in it', () => {
    open()
    const demographics = screen.getByRole('region', { name: 'Demographics' })
    expect(demographics.querySelector('input, select')).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Emergency Contact' })).toBeTruthy()
  })

  it('keeps Cancel and Next in a bar that sticks to the bottom, and Next still moves on', async () => {
    const { user } = open()
    const nextButton = screen.getByRole('button', { name: 'Next' })
    const bar = nextButton.closest('.sticky')
    expect(bar).toBeTruthy()
    expect(bar?.querySelector('button')?.textContent).toBe('Cancel')
    await user.click(nextButton)
    expect(screen.getByLabelText('Language')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Previous' }).closest('.sticky')).toBeTruthy()
  })
})

describe('a second patient search on a page', () => {
  it('leaves the "/" key to the app bar’s search', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <PatientSearch mode="navigate" shortcut={false} />
      </MemoryRouter>,
    )
    await user.keyboard('/')
    expect(document.activeElement).toBe(document.body)
  })

  it('the app bar’s search still takes "/"', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <PatientSearch mode="navigate" />
      </MemoryRouter>,
    )
    await user.keyboard('/')
    expect(document.activeElement?.tagName).toBe('INPUT')
  })
})
