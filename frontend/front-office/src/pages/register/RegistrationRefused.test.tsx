import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../shri-health/client'
import { RegisterFromPortalPage } from './RegisterFromPortalPage'

// The server refuses a field at the last step: the form goes back to it, marks it, keeps everything
// else, and can be sent again. Synthetic only (D12).
Element.prototype.scrollIntoView = vi.fn()

const submit = vi.hoisted(() => vi.fn())
vi.mock('../../../shri-health/registration', async (actual) => {
  const real = await actual<typeof import('../../../shri-health/registration')>()
  return {
    ...real,
    basicInfoErrors: () => ({}),
    loadPayers: () => Promise.resolve([]),
    loadProviders: () => Promise.reject(new Error('down')),
    loadConsentRequirements: () => Promise.resolve([{ id: 'c-1', title: 'Financial policy', version: '1' }]),
    submitRegistration: submit,
  }
})
afterEach(cleanup)

async function toReview(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getAllByLabelText(/First name/i)[0]!, 'Ramona')
  await user.click(screen.getByRole('button', { name: 'Next' }))
  expect(await screen.findByText(/providers could not be loaded/)).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Skip' }))
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Next' }))
}

describe('a registration the server refuses', () => {
  it('goes to the refused field with its message, keeps the rest, and clears it once changed', async () => {
    const error = new ApiError({ type: 'about:blank', title: 'x', status: 422, code: 'validation-failed', errors: [{ in: 'body', pointer: '/phones/0/number', code: 'invalid-format' }] })
    submit.mockImplementation((_form: unknown, submission: unknown) => Promise.resolve({ kind: 'failed', step: 'patient', error, submission }))
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <RegisterFromPortalPage />
      </MemoryRouter>,
    )
    await toReview(user)
    await user.click(screen.getByRole('button', { name: 'Done' }))
    const phone = await waitFor(() => {
      const el = document.getElementById('reg-phoneNo') as HTMLInputElement
      expect(el.getAttribute('aria-invalid')).toBe('true')
      return el
    })
    await waitFor(() => expect(document.activeElement).toBe(phone))
    expect(screen.getByText('Check the phone number')).toBeTruthy()
    expect(screen.getByText(/The patient was not registered: Phone number: .* Then choose “Back to finish”\./)).toBeTruthy()
    expect((screen.getAllByLabelText(/First name/i)[0] as HTMLInputElement).value).toBe('Ramona')
    await user.type(phone, '6175550188')
    expect(screen.queryByText('Check the phone number')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Back to finish' }))
    expect(screen.getByRole('button', { name: 'Done' })).toBeTruthy()
  })

  it('explains a failure no field explains, where the desk is', async () => {
    submit.mockImplementation((_form: unknown, submission: unknown) => Promise.resolve({ kind: 'failed', step: 'patient', error: new ApiError({ type: 'about:blank', title: 'x', status: 500, code: 'internal-error' }), submission }))
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <RegisterFromPortalPage />
      </MemoryRouter>,
    )
    await toReview(user)
    await user.click(screen.getByRole('button', { name: 'Done' }))
    expect(await screen.findByText(/The patient was not registered: Something went wrong on the server\. Try again/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Done' })).toBeTruthy()
  })
})
