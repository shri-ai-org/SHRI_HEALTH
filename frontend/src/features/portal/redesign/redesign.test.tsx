import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentType, ReactNode } from 'react'
import { setCsrfToken } from '../../../api/client'
import { axeViolations } from '../../../test/axe'
import { createHttpPortalApi } from '../api/httpPortalApi'
import { createMockPortalApi } from '../api/mockPortalApi'
import type { PortalApi } from '../api/portalApi'
import { fakePortalServer, IDS } from '../test/fakePortalServer'

// The redesign (VITE_FEATURE_PORTAL_REDESIGN) keeps every piece of content the old screens had.
// The flag is read when the modules load, so they are loaded fresh with it on. Synthetic data only.

let PortalApp: ComponentType<{ api: PortalApi }>
let resetAutoSignInForTests: () => void
let ToastProvider: ComponentType<{ children: ReactNode }>

beforeAll(async () => {
  vi.stubEnv('VITE_FEATURE_PORTAL_REDESIGN', 'on')
  vi.resetModules()
  ;({ PortalApp, resetAutoSignInForTests } = await import('../PortalApp'))
  // The same module copy as the pages (the modules were reset above).
  ;({ ToastProvider } = await import('../../../design-system'))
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
  setCsrfToken(null)
  document.documentElement.classList.remove('portal-redesign')
})

function setup(path = '/portal') {
  fakePortalServer({})
  const api: PortalApi = { ...createHttpPortalApi(createMockPortalApi({ latencyMs: 0 })), startSignIn: vi.fn(), openSetPassword: vi.fn() }
  window.history.replaceState(null, '', path)
  const user = userEvent.setup()
  render(
    <ToastProvider>
      <PortalApp api={api} />
    </ToastProvider>,
  )
  return { user }
}

const rail = () => {
  const nav = screen.getAllByRole('navigation', { name: 'Main' })[0]
  if (!nav) throw new Error('no rail')
  return nav
}

const names = (el: HTMLElement, role: 'link' | 'button' = 'link') => within(el).getAllByRole(role).map((l) => l.textContent?.replace(/\d+,.*$/, '').trim())

describe('redesign: navigation', () => {
  it('puts its class on the page; the rail, its flyouts and the user menu keep every destination', async () => {
    const { user } = setup()
    await screen.findByRole('heading', { level: 1, name: /^Good (morning|afternoon|evening), Ramona$/ })
    expect(document.documentElement).toHaveClass('portal-redesign')
    expect(screen.getByRole('link', { name: 'Shri-AI Health patient portal, home' })).toBeInTheDocument()
    expect(names(rail())).toEqual(['Home', 'Visits', 'Results', 'Messages'])
    expect(within(rail()).getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')

    await user.click(within(rail()).getByRole('button', { name: 'Health' }))
    expect(names(screen.getByRole('region', { name: 'Health' }))).toEqual(['Health issues', 'Allergies', 'Medications', 'Health trends', 'Visit summaries'])
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Health' })).toBeNull()

    await user.click(within(rail()).getByRole('button', { name: 'More' }))
    expect(names(screen.getByRole('region', { name: 'More' }))).toEqual(['Patient documents', 'Reports', 'Document templates', 'Patient education', 'Sent messages', 'Deleted messages'])
    await user.keyboard('{Escape}')

    await user.click(screen.getByRole('button', { name: /account menu/ }))
    const account = screen.getByRole('region', { name: 'Account' })
    for (const name of ['Profile', 'E-signature', /^Language/, 'Password and security', 'Credits', 'Source code']) expect(within(account).getByRole('link', { name })).toBeInTheDocument()
    expect(within(account).getByRole('switch', { name: 'Dark theme' })).toBeInTheDocument()
    expect(within(account).getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })

  it('marks Health as the current section on its pages', async () => {
    setup('/portal/allergies')
    await screen.findByRole('heading', { level: 1, name: 'Allergies' })
    expect(within(rail()).getByRole('button', { name: 'Health, current section' })).toBeInTheDocument()
  })

  it('turns the dark theme on and off from the user menu, and remembers it', async () => {
    const { user } = setup()
    await screen.findByRole('heading', { level: 1, name: /Ramona$/ })
    await user.click(screen.getByRole('button', { name: /account menu/ }))
    const theme = screen.getByRole('switch', { name: 'Dark theme' })
    expect(theme).toHaveAttribute('aria-checked', 'false')
    await user.click(theme)
    expect(document.documentElement).toHaveClass('dark')
    expect(window.localStorage.getItem('shri-theme')).toBe('dark')
    await user.click(screen.getByRole('switch', { name: 'Dark theme' }))
    expect(document.documentElement).not.toHaveClass('dark')
  })

  it('has the phone tab bar with a More sheet holding the rest', async () => {
    const { user } = setup()
    await screen.findByRole('heading', { level: 1, name: /Ramona$/ })
    const tabs = screen.getAllByRole('navigation', { name: 'Main' })[1]
    if (!tabs) throw new Error('no tab bar')
    expect(names(tabs)).toEqual(['Home', 'Visits', 'Results', 'Messages'])
    await user.click(within(tabs).getByRole('button', { name: 'More' }))
    const sheet = screen.getByRole('dialog', { name: 'More' })
    for (const name of ['Health issues', 'Visit summaries', 'Patient education', 'Profile', 'Credits', 'Source code']) expect(within(sheet).getByRole('link', { name })).toBeInTheDocument()
    expect(within(sheet).getByRole('switch', { name: 'Dark theme' })).toBeInTheDocument()
    expect(within(sheet).getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'More' })).toBeNull()
  })
})

