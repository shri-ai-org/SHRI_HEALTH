import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentType, ReactNode } from 'react'
import { setCsrfToken } from '../../../api/client'
import { axeViolations } from '../../../test/axe'
import { createHttpPortalApi } from '../api/httpPortalApi'
import { createMockPortalApi } from '../api/mockPortalApi'
import type { PortalApi } from '../api/portalApi'
import { fakePortalServer } from '../test/fakePortalServer'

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
