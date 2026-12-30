import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { UserMenu } from './UserMenu'
import { CreditsPage } from '../../pages/CreditsPage'
import { creditsOn } from '../../../shri-health/credits'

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
  it('stays without them while VITE_FEATURE_CREDITS is off', async () => {
    vi.stubEnv('VITE_FEATURE_CREDITS', '')
    expect(creditsOn()).toBe(false)
    await openMenu()
    expect(screen.queryByRole('menuitem', { name: 'Credits' })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: 'Source code' })).toBeNull()
    expect(screen.getByRole('menuitem', { name: 'Sign out' })).toBeTruthy()
  })

  it('offers Credits and Source code when the switch is on', async () => {
    vi.stubEnv('VITE_FEATURE_CREDITS', 'on')
    await openMenu()
    expect(screen.getByRole('menuitem', { name: 'Credits' }).getAttribute('href')).toBe('/credits')
    expect(screen.getByRole('menuitem', { name: 'Source code' }).getAttribute('href')).toBe('/source.tar.gz')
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
    expect(await axeViolations()).toEqual([])
  })
})