describe('redesign: home', () => {
  it('shows the greeting, the next visit, three quick actions, the things to do, activity, records and all services', async () => {
    const { user } = setup()
    await screen.findByRole('heading', { level: 1, name: /Ramona$/ })
    await waitFor(() => expect(screen.queryByText(/^Loading/)).toBeNull())
    expect(document.querySelector('#main [aria-live="polite"]')?.textContent?.trim()).toMatch(/ · |this week|recent result|waiting|Nothing needs your attention/)
    expect(screen.queryByRole('region', { name: 'Next visit' }) ?? screen.getByText('No visits booked')).toBeInTheDocument()
    expect(names(screen.getByRole('navigation', { name: 'Quick actions' }))).toEqual(['Schedule a visit', 'Send a message', 'See results'])
    for (const heading of ['Things to do', 'Recent activity', 'My records', 'All services']) expect(screen.getByRole('heading', { level: 2, name: heading })).toBeInTheDocument()
    expect(screen.getByText('Your health, appointments and messages in one place.')).toBeInTheDocument()
    // The former portal cards are folded away, kept and one click away.
    const more = screen.getByRole('button', { name: 'All services' })
    expect(more).toHaveAttribute('aria-expanded', 'false')
    await user.click(more)
    const areas = document.getElementById('areas-list')
    if (!areas) throw new Error('All services did not open')
    for (const card of ['Test Results', 'Health Summary', 'Appointments', 'Messages', 'Prescriptions', 'Patient Education']) {
      expect(within(areas).getByRole('link', { name: new RegExp(`^${card}`) })).toBeInTheDocument()
    }
    expect(screen.getByRole('button', { name: /Download my records/ })).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/undefined|NaN/)
    expect(await axeViolations()).toEqual([])
  })
})

describe('redesign: appointments', () => {
  it('lists upcoming first, past behind its tab, with Add appointment', async () => {
    const { user } = setup('/portal/appointments')
    await screen.findByRole('heading', { level: 1, name: 'My Appointments' })
    expect(screen.getByRole('button', { name: 'Add appointment' })).toBeInTheDocument()
    const upcoming = await screen.findByRole('tab', { name: /^Upcoming/ })
    expect(upcoming).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('heading', { level: 2, name: 'Upcoming Appointments' })).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: /^Past/ }))
    expect(screen.getByRole('heading', { level: 2, name: 'Past Appointments' })).toBeInTheDocument()
  })

  it('Visit summaries in the Health menu switches an open Visits list to Past and closes the menu', async () => {
    const { user } = setup('/portal/appointments')
    expect(await screen.findByRole('tab', { name: /^Upcoming/ })).toHaveAttribute('aria-selected', 'true')
    await user.click(within(rail()).getByRole('button', { name: 'Health' }))
    await user.click(within(screen.getByRole('region', { name: 'Health' })).getByRole('link', { name: 'Visit summaries' }))
    expect(screen.getByRole('tab', { name: /^Past/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('region', { name: 'Health' })).toBeNull()
  })
})

