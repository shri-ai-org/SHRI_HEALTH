import { expect, test, type Page, type Route } from '@playwright/test'

// MOCKED NETWORK: signing a refill draft from the "Draft, not signed" panel on /refills (doctors'
// portal, VITE_FEATURE_REFILL_REQUESTS=on). Every API call the walk makes (/me with the role, the
// refill list and its approval, the draft, the safety check, the override, the pharmacy and Sign) is
// answered at the browser as #415's and the prescriptions contract do, so it runs without the stack.
// A real-API walk needs a rebuilt stack with a renewal draft. Synthetic values only.

const DOCTORS = 'http://localhost:5191'
const PATIENT = '00000000-0000-4000-8000-00000000e2e1'
const RX = '00000000-0000-4000-8000-00000000e2e2'
const DRUG = 'lisinopril 10 MG Oral Tablet'
const json = (route: Route, status: number, body: unknown, headers: Record<string, string> = {}) =>
  route.fulfill({ status, headers, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })
const problem = (status: number, code: string, extra: object = {}) => ({ type: 'about:blank', title: code, status, code, ...extra })

interface Opts {
  role: 'MD' | 'APP' | 'RN'
  pharmacy?: boolean
  alert?: boolean
  sign?: { status: number; body: unknown }
}

/** The stubs: one open refill request; approving it makes the draft the panel signs. Returns the calls made. */
async function stubs(page: Page, o: Opts) {
  const calls: string[] = []
  let version = 1
  let checked = false
  let overridden = false
  let pharmacyId: string | undefined = o.pharmacy === false ? undefined : 'ph-1'
  let status = 'draft'
  const rx = () => ({
    id: RX, patientId: PATIENT, status, medication: { text: DRUG, codings: [] }, dosageText: '1 tablet by mouth daily', quantity: { value: 30, unit: 'tablet' },
    ...(pharmacyId ? { pharmacyId } : {}), ...(checked ? { safetyCheckedAt: new Date().toISOString() } : {}),
    ...(status !== 'draft' ? { signedAt: new Date().toISOString() } : {}),
    alerts: o.alert && checked ? [{ id: 'al-1', kind: 'allergy', severity: 'high', message: 'Allergy recorded to a related drug.', overrideRequired: true, ...(overridden ? { override: { reason: 'r' } } : {}) }] : [],
    transmission: { status: status === 'draft' ? 'not-sent' : 'queued' }, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(),
  })
  await page.route('**/api/v1/me', (r) => json(r, 200, {
    user: { id: '00000000-0000-4000-8000-0000000000d1', displayName: 'Development Clinician', roles: [o.role], facilityIds: [] },
    organization: { id: '00000000-0000-4000-8000-0000000000c1', name: 'Synthetic Clinic' }, permissions: ['refill-requests:read', 'prescriptions:read'],
  }))
  await page.route('**/api/v1/refill-requests?*', (r) => json(r, 200, { items: [{
    id: 'rr-1', type: 'renewal', status: 'requested', patientId: PATIENT, prescriptionId: '00000000-0000-4000-8000-00000000e2e0', display: DRUG,
    dosageText: '1 tablet by mouth daily', requestedAt: new Date(Date.now() - 3_600_000).toISOString(), restricted: false,
  }] }))
  await page.route('**/api/v1/refill-requests/*/respond', (r) => json(r, 200, { id: 'rr-1', status: 'completed', newPrescriptionId: RX, respondedAt: new Date().toISOString() }))
  await page.route(`**/api/v1/prescriptions/${RX}`, (r) => {
    if (r.request().method() === 'PATCH') {
      calls.push(`pharmacy:${(r.request().postDataJSON() as { pharmacyId: string }).pharmacyId}`)
      pharmacyId = (r.request().postDataJSON() as { pharmacyId: string }).pharmacyId
      checked = false
      version += 1
    }
    return json(r, 200, rx(), { ETag: `"${version}"` })
  })
  await page.route(`**/api/v1/prescriptions/${RX}/safety-check`, (r) => {
    calls.push('check')
    checked = true
    version += 1
    return json(r, 200, { prescriptionId: RX, checkedAt: new Date().toISOString(), alerts: rx().alerts })
  })
  await page.route('**/api/v1/alerts/*/override', (r) => {
    calls.push(`override:${(r.request().postDataJSON() as { reason: string }).reason}`)
    overridden = true
    version += 1
    return json(r, 200, {})
  })
  await page.route(`**/api/v1/prescriptions/${RX}/sign-and-send`, (r) => {
    calls.push(`sign:${r.request().headers()['if-match']}:${Boolean(r.request().headers()['idempotency-key'])}`)
    if (o.sign && o.sign.status !== 200) return json(r, o.sign.status, o.sign.body)
    status = 'active'
    return json(r, 200, rx())
  })
  await page.route('**/api/v1/pharmacies?*', (r) => json(r, 200, { items: [{ id: 'ph-9', name: 'Example Pharmacy', active: true, mailOrder: false, address: { city: 'San Jose', state: 'CA' } }] }))
  return calls
}

