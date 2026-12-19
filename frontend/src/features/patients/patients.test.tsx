import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../api/client'
import { ToastProvider } from '../../design-system'
import { axeViolations } from '../../test/axe'
import { json, problem, serve } from '../../test/fakeServer'
import { PatientPage } from './PatientPage'
import { criteriaProblem, PatientSearchPage } from './PatientSearchPage'
import { RegisterPatientPage } from './RegisterPatientPage'
import { RegisterPrefillProvider } from './registerPrefill'

// Synthetic data only.

const summary = (n: number) => ({
  id: `00000000-0000-4000-8000-00000000000${n}`,
  name: { given: ['Ana'], family: `Testperson${n}` },
  birthDate: '1984-07-19',
  gender: 'female',
  mrn: `SH-${1000 + n}`,
  phoneLast4: '0123',
  restricted: n === 2,
  active: true,
})

const patient = {
  ...summary(1),
  id: '00000000-0000-4000-8000-0000000000aa',
  mrn: 'SH-2001',
  name: { given: ['Ana'], family: 'Testperson' },
  createdAt: '2026-10-24T12:00:00Z',
  updatedAt: '2026-10-24T12:00:00Z',
}

/** The patient page also lists appointments, insurance and the portal account; these tests don't look at them. */
const noCoverages = {
  [`GET /api/v1/patients/${patient.id}/coverages?limit=100`]: [() => json(200, { items: [] })],
  [`GET /api/v1/patients/${patient.id}/portal-account`]: [() => json(200, { patientId: patient.id, status: 'none' })],
  [`GET /api/v1/appointments?patientId=${patient.id}&limit=100`]: [() => json(200, { items: [] })],
  'GET /api/v1/booking/facilities?limit=100': [() => json(200, { items: [] })],
  'GET /api/v1/booking/appointment-types?limit=100': [() => json(200, { items: [] })],
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      { path: '/patients/search', element: <PatientSearchPage /> },
      { path: '/patients/new', element: <RegisterPatientPage /> },
      { path: '/patients/:patientId', element: <PatientPage /> },
    ],
    { initialEntries: [path] },
  )
  render(
    <ToastProvider>
      <RegisterPrefillProvider>
        <RouterProvider router={router} />
      </RegisterPrefillProvider>
    </ToastProvider>,
  )
  return router
}

beforeEach(() => setCsrfToken('tok'))
afterEach(() => {
  setCsrfToken(null)
  vi.unstubAllGlobals()
})

describe('criteriaProblem', () => {
  const form = { family: '', given: '', birthDate: '', phone: '', mrn: '' }
  it('accepts one exact identifier or two criteria', () => {
    expect(criteriaProblem({ ...form, mrn: 'SH-1' })).toBeNull()
    expect(criteriaProblem({ ...form, phone: '+16175550123' })).toBeNull()
    expect(criteriaProblem({ ...form, family: 'Te', birthDate: '1984-07-19' })).toBeNull()
  })
  it('refuses one name alone, a one-letter last name and half-typed values', () => {
    expect(criteriaProblem({ ...form, family: 'Testperson' })).toMatch(/two of/)
    expect(criteriaProblem({ ...form, family: 'T', given: 'Ana' })).toMatch(/2 letters/)
    expect(criteriaProblem({ ...form, birthDate: null })).toMatch(/MM\/DD\/YYYY/)
    expect(criteriaProblem({ ...form, phone: null })).toMatch(/10-digit/)
  })
})