describe('redesign: forms', () => {
  it('keeps everything in the cancel dialog: the sentence, the reason, both buttons, plus a summary', async () => {
    const { user } = setup(`/portal/appointments/${IDS.upcoming}`)
    await user.click(await screen.findByRole('button', { name: 'Cancel Appointment' }))
    const dialog = await screen.findByRole('dialog', { name: 'Cancel this appointment?' })
    expect(within(dialog).getByRole('complementary', { name: 'The appointment' })).toBeInTheDocument()
    expect(within(dialog).getByText(/will be canceled\.$/)).toBeInTheDocument()
    expect(within(dialog).getByRole('heading', { name: "Why you're canceling" })).toBeInTheDocument()
    expect(within(dialog).getByLabelText(/Reason for canceling/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Keep appointment' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Cancel appointment' })).toBeInTheDocument()
  })

  it('shows the schedule form as three steps with every field and the summary card', async () => {
    setup('/portal/appointments/schedule')
    await screen.findByRole('heading', { level: 1, name: 'Schedule an appointment' })
    await screen.findByRole('heading', { level: 2, name: /Where and who$/ }, { timeout: 3000 })
    for (const step of [/^Step 1:\s*Where and who$/, /^Step 2:\s*When$/, /^Step 3:\s*Confirm$/]) expect(screen.getByRole('heading', { level: 2, name: step })).toBeInTheDocument()
    for (const label of [/Select a location/, /Your providers/, /Appointment preferred date/, /Preferred time/]) expect(screen.getAllByLabelText(label).length).toBeGreaterThan(0)
    expect(screen.getByRole('group', { name: /Select reason for visit/ })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Your appointment' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Schedule' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/undefined/)
  })
})

describe('redesign: results and trends', () => {
  const obs = (name: string, value: number, low: number, high: number, interpretation?: 'H' | 'L' | 'N') => ({
    code: { system: 'http://loinc.org', code: name, display: name },
    shortName: name,
    value: { value, unit: 'mg/dL' },
    referenceRange: { low, high },
    ...(interpretation ? { interpretation } : {}),
  })
  const lab = (n: number, day: string, value: number, interpretation: 'H' | 'N') => ({
    id: `l${n}000000-0000-4000-8000-00000000000${n}`,
    releaseStatus: 'available' as const,
    code: { display: 'Lipid panel' },
    shortName: 'Lipid panel',
    status: 'final' as const,
    effectiveAt: `${day}T16:00:00Z`,
    issuedAt: `${day}T18:00:00Z`,
    results: [obs('Cholesterol', value, 0, 199, interpretation)],
  })

  it('lists the reports first, marks a value outside the range in rose, then the graph from zero up', async () => {
    const { PortalApiContext } = await import('../api/portalApi')
    const { PortalRouter } = await import('../router')
    const { LabResultsPage } = await import('../pages/records/LabResultsPage')
    const api = { listLabResults: () => Promise.resolve([lab(1, '2026-12-28', 212, 'H'), lab(2, '2026-09-26', 180, 'N')]) } as unknown as PortalApi
    render(
      <PortalApiContext.Provider value={api}>
        <PortalRouter>
          <LabResultsPage />
        </PortalRouter>
      </PortalApiContext.Provider>,
    )
    const reports = await screen.findByRole('list', { name: 'Your test results' })
    const overTime = screen.getByRole('heading', { name: 'Over time' })
    expect(reports.compareDocumentPosition(overTime) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(reports).getAllByText('High')[0]?.className).toMatch(/critical/)
    const ticks = [...document.querySelectorAll('figure svg text')].map((t) => Number(t.textContent)).filter((v) => !Number.isNaN(v))
    expect(Math.min(...ticks)).toBe(0)
  })

  it('shows the latest reading as a big number on health trends', async () => {
    setup('/portal/health-trends')
    await screen.findByRole('heading', { level: 1, name: 'Health Trends' })
    expect((await screen.findAllByText(/^Latest, /)).length).toBeGreaterThan(0)
    expect(screen.getByText('131/84')).toBeInTheDocument()
  })
})

describe('redesign: signed-out pages', () => {
  it('shows the logo and the name together, the form in one column, and what the portal does', async () => {
    const { AuthLayout } = await import('../pages/auth/AuthLayout')
    render(
      <AuthLayout title="Sign in" intro="Welcome.">
        <p>Form</p>
      </AuthLayout>,
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Sign in' })).toHaveFocus()
    expect(screen.getByText('Shri-AI Health')).toBeInTheDocument()
    expect(document.querySelector('.rd-auth img')).toHaveAttribute('alt', '')
    expect(within(screen.getByRole('complementary', { name: 'What you can do in the portal' })).getAllByRole('listitem')).toHaveLength(6)
    expect(screen.getByText('For a medical emergency, call 911.')).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })
})
