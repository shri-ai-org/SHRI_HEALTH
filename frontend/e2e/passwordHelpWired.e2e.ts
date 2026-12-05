import { expect, test, type Page, type Route } from '@playwright/test'

import { frontOfficeAdminPort, frontOfficePort, portalPort } from '../playwright.config'

// MOCKED NETWORK: "Forgot password?" wired to #459's operations, with every password-help call (and
// the administrator's /me) answered at the browser as the contract does, so it runs without the
// local stack. Staff on the front office, patients on the portal (when its dev server runs), and the
// administrator's approvals. Checks that the login and the status token travel only in request
// bodies. A real-API walk needs #459's backend on a rebuilt stack. Synthetic values only.

const DESK = `http://localhost:${frontOfficePort}`
const PORTAL = `http://localhost:${portalPort}`
const ADMIN = `http://localhost:${frontOfficeAdminPort}`
const TOKEN = 'e2e-status-token-0001'
const LOGIN = 'e2e.forgot.user'
const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })

/** The two public calls: a receipt for any login, then the status the test gives. */
async function publicCalls(page: Page, base: string, status: string) {
  const bodies: unknown[] = []
  await page.route(`**/api/v1${base}/password-help`, (route) => {
    bodies.push(route.request().postDataJSON())
    return json(route, 200, { statusToken: TOKEN, expiresAt: new Date(Date.now() + 86_400_000).toISOString() })
  })
  await page.route(`**/api/v1${base}/password-help/status`, (route) => {
    bodies.push(route.request().postDataJSON())
    return json(route, 200, { status, expiresAt: new Date(Date.now() + 86_400_000).toISOString() })
  })
  return bodies
}

test('MOCKED: staff ask for a reset and read its status; the login and token stay out of every URL', async ({ page }) => {
  const urls: string[] = []
  page.on('request', (r) => urls.push(r.url()))
  const bodies = await publicCalls(page, '/auth', 'waiting')
  await page.goto(`${DESK}/password-help`)
  const field = page.getByLabel(/Username/)
  const on = await field.waitFor({ timeout: 10_000 }).then(() => true, () => false)
  test.skip(!on, 'the pages are off in this build (VITE_FEATURE_PASSWORD_HELP)')
  await field.fill(LOGIN)
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('Request sent')).toBeVisible()
  await page.getByRole('link', { name: 'Check the status of your request' }).click()
  await expect(page.getByText('Waiting for the administrator')).toBeVisible()
  // The status page may read more than once (it refreshes while waiting); every read sends only the token.
  expect(bodies[0]).toEqual({ login: LOGIN })
  expect(bodies.slice(1).length).toBeGreaterThan(0)
  expect(bodies.slice(1).every((b) => JSON.stringify(b) === JSON.stringify({ statusToken: TOKEN }))).toBe(true)
  expect(urls.filter((u) => u.includes(LOGIN) || u.includes(TOKEN))).toEqual([])
})

test('MOCKED: patients get the same answer, and the portal calls its own operations', async ({ page, request }) => {
  const up = await request.get(PORTAL).then(() => true, () => false)
  test.skip(!up, 'the portal dev server runs only with SHRI_E2E_PORTAL_PATIENT')
  const bodies = await publicCalls(page, '/portal', 'approved')
  await page.goto(`${PORTAL}/portal/password-help`)
  const field = page.getByRole('textbox').first()
  const on = await field.waitFor({ timeout: 10_000 }).then(() => true, () => false)
  test.skip(!on, 'the pages are off in this build (VITE_FEATURE_PASSWORD_HELP)')
  await field.fill(LOGIN)
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('Request sent')).toBeVisible()
  expect(bodies[0]).toEqual({ login: LOGIN })
})

test('MOCKED: the administrator approves after confirming, declines with a reason, and a 409 reads the list again', async ({ page }) => {
  const now = Date.now()
  const row = (id: string, name: string, kind: string, display: string) => ({
    id, realm: kind === 'mobile' ? 'patient' : 'staff', accountDisplayName: name, requestedWith: { kind, display },
    requestedAt: new Date(now - 3_600_000).toISOString(), expiresAt: new Date(now + 82_800_000).toISOString(), status: 'pending',
  })
  let pending = [row('r-1', 'Jordan Example', 'username', 'jordan.example'), row('r-2', 'Casey Sample', 'mobile', '•••-•••-0142'), row('r-3', 'Riley Test', 'username', 'riley.test')]
  const declined: unknown[] = []
  await page.route('**/api/v1/me', (route) => json(route, 200, {
    user: { id: '00000000-0000-4000-8000-0000000000ad', displayName: 'Development Admin', roles: ['ADM'], facilityIds: [] },
    organization: { id: '00000000-0000-4000-8000-0000000000c1', name: 'Synthetic Clinic' },
    permissions: ['roles:read', 'password-resets:read', 'password-resets:approve'],
  }))
  await page.route('**/api/v1/password-reset-requests?*', (route) => json(route, 200, { items: pending }))
  await page.route('**/api/v1/password-reset-requests/*/approve', (route) => {
    const id = route.request().url().split('/').at(-2)!
    if (id === 'r-3') {
      pending = pending.filter((r) => r.id !== 'r-3')
      return json(route, 409, { type: 'about:blank', title: 'Conflict', status: 409, code: 'invalid-state-transition', currentState: 'approved' })
    }
    pending = pending.filter((r) => r.id !== id)
    return json(route, 200, { ...row(id, 'x', 'username', 'x'), status: 'approved' })
  })
  await page.route('**/api/v1/password-reset-requests/*/decline', (route) => {
    declined.push(route.request().postDataJSON())
    pending = pending.filter((r) => r.id !== route.request().url().split('/').at(-2))
    return json(route, 200, {})
  })

  await page.goto(`${ADMIN}/admin/password-resets`)
  const tab = page.getByRole('link', { name: 'Password resets' })
  const on = await tab.waitFor({ timeout: 15_000 }).then(() => true, () => false)
  test.skip(!on, 'the section is off in this build (VITE_FEATURE_PASSWORD_HELP)')
  await expect(page.getByRole('table').getByText('Username: jordan.example')).toBeVisible()

  await page.getByRole('button', { name: 'Approve the reset for Jordan Example' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText(/Approved\. Jordan Example will get an email/)).toBeVisible()

  await page.getByRole('button', { name: 'Decline the reset for Casey Sample' }).click()
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Decline' })).toBeDisabled()
  await page.getByLabel(/^Reason/).selectOption('identity-not-confirmed')
  await page.getByRole('dialog').getByRole('button', { name: 'Decline' }).click()
  await expect(page.getByText(/Declined\. Casey Sample will see/)).toBeVisible()
  expect(declined).toEqual([{ reasonCode: 'identity-not-confirmed' }])

  await page.getByRole('button', { name: 'Approve the reset for Riley Test' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('That request was already decided or has expired. The list has been updated.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approve the reset for Riley Test' })).toHaveCount(0)
  expect(page.url()).toBe(`${ADMIN}/admin/password-resets`)
})