describe('PatientSearchPage', () => {
  it('checks the criteria before calling the server', async () => {
    const user = userEvent.setup()
    serve({})
    renderAt('/patients/search')
    await user.type(screen.getByLabelText('Last name'), 'Testperson')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(screen.getByRole('alert')).toHaveTextContent('two of: last name, first name, date of birth')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('sends criteria in the body, lists results with masked phones and loads more', async () => {
    const user = userEvent.setup()
    const server = serve({
      'POST /api/v1/patients/search': [() => json(200, { items: [summary(1), summary(2)], nextCursor: 'c2' }), () => json(200, { items: [summary(3)] })],
    })
    renderAt('/patients/search')
    await user.type(screen.getByLabelText('Last name'), 'Testperson')
    await user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984')
    await user.click(screen.getByRole('button', { name: 'Search' }))

    const table = await screen.findByRole('table', { name: /Search results: 2\+ patients/ })
    expect(within(table).getByRole('link', { name: 'Testperson1, Ana' })).toHaveAttribute('href', '/patients/00000000-0000-4000-8000-000000000001')
    expect(within(table).getAllByText('Restricted')).toHaveLength(1)
    expect(within(table).getAllByText('(•••) •••-0123')).toHaveLength(2)
    expect(await axeViolations()).toEqual([])

    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByRole('table', { name: 'Search results: 3 patients' })).toBeInTheDocument()
    const [first, second] = server.bodies('POST /api/v1/patients/search')
    expect(first?.body).toEqual({ criteria: { family: 'Testperson', birthDate: '1984-07-19' }, limit: 25 })
    expect(second?.body).toEqual({ criteria: { family: 'Testperson', birthDate: '1984-07-19' }, limit: 25, cursor: 'c2' })
  })

  it('shows a refused search in plain words', async () => {
    const user = userEvent.setup()
    serve({ 'POST /api/v1/patients/search': [() => problem(422, 'business-rule-violation', { requestId: 'r-1' })] })
    renderAt('/patients/search')
    await user.type(screen.getByLabelText('MRN'), 'SH-1')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByText('Reference: r-1')).toBeInTheDocument()
  })

  it('hands the typed name and date of birth to registration in memory, once, never in the URL or history', async () => {
    const user = userEvent.setup()
    serve({})
    const router = renderAt('/patients/search')
    await user.type(screen.getByLabelText('Last name'), 'Testperson')
    await user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984')
    await user.click(screen.getByRole('button', { name: 'Register new patient' }))
    expect(router.state.location.pathname).toBe('/patients/new')
    expect(router.state.location.search).toBe('')
    expect(router.state.location.state).toBeNull()
    expect(screen.getByLabelText(/Last name/)).toHaveValue('Testperson')
    expect(screen.getByRole('textbox', { name: /Date of birth/ })).toHaveValue('07/19/1984')

    // Used once: opening the form again starts empty.
    await act(() => router.navigate('/patients/search'))
    await act(() => router.navigate('/patients/new'))
    expect(screen.getByLabelText(/Last name/)).toHaveValue('')
  })
})

// The practice's consent requirements (D59, D120): two required, one optional, one inactive. Synthetic.
const REQUIREMENTS = [
  { id: '00000000-0000-4000-8000-00000000c001', kind: 'treatment', title: 'Consent to treatment', policyVersion: '2026-10', required: true, active: true },
  { id: '00000000-0000-4000-8000-00000000c002', kind: 'privacy-notice', title: 'Acknowledgement of the privacy notice', policyVersion: '2026-09', required: true, active: true },
  { id: '00000000-0000-4000-8000-00000000c003', kind: 'telehealth', title: 'Consent to telehealth', policyVersion: '2026-10', required: false, active: true },
  { id: '00000000-0000-4000-8000-00000000c004', kind: 'treatment', title: 'Old consent to treatment', policyVersion: '2025-01', required: true, active: false },
]
const CONSENTS_KEY = 'GET /api/v1/consent-requirements?limit=100'
const consentsOk = { [CONSENTS_KEY]: [() => json(200, { items: REQUIREMENTS })] }
const WORDING = 'The patient agrees to: consent to treatment; acknowledgement of the privacy notice'

