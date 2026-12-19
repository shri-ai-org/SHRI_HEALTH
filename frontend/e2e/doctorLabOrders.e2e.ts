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
const RN = ['orders:read', 'orders:create', 'lab-compendium:read']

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
  // The patient's banner: the patient and the lists the banner reads (allergies, coverages), empty.
  await page.route(`**/api/v1/patients/${PATIENT}/*`, (r) => json(r, 200, { items: [] }))
  await page.route(`**/api/v1/patients/${PATIENT}`, (r) => json(r, 200, {
    id: PATIENT, mrn: 'E2E-000001', name: { given: ['Example'], family: 'Patient' }, birthDate: '1970-01-01', gender: 'female',
  }, { ETag: '"1"' }))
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

  test('a draft made from the assistant in this tab is marked "Suggested by the assistant"', async ({ page }) => {
    await page.addInitScript(() => sessionStorage.setItem('shri.orders.suggested-drafts', JSON.stringify(['o1'])))
    await stubVisit(page, MD, () => ({ status: 200, body: { items: [order({ id: 'o1', display: 'Urine albumin-creatinine ratio' }), order({ id: 'o2', display: 'Lipid panel' })] } }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    const list = page.getByRole('list', { name: 'Orders on this visit' })
    await expect(list.getByRole('listitem').filter({ hasText: 'Urine albumin' }).getByText('Suggested by the assistant')).toBeVisible()
    await expect(list.getByRole('listitem').filter({ hasText: 'Lipid panel' }).getByText('Suggested by the assistant')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Sign and send Urine albumin-creatinine ratio' })).toBeVisible()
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

  test('drafts a lab test from the compendium and lists it as Draft, not signed', async ({ page }) => {
    const items: unknown[] = [order({ id: 'o2', display: 'Hemoglobin A1c', status: 'active', trackingStatus: 'sent' })]
    const posts: Array<{ body: Record<string, unknown>; key: string | undefined }> = []
    const urls = await stubVisit(page, RN, () => ({ status: 200, body: { items } }))
    await page.route('**/api/v1/lab-compendium?*', (r) => json(r, 200, { items: [
      { id: 't1', name: 'Lipid panel', providerName: 'Example Lab', specimenType: 'Serum', requiresFasting: true, category: 'laboratory', code: { text: 'Lipid panel' } },
    ] }))
    await page.route('**/api/v1/orders', (r) => {
      const body = r.request().postDataJSON() as Record<string, unknown>
      posts.push({ body, key: r.request().headers()['idempotency-key'] })
      if (posts.length === 1) return json(r, 409, problem(409, 'duplicate-order', { errors: [{ pointer: '/testId', code: 'duplicate-order' }] }))
      items.unshift(order({ id: 'o9', display: 'Lipid panel', priority: body.priority as string }))
      return json(r, 201, items[0])
    })
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await page.getByRole('button', { name: 'New order' }).click()
    await expect(page).toHaveURL(`${DOCTORS}/encounter/${ENCOUNTER}/orders/new`)
    await page.getByLabel('Search lab tests').fill('lipid')
    await page.getByRole('button', { name: /Lipid panel/ }).click()
    await page.getByRole('combobox').selectOption('urgent')
    await page.getByRole('button', { name: 'Save as draft' }).click()
    await expect(page.getByRole('alert')).toContainText('last 7 days')
    await page.getByLabel(/Why order it again/).fill('Repeat after the new dose')
    await page.getByRole('button', { name: 'Order again anyway' }).click()
    await expect(page).toHaveURL(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    const list = page.getByRole('list', { name: 'Orders on this visit' })
    await expect(list.getByText('Lipid panel')).toBeVisible()
    await expect(list.getByText('Draft, not signed')).toBeVisible()
    expect(posts.map((p) => p.body)).toEqual([
      { patientId: PATIENT, encounterId: ENCOUNTER, testId: 't1', priority: 'urgent' },
      { patientId: PATIENT, encounterId: ENCOUNTER, testId: 't1', priority: 'urgent', duplicateOverrideReason: 'Repeat after the new dose' },
    ])
    expect(posts.every((p) => Boolean(p.key))).toBe(true)
    expect(posts[0]?.key).not.toBe(posts[1]?.key)
    // D13: opaque IDs only in the addresses; the reason never travels in a URL.
    expect(urls.filter((u) => decodeURIComponent(u).includes('Repeat after'))).toEqual([])
  })

  test('signs and sends a draft: the version read, then the server says the draft changed', async ({ page }) => {
    let version = 1
    let tracking = 'draft'
    const signs: Array<{ ifMatch: string | undefined; key: string | undefined }> = []
    const current = () => order({ id: 'o1', display: 'Lipid panel', status: tracking === 'draft' ? 'draft' : 'active', trackingStatus: tracking })
    await stubVisit(page, MD, () => ({ status: 200, body: { items: [current()] } }))
    await page.route('**/api/v1/orders/o1', (r) => json(r, 200, current(), { ETag: `"${version}"` }))
    await page.route('**/api/v1/orders/o1/sign-and-send', (r) => {
      signs.push({ ifMatch: r.request().headers()['if-match'], key: r.request().headers()['idempotency-key'] })
      if (signs.length === 1) {
        version = 2 // someone changed the draft after it was read
        return json(r, 412, problem(412, 'precondition-failed'), { ETag: '"2"' })
      }
      tracking = 'sent'
      return json(r, 200, current())
    })
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await page.getByRole('button', { name: 'Sign and send Lipid panel' }).click()
    const dialog = page.getByRole('alertdialog')
    await dialog.getByRole('button', { name: 'Sign and send' }).click()
    await expect(dialog.getByRole('alert')).toContainText('changed since you opened it')
    await dialog.getByRole('button', { name: 'Sign and send' }).click()
    await expect(page.getByText('Signed and sent: Lipid panel.')).toBeVisible()
    await expect(page.getByRole('list', { name: 'Orders on this visit' }).getByText('Sent to the lab')).toBeVisible()
    expect(signs.map((s) => s.ifMatch)).toEqual(['"1"', '"2"'])
    expect(signs.every((s) => Boolean(s.key))).toBe(true)
  })

  test('RN sees no Sign and send', async ({ page }) => {
    await stubVisit(page, RN, () => ({ status: 200, body: { items: [order({ id: 'o1', display: 'Lipid panel' })] } }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByText('Draft, not signed')).toBeVisible()
    await expect(page.getByRole('button', { name: /Sign and send/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'New order' })).toBeVisible()
  })

  test('cancels a signed order with a reason; the order stays visible, folded, with it', async ({ page }) => {
    let tracking = 'sent'
    let cancelReason: string | undefined
    const cancels: Array<{ body: unknown; ifMatch: string | undefined; key: string | undefined }> = []
    const current = () => order({ id: 'o2', display: 'Hemoglobin A1c', status: tracking === 'cancelled' ? 'revoked' : 'active', trackingStatus: tracking, ...(cancelReason ? { cancelReason } : {}) })
    const urls = await stubVisit(page, MD, () => ({ status: 200, body: { items: [current()] } }))
    await page.route('**/api/v1/orders/o2', (r) => json(r, 200, current(), { ETag: '"7"' }))
    await page.route('**/api/v1/orders/o2/cancel', (r) => {
      const body = r.request().postDataJSON() as { reason: string }
      cancels.push({ body, ifMatch: r.request().headers()['if-match'], key: r.request().headers()['idempotency-key'] })
      tracking = 'cancelled'
      cancelReason = body.reason
      return json(r, 200, current())
    })
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await page.getByRole('button', { name: 'Cancel Hemoglobin A1c' }).click()
    const dialog = page.getByRole('alertdialog')
    await dialog.getByLabel('Cancellation reason').selectOption('Ordered in error')
    await dialog.getByLabel(/Anything to add/).fill('Wrong visit')
    await dialog.getByRole('button', { name: 'Void this order' }).click()
    await expect(page.getByText('Cancelled: Hemoglobin A1c. The lab is told.')).toBeVisible()
    expect(cancels).toHaveLength(1)
    expect(cancels[0]).toMatchObject({ body: { reason: 'Ordered in error. Wrong visit' }, ifMatch: '"7"' })
    expect(cancels[0]?.key).toBeTruthy()
    await expect(page.getByText('No orders on this visit yet.')).toBeVisible()
    await page.getByRole('button', { name: /cancelled/i }).click()
    await expect(page.getByRole('list', { name: 'Cancelled orders on this visit' }).getByText('Cancelled: Ordered in error. Wrong visit')).toBeVisible()
    // D13: the reason travels only in the body.
    expect(urls.filter((u) => decodeURIComponent(u).includes('Wrong visit'))).toEqual([])
  })

  test('MA sees no Sign and send or Cancel order', async ({ page }) => {
    await stubVisit(page, MA, () => ({ status: 200, body: { items: [order({ id: 'o1', display: 'Lipid panel' }), order({ id: 'o2', display: 'Hemoglobin A1c', status: 'active', trackingStatus: 'sent' })] } }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByText('Hemoglobin A1c')).toBeVisible()
    await expect(page.getByRole('button', { name: /Sign and send|Cancel / })).toHaveCount(0)
  })

  test("the visit screen's Orders link: shown with orders:read, hidden without", async ({ page }) => {
    const visit = async (permissions: string[]) => {
      await stubVisit(page, permissions, () => ({ status: 200, body: { items: [] } }))
      await page.route(`**/api/v1/encounters/${ENCOUNTER}`, (r) => json(r, 200, {
        id: ENCOUNTER, patientId: PATIENT, status: 'in-progress', class: 'AMB', createdAt: '2026-12-03T17:00:00Z', startedAt: '2026-12-03T17:00:00Z',
        participants: [{ role: 'rendering', practitionerId: '00000000-0000-4000-8000-0000000000d1' }], diagnoses: [],
      }, { ETag: '"1"' }))
      // The chart's lists the visit screen reads (allergies, coverages…): empty.
      await page.route(`**/api/v1/encounters/${ENCOUNTER}/notes*`, (r) => json(r, 200, { items: [] }))
      for (const list of ['allergies', 'coverages', 'problems']) await page.route(`**/api/v1/patients/${PATIENT}/${list}*`, (r) => json(r, 200, { items: [] }))
      await page.route(`**/api/v1/patients/${PATIENT}`, (r) => json(r, 200, {
        id: PATIENT, mrn: 'E2E-000001', name: { given: ['Example'], family: 'Patient' }, birthDate: '1970-01-01', gender: 'female',
      }, { ETag: '"1"' }))
      await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/note`)
    }
    await visit(MA)
    const link = page.getByRole('button', { name: 'Orders', exact: true })
    await expect(link).toBeVisible()
    expect((await link.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
    await link.click()
    await expect(page).toHaveURL(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await page.unrouteAll({ behavior: 'ignoreErrors' })
    await visit(['lab-compendium:read'])
    await expect(page.getByRole('button', { name: 'Prescribe' }).or(page.getByRole('button', { name: 'Follow-up' })).or(page.getByText('Example Patient')).first()).toBeVisible()
    await expect(page.getByRole('button', { name: 'Orders', exact: true })).toHaveCount(0)
  })

  test('a rate limit says so in plain words, with a retry', async ({ page }) => {
    await stubVisit(page, MD, () => ({ status: 429, body: problem(429, 'rate-limited') }))
    await page.goto(`${DOCTORS}/encounter/${ENCOUNTER}/orders`)
    await expect(page.getByRole('alert')).toContainText('Too many requests')
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
