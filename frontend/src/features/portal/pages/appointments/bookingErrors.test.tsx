import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentType, ReactNode } from 'react'
import { axeViolations } from '../../../../test/axe'
import { createMockPortalApi } from '../../api/mockPortalApi'
import type { PortalApi } from '../../api/portalApi'
import { fakePortalServer, IDS, type FakeFailure, type FakeOptions } from '../../test/fakePortalServer'

// A refused booking always says why and what to do, on the old form and on the redesign's. The flag
// is read when the modules load, so they are loaded fresh for each. Synthetic data only.

const BOOK = { method: 'POST', path: '/portal/me/appointments' }
const rule = (pointer: string, code: string): FakeFailure => ({ ...BOOK, status: 422, code: 'business-rule-violation', errors: [{ in: 'body', pointer, code }], times: 1 })

function futureDay(): string {
  const d = new Date(Date.now() + 14 * 86_400_000)
  return `${String(d.getMonth() + 1).padStart(2, '0')}/${String(d.getDate()).padStart(2, '0')}/${d.getFullYear()}`
}

describe.each([
  ['the old form', 'off'],
  ['the redesign', 'on'],
])('a refused booking on %s', (_name, flag) => {
  let PortalApp: ComponentType<{ api: PortalApi }>
  let resetAutoSignInForTests: () => void
  let createHttpPortalApi: typeof import('../../api/httpPortalApi').createHttpPortalApi
  let ToastProvider: ComponentType<{ children: ReactNode }>

  beforeAll(async () => {
    vi.stubEnv('VITE_FEATURE_PORTAL_REDESIGN', flag)
    vi.resetModules()
    ;({ PortalApp, resetAutoSignInForTests } = await import('../../PortalApp'))
    // The same module copy as the pages, so its ApiError is the one they know.
    ;({ createHttpPortalApi } = await import('../../api/httpPortalApi'))
    ;({ ToastProvider } = await import('../../../../design-system'))
  })
  afterAll(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })
  beforeEach(() => {
    window.sessionStorage.clear()
    resetAutoSignInForTests()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    document.documentElement.classList.remove('portal-redesign')
  })

  function setup(options: FakeOptions, path = '/portal/appointments/schedule') {
    const server = fakePortalServer(options)
    const api: PortalApi = { ...createHttpPortalApi(createMockPortalApi({ latencyMs: 0 })), startSignIn: vi.fn(), openSetPassword: vi.fn() }
    window.history.replaceState(null, '', path)
    const user = userEvent.setup()
    render(
      <ToastProvider>
        <PortalApp api={api} />
      </ToastProvider>,
    )
    return { server, user }
  }

  async function pickTime(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole('button', { name: /^Preferred time/ }))
    const picker = await screen.findByRole('dialog', { name: 'Select preferred timing' })
    await user.click((await within(picker).findAllByRole('button', { name: /AM|PM/ }))[0] as HTMLElement)
  }

  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.selectOptions(await screen.findByLabelText(/Select a location/), IDS.facility)
    if (flag === 'on') {
      await user.click(await screen.findByRole('radio', { name: /Office Visit/ }))
      await user.click(screen.getByRole('radio', { name: 'Blood pressure check' }))
    } else {
      await waitFor(() => expect(screen.getByLabelText(/Select appointment type/)).toBeEnabled())
      await user.selectOptions(screen.getByLabelText(/Select appointment type/), IDS.officeVisit)
      await user.selectOptions(screen.getByLabelText(/Select reason for visit/), 'Blood pressure check')
    }
    await waitFor(() => expect(screen.getByLabelText(/Your providers/)).toBeEnabled())
    await user.selectOptions(screen.getByLabelText(/Your providers/), IDS.provider)
    await user.type(screen.getByLabelText(/Appointment preferred date/), futureDay())
    await pickTime(user)
  }

  const schedule = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Schedule' }))
  const keepsTheRest = () => {
    expect(screen.getByLabelText(/Select a location/)).toHaveValue(IDS.facility)
    expect(screen.getByLabelText(/Your providers/)).toHaveValue(IDS.provider)
    expect(screen.getByLabelText(/Appointment preferred date/)).toHaveValue(futureDay())
    expect(document.body.textContent).not.toMatch(/highlighted/)
  }

  it('highlights the time when it was just taken, reads the times again, and books the next one', async () => {
    const { server, user } = setup({ fail: { ...BOOK, status: 409, code: 'booking-conflict', times: 1 } })
    await fill(user)
    const reads = server.slotReads()
    await schedule(user)
    const time = screen.getByRole('button', { name: /^Preferred time/ })
    await waitFor(() => expect(time).toHaveFocus())
    expect(time).toHaveAttribute('aria-invalid', 'true')
    expect(time).toHaveAccessibleDescription(/That time was just taken\. Pick another time\./)
    expect(screen.getByRole('link', { name: 'That time was just taken. Pick another time.' })).toBeInTheDocument()
    keepsTheRest()
    expect(await axeViolations()).toEqual([])
    await pickTime(user)
    expect(server.slotReads()).toBeGreaterThan(reads)
    expect(screen.queryByText(/just taken/)).toBeNull()
    await schedule(user)
    expect(await screen.findByText(/scheduled successfully/)).toBeInTheDocument()
  })

  it('says the patient has too many visits ahead, before and after trying, without blaming the time', async () => {
    const { user } = setup({ moreUpcoming: 12, fail: rule('/startAt', 'out-of-range') })
    expect(await screen.findByText('You already have 13 upcoming appointments')).toBeInTheDocument()
    await fill(user)
    await schedule(user)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/Not scheduled.*up to 2 upcoming appointments.*call the clinic to book another/)
    expect(alert.parentElement).toHaveFocus()
    expect(within(alert).getByRole('link', { name: 'See your appointments' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Preferred time/ })).not.toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: /^Preferred time/ })).toHaveTextContent(/9:00 AM|8:00 AM/)
    keepsTheRest()
  })

  it('highlights the time when it is outside what can be booked online', async () => {
    const { user } = setup({ fail: rule('/startAt', 'out-of-range') })
    await fill(user)
    await schedule(user)
    await waitFor(() => expect(screen.getByRole('button', { name: /^Preferred time/ })).toHaveFocus())
    expect(screen.getByRole('link', { name: /too soon, too far ahead or outside the provider's hours/ })).toBeInTheDocument()
    keepsTheRest()
  })

  it('highlights the visit type and the provider the server refuses', async () => {
    const { user } = setup({ fail: rule('/appointmentTypeId', 'invalid-reference') })
    await fill(user)
    await schedule(user)
    expect(await screen.findByRole('link', { name: /type of visit can't be booked online at this location/ })).toBeInTheDocument()
    await waitFor(() => expect(document.activeElement?.id).toBe('sc-type'))
    keepsTheRest()
  })

  it.each([
    ['the server names no field', { status: 422, code: 'business-rule-violation' }, /online booking rules\. Try another time, or call the clinic/],
    ['the chart is inactive', { status: 403, code: 'permission-denied' }, /can't be used to book online\. Please call the clinic/],
    ['the server fails', { status: 500, code: 'internal-error' }, /on our side\. Try again in a few minutes/],
    ['there is no network', { status: 0 }, /Check your internet connection/],
  ])('explains it at the top when %s', async (_why, failure, words) => {
    const { server, user } = setup({ fail: { ...BOOK, ...failure, times: 1 } })
    await fill(user)
    await schedule(user)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(words)
    expect(alert.parentElement).toHaveFocus()
    keepsTheRest()
    await schedule(user)
    expect(await screen.findByText(/scheduled successfully/)).toBeInTheDocument()
    const keys = server.to('POST', '/portal/me/appointments').map((c) => c.headers.get('Idempotency-Key'))
    // The same request again only when the first may not have been answered for good.
    expect(new Set(keys).size).toBe(failure.status === 500 || failure.status === 0 ? 1 : 2)
  })

  it('leaves focus on the field being fixed while other messages remain', async () => {
    const { user } = setup({})
    await user.click(await screen.findByRole('button', { name: 'Schedule' }))
    expect(screen.getByRole('alert')).toHaveFocus()
    const location = screen.getByLabelText(/Select a location/)
    location.focus()
    await user.selectOptions(location, IDS.facility)
    expect(location).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent('There are 5 things to fix')
  })

  it('moves a visit the clinic booked, which has no reason from the list', async () => {
    const { server, user } = setup({}, `/portal/appointments/${IDS.upcoming}/reschedule`)
    await waitFor(() => expect(screen.getByLabelText(/Your providers/)).toBeEnabled())
    await pickTime(user)
    await schedule(user)
    expect(await screen.findByText(/rescheduled successfully/)).toBeInTheDocument()
    expect(server.calls.filter((c) => c.path.endsWith('/reschedule'))).toHaveLength(1)
  })

  it('explains why a follow-up visit cannot be moved', async () => {
    const { user } = setup(
      { fail: { method: 'POST', path: /\/reschedule$/, status: 422, code: 'business-rule-violation', errors: [{ in: 'path', name: 'appointmentId', code: 'not-editable' }] } },
      `/portal/appointments/${IDS.upcoming}/reschedule`,
    )
    await waitFor(() => expect(screen.getByLabelText(/Your providers/)).toBeEnabled())
    await pickTime(user)
    await schedule(user)
    expect(await screen.findByRole('alert')).toHaveTextContent(/Not rescheduled.*as a follow-up.*call the clinic/)
  })
})