describe('RegisterPatientPage', () => {
  async function fillRequired(user: ReturnType<typeof userEvent.setup>, agree = true) {
    await user.type(screen.getByLabelText(/First name/), 'Ana')
    await user.type(screen.getByLabelText(/Last name/), 'Testperson')
    await user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984')
    if (agree) await user.click(await screen.findByRole('checkbox', { name: WORDING }))
  }

  it('requires name and date of birth before sending', async () => {
    const user = userEvent.setup()
    const server = serve({ ...consentsOk })
    renderAt('/patients/new')
    await screen.findByRole('checkbox', { name: WORDING })
    await user.click(screen.getByRole('button', { name: 'Register patient' }))
    expect(screen.getByLabelText(/First name/)).toBeInvalid()
    expect(screen.getByLabelText(/Last name/)).toBeInvalid()
    expect(screen.getByRole('textbox', { name: /Date of birth/ })).toBeInvalid()
    expect(server.calls()).toEqual([CONSENTS_KEY])
    expect(await axeViolations()).toEqual([])
  })

  it('registers with an Idempotency-Key and opens the new chart', async () => {
    const user = userEvent.setup()
    const server = serve({
      ...consentsOk,
      'POST /api/v1/patients': [() => json(201, patient)],
      [`GET /api/v1/patients/${patient.id}`]: [() => json(200, patient)],
      ...noCoverages,
    })
    const router = renderAt('/patients/new')
    await fillRequired(user)
    await user.type(screen.getByLabelText('Phone'), '6175550123')
    expect(screen.getByLabelText('Phone type')).toHaveValue('mobile')
    await user.click(screen.getByRole('button', { name: 'Register patient' }))

    expect(await screen.findByRole('heading', { name: 'Ana Testperson' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe(`/patients/${patient.id}`)
    expect(screen.getByText('Patient registered. MRN SH-2001')).toBeInTheDocument()
    const [sent] = server.bodies('POST /api/v1/patients')
    expect(sent?.body).toEqual({
      name: { given: ['Ana'], family: 'Testperson' },
      birthDate: '1984-07-19',
      phones: [{ number: '+16175550123', use: 'mobile' }],
      consents: [
        { kind: 'treatment', decision: 'permit', signatureMethod: 'electronic', signedAt: expect.any(String), policyVersion: '2026-10' },
        { kind: 'privacy-notice', decision: 'permit', signatureMethod: 'electronic', signedAt: expect.any(String), policyVersion: '2026-09' },
      ],
    })
    expect(sent?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/)
  })

  it('blocks Register until the patient agrees to the required consents', async () => {
    const user = userEvent.setup()
    const server = serve({ ...consentsOk })
    renderAt('/patients/new')
    await fillRequired(user, false)
    // Only the active, required ones, in the requirements' own words.
    expect(await screen.findByRole('checkbox', { name: WORDING })).not.toBeChecked()
    expect(screen.queryByText(/telehealth|Old consent/)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Register patient' }))
    expect(screen.getByText('The patient must agree to the consents before registering.')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: WORDING })).toBeInvalid()
    expect(server.calls()).not.toContain('POST /api/v1/patients')
    expect(await axeViolations()).toEqual([])
  })

  it("blocks Register when the consents can't be read, and reads them again on Try again", async () => {
    const user = userEvent.setup()
    const server = serve({ [CONSENTS_KEY]: [() => problem(503, 'service-unavailable'), () => json(200, { items: REQUIREMENTS })] })
    renderAt('/patients/new')
    expect(await screen.findByText('The consents could not be read')).toBeInTheDocument()
    await fillRequired(user, false)
    await user.click(screen.getByRole('button', { name: 'Register patient' }))
    expect(server.calls()).not.toContain('POST /api/v1/patients')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('checkbox', { name: WORDING })).toBeInTheDocument()
  })

  it('sends the phone type the front desk chose', async () => {
    const user = userEvent.setup()
    const server = serve({
      ...consentsOk,
      'POST /api/v1/patients': [() => json(201, patient)],
      [`GET /api/v1/patients/${patient.id}`]: [() => json(200, patient)],
      ...noCoverages,
    })
    renderAt('/patients/new')
    await fillRequired(user)
    await user.type(screen.getByLabelText('Phone'), '6175550123')
    await user.selectOptions(screen.getByLabelText('Phone type'), 'work')
    await user.click(screen.getByRole('button', { name: 'Register patient' }))
    await screen.findByRole('heading', { name: 'Ana Testperson' })
    expect(server.bodies('POST /api/v1/patients')[0]?.body.phones).toEqual([{ number: '+16175550123', use: 'work' }])
  })

  it('warns of a possible duplicate and registers anyway only with a reason, under a new key', async () => {
    const user = userEvent.setup()
    const server = serve({
      ...consentsOk,
      'POST /api/v1/patients': [() => problem(409, 'possible-duplicate'), () => json(201, patient)],
      [`GET /api/v1/patients/${patient.id}`]: [() => json(200, patient)],
      ...noCoverages,
    })
    renderAt('/patients/new')
    await fillRequired(user)
    await user.click(screen.getByRole('button', { name: 'Register patient' }))

    expect(await screen.findByText('This patient may already be registered')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Search for the patient' })).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Register anyway' }))
    expect(screen.getByText('Explain why this is a different patient.')).toBeInTheDocument()

    await user.type(screen.getByLabelText(/Reason to register anyway/), 'Twin of the existing patient')
    await user.click(screen.getByRole('button', { name: 'Register anyway' }))
    expect(await screen.findByRole('heading', { name: 'Ana Testperson' })).toBeInTheDocument()

    const [first, second] = server.bodies('POST /api/v1/patients')
    expect(first?.body.duplicateCheck).toBeUndefined()
    expect(second?.body).toMatchObject({ duplicateCheck: 'override', duplicateOverrideReason: 'Twin of the existing patient' })
    expect(second?.headers.get('Idempotency-Key')).not.toBe(first?.headers.get('Idempotency-Key'))
  })

  it('names the field a 422 points at', async () => {
    const user = userEvent.setup()
    serve({
      ...consentsOk,
      'POST /api/v1/patients': [() => problem(422, 'validation-failed', { errors: [{ in: 'body', pointer: '/birthDate', code: 'invalid-format' }] })],
    })
    renderAt('/patients/new')
    await fillRequired(user)
    await user.click(screen.getByRole('button', { name: 'Register patient' }))
    expect(await screen.findByText('Date of birth:')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /Date of birth/ })).toBeInvalid()
  })
})

