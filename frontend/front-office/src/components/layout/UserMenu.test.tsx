import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { UserMenu } from './UserMenu'
import { CreditsPage } from '../../pages/CreditsPage'

vi.mock('../../../shri-health/user', () => ({ useCurrentUser: () => ({ name: 'Jordan Reyes', initials: 'JR', role: 'Front desk' }) }))
vi.mock('../../../../src/api/session', () => ({ useSession: () => ({ signOut: vi.fn() }) }))
vi.mock('../../../shri-health/AiSettingsSwitch', () => ({ AiSettingsSwitch: () => null }))

function openMenu() {
  render(
    <MemoryRouter>
      <UserMenu />
    </MemoryRouter>,
  )
  return userEvent.setup().click(screen.getByRole('button', { name: /Signed in as Jordan Reyes/ }))
}

afterEach(() => vi.unstubAllEnvs())

describe('profile menu: Credits and Source code (Vimal, 30 Dec)', () => {
  it('always offers Credits and Source code (on by default, Vimal 8220534068)', async () => {
    vi.stubEnv('VITE_FEATURE_CREDITS', '')
    await openMenu()
    expect(screen.getByRole('menuitem', { name: 'Credits' }).getAttribute('href')).toBe('/credits')
    expect(screen.getByRole('menuitem', { name: 'Source code' }).getAttribute('href')).toBe('/source.tar.gz')
    expect(screen.getByRole('menuitem', { name: 'Sign out' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('the Credits page offers the source code', async () => {
    render(
      <MemoryRouter>
        <CreditsPage />
      </MemoryRouter>,
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Credits' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Source code' }).getAttribute('href')).toBe('/source.tar.gz')
    for (const h of ['Images', 'AI software', 'Medical codes']) expect(screen.getByRole('heading', { name: h })).toBeTruthy()
    expect(screen.getByText('Chest CT')).toBeTruthy()
    expect(screen.getByText(/LOINC® is a registered United States trademark/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'http://loinc.org/license' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })
})
