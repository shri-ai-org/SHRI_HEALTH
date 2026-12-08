import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { PatientDetailsStrip } from '../../components/patient/PatientDetailsCard'
import { ToastProvider } from '../../components/ui/ToastProvider'
import { createSeedState } from '../../domain/seedData'
import { detailsSaveProblem } from '../../../shri-health/patients'
import { RegisterFromPortalPage } from './RegisterFromPortalPage'

// Edit after submit (Vimal's review, 8 Dec), front office only: "Edit details" on the registered
// dialog opens the profile with the details edit open; a 412, 403 or 404 on save says what to do.
// The checks and the API are stand-ins; synthetic data only.
const ID = '00000000-0000-4000-8000-000000000042'
const save = vi.fn()
vi.mock('../../../shri-health/registration', async (actual) => ({
  ...(await actual<object>()),
  hasErrors: () => false,
  consentProblem: () => null,
  loadPayers: () => Promise.resolve([]),
  loadProviders: () => Promise.resolve([]),
  loadConsentRequirements: () => Promise.resolve([]),
  submitRegistration: (_form: unknown, submission: object) => Promise.resolve({ kind: 'done', submission: { ...submission, patientId: ID, mrn: 'SYN-100042' } }),
}))
vi.mock('../../../shri-health/patients', async (actual) => ({
  ...(await actual<object>()),
  updatePatientOnServer: (...args: unknown[]) => save(...args),
}))

const PATIENT = { ...createSeedState().patients[0]!, patientId: ID }
const problem = (status: number) => new ApiError({ type: 'about:blank', title: 'x', status, code: 'x' } as never, new Headers())

afterEach(() => {
  cleanup()
  save.mockReset()
})

function App({ entries }: { entries: Array<string | { pathname: string; state: unknown }> }) {
  return (
    <ToastProvider>
      <MemoryRouter initialEntries={entries}>
        <Routes>
          <Route path="/register/new" element={<RegisterFromPortalPage />} />
          <Route path="/patients/:uhid" element={<PatientDetailsStrip patient={PATIENT} />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  )
}

describe('the save problems, in words', () => {
  it('412 asks for a reload; 403 is a restricted chart; 404 a record that is gone', () => {
    expect(detailsSaveProblem(problem(412))).toEqual({ text: 'Someone else changed this patient’s details while you were editing. Reload to see the latest, then make your change again.', reload: true })
    expect(detailsSaveProblem(problem(403)).text).toBe('Restricted chart: ask the care team to change these details.')
    expect(detailsSaveProblem(problem(404)).text).toMatch(/wasn’t found/)
    expect(detailsSaveProblem(problem(500)).reload).toBe(false)
  })
})

describe('Edit details after a registration', () => {
  it('the registered dialog offers Edit details, which opens the profile with the edit open', async () => {
    const user = userEvent.setup()
    render(<App entries={['/register/new']} />)
    for (let i = 0; i < 10; i++) await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Done' }))
    await screen.findByText('Patient registered')
    await user.click(screen.getByRole('button', { name: 'Edit details' }))
    expect((await screen.findByRole('textbox', { name: 'Full name' }) as HTMLInputElement).value).toBe(PATIENT.name)
  })

  it('the profile opens without the edit when it isn’t asked for', () => {
    render(<App entries={[`/patients/${ID}`]} />)
    expect(screen.queryByRole('textbox', { name: 'Full name' })).toBeNull()
  })

  it('a 412 on save says someone else changed it, with Reload', async () => {
    save.mockRejectedValue(problem(412))
    const user = userEvent.setup()
    render(<App entries={[{ pathname: `/patients/${ID}`, state: { editDetails: true } }]} />)
    const name = screen.getByRole('textbox', { name: 'Full name' })
    await user.clear(name)
    await user.type(name, 'Avery Testpatient')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByText(/Someone else changed this patient’s details/)).toBeTruthy())
    expect(screen.getByRole('button', { name: 'Reload' })).toBeTruthy()
    expect(save).toHaveBeenCalledWith(ID, { name: 'Avery Testpatient' })
    expect(await axeViolations()).toEqual([])
  })

  it('a 403 says restricted chart, with no Reload', async () => {
    save.mockRejectedValue(problem(403))
    const user = userEvent.setup()
    render(<App entries={[{ pathname: `/patients/${ID}`, state: { editDetails: true } }]} />)
    const name = screen.getByRole('textbox', { name: 'Full name' })
    await user.clear(name)
    await user.type(name, 'Avery Testpatient')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByText('Restricted chart: ask the care team to change these details.')).toBeTruthy())
    expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull()
  })
})