describe('PatientPage', () => {
  it('shows demographics', async () => {
    serve({ [`GET /api/v1/patients/${patient.id}`]: [() => json(200, { ...patient, phones: [{ number: '+16175550123' }] })], ...noCoverages })
    renderAt(`/patients/${patient.id}`)
    expect(await screen.findByRole('heading', { name: 'Ana Testperson' })).toBeInTheDocument()
    expect(screen.getByText('SH-2001')).toBeInTheDocument()
    expect(screen.getByText('(617) 555-0123')).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })

  it('shows a refused read in plain words', async () => {
    serve({ [`GET /api/v1/patients/${patient.id}`]: [() => problem(404, 'not-found', { requestId: 'r-9' })] })
    renderAt(`/patients/${patient.id}`)
    expect(await screen.findByText('Reference: r-9')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to patient search' })).toBeInTheDocument()
  })
})

describe('RegisterPatientPage demographics (D39)', () => {
  it('sends sex assigned at birth and gender identity only when chosen', async () => {
    const user = userEvent.setup()
    const server = serve({
      ...consentsOk,
      'POST /api/v1/patients': [() => json(201, patient)],
      [`GET /api/v1/patients/${patient.id}`]: [() => json(200, { ...patient, birthSex: 'F', genderIdentity: { system: 'http://snomed.info/sct', code: '33791000087105' } })],
      ...noCoverages,
    })
    renderAt('/patients/new')
    await user.type(screen.getByLabelText(/First name/), 'Ana')
    await user.type(screen.getByLabelText(/Last name/), 'Testperson')
    await user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984')
    await user.selectOptions(screen.getByLabelText(/Sex assigned at birth/), 'F')
    await user.selectOptions(screen.getByLabelText(/Gender identity/), 'Nonbinary')
    await user.click(await screen.findByRole('checkbox', { name: WORDING }))
    await user.click(screen.getByRole('button', { name: 'Register patient' }))

    await screen.findByRole('heading', { name: 'Ana Testperson' })
    expect(server.bodies('POST /api/v1/patients')[0]?.body).toMatchObject({
      birthSex: 'F',
      genderIdentity: { system: 'http://snomed.info/sct', code: '33791000087105', display: 'Identifies as nonbinary gender' },
    })
    expect(screen.getByText('Nonbinary')).toBeInTheDocument()
  })
})
