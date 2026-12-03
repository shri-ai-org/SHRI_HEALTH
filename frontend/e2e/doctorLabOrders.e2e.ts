import { expect, test, type Page, type Route } from '@playwright/test'

import { doctorsPort } from '../playwright.config'

// MOCKED NETWORK: a visit's lab orders in the doctors' portal (/encounter/:id/orders,
// VITE_FEATURE_LAB_ORDERS=on). Every API call the walk makes (the session, /me with the role's
// permissions, the facility, the visit and the orders contract, #486) is answered at the browser,
// so it runs without the stack. Synthetic values only.

const DOCTORS = process.env.DOCTORS_URL ?? `http://localhost:${doctorsPort}`
const PATIENT = '00000000-0000-4000-8000-00000000e3e1'
const ENCOUNTER = '00000000-0000-4000-8000-00000000e3e2'
const FACILITY = '00000000-0000-4000-8000-00000000e3f1'
const json = (route: Route, status: number, body: unknown, headers: Record<string, string> = {}) =>
  route.fulfill({ status, headers, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })
const problem = (status: number, code: string, extra: object = {}) => ({ type: 'about:blank', title: code, status, code, ...extra })

const MD = ['orders:read', 'orders:create', 'orders:sign-and-send', 'orders:cancel', 'lab-compendium:read']
const MA = ['orders:read', 'lab-compendium:read']

interface StubOrder {
  id: string
  display: string
  priority?: string
  status?: string
  trackingStatus?: string
  cancelReason?: string
  version?: number
}
const order = (o: StubOrder) => ({
  id: o.id,
  patientId: PATIENT,
  encounterId: ENCOUNTER,
  category: 'laboratory',
  code: { text: o.display },
  display: o.display,
  priority: o.priority ?? 'routine',
  status: o.status ?? 'draft',
  trackingStatus: o.trackingStatus ?? 'draft',
  orderedAt: '2026-12-03T17:05:00Z',
  orderedBy: { id: '00000000-0000-4000-8000-0000000000d1', displayName: 'Development Clinician' },
  ...(o.cancelReason ? { cancelReason: o.cancelReason } : {}),
})

/** The session and the visit; `orders` answers the list. Returns the API paths the page asked for. */
async function stubVisit(page: Page, permissions: string[], orders: () => { status: number; body: unknown }) {
  const urls: string[] = []
  page.on('request', (r) => {
    if (r.url().includes('/api/v1/')) urls.push(r.url())
  })
  // Registered first, so every route below wins over it: an unexpected call is a 404, never the stack.
  await page.route('**/api/v1/**', (r) => json(r, 404, problem(404, 'not-found')))
  await page.route('**/api/v1/auth/session', (r) => json(r, 200, {
    user: { id: '00000000-0000-4000-8000-0000000000d1', displayName: 'Development Clinician', roles: ['MD'], facilityIds: [FACILITY] },
    organization: { id: '00000000-0000-4000-8000-0000000000c1', name: 'Synthetic Clinic' },
    csrfToken: 'e2e-placeholder', idleExpiresAt: '2099-01-01T00:00:00Z', expiresAt: '2099-01-01T00:00:00Z', build: { version: 'e2e' },
  }))
  await page.route('**/api/v1/me', (r) => json(r, 200, {
    user: { id: '00000000-0000-4000-8000-0000000000d1', displayName: 'Development Clinician', roles: ['MD'], facilityIds: [FACILITY] },
    organization: { id: '00000000-0000-4000-8000-0000000000c1', name: 'Synthetic Clinic' }, permissions,
  }))
  await page.route('**/api/v1/booking/facilities?*', (r) => json(r, 200, { items: [{ id: FACILITY, name: 'Synthetic Clinic Main', timeZone: 'America/Los_Angeles' }] }))
  await page.route(`**/api/v1/encounters/${ENCOUNTER}`, (r) => json(r, 200, { id: ENCOUNTER, patientId: PATIENT, status: 'in-progress' }, { ETag: '"1"' }))
  await page.route('**/api/v1/orders?*', (r) => {
    const a = orders()
    return json(r, a.status, a.body)
  })
  return urls
}

test.describe('lab orders on a visit (mocked)', () => {
  test("lists the visit's orders, drafts first-class, cancelled folded, in Pacific time", async ({ page }) => {
    const urls = await stubVisit(page, MD, () => ({
      status: 200,
      body: { items: [
        order({ id: 'o1', display: 'Lipid panel', priority: 'stat' }),
        order({ id: 'o2', display: 'Hemoglobin A1c', status: 'active', trackingStatus: 'sent' }),
        order({ id: 'o3', display: 'TSH', status: 'revoked', trackingStatus: 'cancelled', cancelReason: 'Ordered on the wrong visit' }),
      ] },
    }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    const list = page.getByRole('list', { name: 'Orders on this visit' })
    await expect(list.getByText('Lipid panel')).toBeVisible()
    await expect(list.getByText('STAT')).toBeVisible()
    await expect(list.getByText('Draft, not signed')).toBeVisible()
    await expect(list.getByText('Sent to the lab')).toBeVisible()
    await expect(list.getByText(/9:05\sAM/).first()).toBeVisible()
    await expect(list.getByText('TSH')).toHaveCount(0)
    await expect(page.getByText('2 open · 1 not signed · 1 cancelled')).toBeVisible()
    await expect(page.getByRole('button', { name: 'New order' })).toBeVisible()
    // D13: opaque IDs only in the addresses.
    expect(urls.filter((u) => /Lipid|A1c|TSH/.test(decodeURIComponent(u)))).toEqual([])
  })

  test('MA reads the list without the New order action', async ({ page }) => {
    await stubVisit(page, MA, () => ({ status: 200, body: { items: [order({ id: 'o2', display: 'Hemoglobin A1c', status: 'active', trackingStatus: 'sent' })] } }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByText('Hemoglobin A1c')).toBeVisible()
    await expect(page.getByRole('button', { name: 'New order' })).toHaveCount(0)
  })

  test('a break-glass refusal shows Restricted chart and no orders', async ({ page }) => {
    await stubVisit(page, MD, () => ({ status: 403, body: problem(403, 'break-glass-required') }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByText('Restricted chart')).toBeVisible()
    await expect(page.getByRole('list', { name: 'Orders on this visit' })).toHaveCount(0)
  })

  test('a rate limit says so in plain words, with a retry', async ({ page }) => {
    await stubVisit(page, MD, () => ({ status: 429, body: problem(429, 'rate-limited') }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByRole('alert')).toContainText('Too many requests')
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