/** Approve the one request; the panel shows its draft. */
async function approve(page: Page) {
  await page.goto(`${DOCTORS}/refills`)
  const button = page.getByRole('button', { name: `Approve the refill of ${DRUG}`, exact: false }).first()
  const on = await button.waitFor({ timeout: 15_000 }).then(() => true, () => false)
  test.skip(!on, 'the refill screen is off in this build (VITE_FEATURE_REFILL_REQUESTS)')
  await button.click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Approve' }).click()
  const item = page.getByRole('list', { name: 'Draft prescriptions approved in this session' }).getByRole('listitem').first()
  await expect(item.getByText('Draft, not signed')).toBeVisible()
  return item
}

for (const role of ['MD', 'APP'] as const) {
  test(`MOCKED: ${role} runs the check, overrides a high alert with a reason, and signs`, async ({ page }) => {
    const calls = await stubs(page, { role, alert: true })
    const item = await approve(page)
    await item.getByRole('button', { name: 'Run the safety check' }).click()
    await expect(item.getByText('Allergy recorded to a related drug.')).toBeVisible()
    await expect(item.getByRole('button', { name: 'Sign and send' })).toBeDisabled()
    await item.getByLabel('Reason for overriding').fill('Tolerated it for two years')
    await item.getByRole('button', { name: 'Override' }).click()
    await item.getByRole('button', { name: 'Sign and send' }).click()
    await expect(item.getByText('Signed', { exact: true })).toBeVisible()
    expect(calls).toEqual(['check', 'override:Tolerated it for two years', 'sign:"3":true'])
  })
}

test('MOCKED: another role sees the draft without Sign', async ({ page }) => {
  await stubs(page, { role: 'RN' })
  const item = await approve(page)
  await expect(item.getByRole('heading', { name: 'Review and sign' })).toHaveCount(0)
})

test('MOCKED: a missing pharmacy is asked for, and a stale check is said in words', async ({ page }) => {
  const calls = await stubs(page, { role: 'MD', pharmacy: false, sign: { status: 422, body: problem(422, 'business-rule-violation', { errors: [{ pointer: '/alerts', code: 'safety-check-stale' }] }) } })
  const item = await approve(page)
  await expect(item.getByText('Choose a pharmacy before signing.')).toBeVisible()
  await item.getByLabel('Pharmacy').fill('Example')
  await item.getByRole('button', { name: /Example Pharmacy/ }).click()
  await item.getByRole('button', { name: 'Run the safety check' }).click()
  await item.getByRole('button', { name: 'Sign and send' }).click()
  await expect(item.getByText('Run the safety check again: the draft changed since it was last checked.')).toBeVisible()
  expect(calls.slice(0, 2)).toEqual(['pharmacy:ph-9', 'check'])
})

test('MOCKED: a break-glass 403 says "Restricted chart"', async ({ page }) => {
  await stubs(page, { role: 'MD', sign: { status: 403, body: problem(403, 'break-glass-required') } })
  const item = await approve(page)
  await item.getByRole('button', { name: 'Run the safety check' }).click()
  await item.getByRole('button', { name: 'Sign and send' }).click()
  await expect(item.getByText(/^Restricted chart\./)).toBeVisible()
})
