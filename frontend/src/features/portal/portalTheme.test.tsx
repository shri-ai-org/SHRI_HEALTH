import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../design-system'
import { createHttpPortalApi } from './api/httpPortalApi'
import { createMockPortalApi } from './api/mockPortalApi'
import type { PortalApi } from './api/portalApi'
import { PORTAL_THEME_CLASSES, portalDesignOn } from './features'
import { PortalApp, resetAutoSignInForTests } from './PortalApp'
import { fakePortalServer } from './test/fakePortalServer'
import themeCss from './portalTheme.css?raw'

// Stage 5 (#635): the "Accent header" theme sits behind VITE_FEATURE_PORTAL_DESIGN, off by default,
// and only on <html> while the portal is mounted. Synthetic data only.

function mount() {
  fakePortalServer()
  resetAutoSignInForTests()
  const api: PortalApi = { ...createHttpPortalApi(createMockPortalApi({ latencyMs: 0 })), startSignIn: vi.fn(), openSetPassword: vi.fn() }
  window.history.replaceState(null, '', '/portal')
  return render(<ToastProvider><PortalApp api={api} /></ToastProvider>)
}

const themed = () => PORTAL_THEME_CLASSES.every((c) => document.documentElement.classList.contains(c))

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('patient portal theme (Stage 5)', () => {
  it('is off unless the flag says on', () => {
    expect(portalDesignOn({})).toBe(false)
    expect(portalDesignOn({ VITE_FEATURE_PORTAL_DESIGN: 'true' })).toBe(false)
    expect(portalDesignOn({ VITE_FEATURE_PORTAL_DESIGN: 'on' })).toBe(true)
  })

  it('leaves <html> alone with the flag off', () => {
    const { unmount } = mount()
    expect(document.documentElement.classList.contains('portal-theme-family')).toBe(false)
    unmount()
  })

  it('themes the portal while it is mounted, and only then', () => {
    vi.stubEnv('VITE_FEATURE_PORTAL_DESIGN', 'on')
    const { unmount } = mount()
    expect(themed()).toBe(true)
    unmount()
    expect(document.documentElement.classList.contains('portal-theme-family')).toBe(false)
  })

  it('keeps every rule scoped to the theme classes', () => {
    const css = themeCss.replace(/\/\*[\s\S]*?\*\//g, '')
    const selectors = css.split('}').map((r) => (r.split('{')[0] ?? '').trim()).filter(Boolean)
    for (const sel of selectors) for (const part of sel.split(/,(?![^(]*\))/)) expect(part).toMatch(/\.portal-theme-(family|accent)/)
  })
})
