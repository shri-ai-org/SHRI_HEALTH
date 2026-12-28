import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { NavTabBar } from './NavRail'

// Live test 28 Dec: at 390 the bottom bar had only Home and Patients; the rail's "More" screens
// (Orders, Referrals, Refill requests…) could not be reached on a phone.
describe('the phone tab bar', () => {
  beforeEach(() => {
    vi.stubGlobal('__BUILD_STAMP__', 'V_test')
    vi.stubGlobal('__BUILD_COMMIT__', 'test')
    // jsdom has no matchMedia; a 390 px phone is wider than the 360 px fold, so nothing folds.
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
  })

  it('reaches the rail’s More screens through a More sheet', () => {
    render(
      <MemoryRouter>
        <NavTabBar />
      </MemoryRouter>,
    )
    const more = screen.getByRole('button', { name: 'More' })
    expect(more.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(more)
    expect(more.getAttribute('aria-expanded')).toBe('true')
    const menu = screen.getByRole('menu', { name: 'More' })
    expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['Orders', 'Referrals'])
    expect(menu).toBeTruthy()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(more.getAttribute('aria-expanded')).toBe('false')
  })
})
