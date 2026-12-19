import { expect, test, type Page, type Route } from '@playwright/test'

import { frontOfficeAdminPort } from '../playwright.config'

// MOCKED NETWORK: Administration > AI features in the front office (D125, D128;
// VITE_FEATURE_ADMIN_AI_SETTINGS=on). The session, /me and the AI settings are answered at the
// browser as the contract does, so it runs without the stack. Synthetic values only.

const ADMIN = process.env.ADMIN_URL ?? `http://localhost:${frontOfficeAdminPort}`
const json = (route: Route, status: number, body: unknown, headers: Record<string, string> = {}) =>
  route.fulfill({ status, headers, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })
const problem = (status: number, code: string) => ({ type: 'about:blank', title: code, status, code })
const USER = { id: '00000000-0000-4000-8000-0000000000a1', displayName: 'Development Administrator', roles: ['ADM'], facilityIds: [] }
const ORG = { id: '00000000-0000-4000-8000-0000000000c1', name: 'Synthetic Clinic' }

async function stubs(page: Page, o: { permissions: string[]; put?: { status: number; body: unknown } }) {
  let version = 3
  let roles = ['MD', 'APP', 'RN', 'MA']
  const puts: Array<{ body: unknown; ifMatch: string | undefined }> = []
  const settings = () => ({ clinicEnabled: true, features: [{ feature: 'chart-summary', enabled: true }, { feature: 'assistant', enabled: true, roles }] })
  await page.route('**/api/v1/**', (r) => json(r, 404, problem(404, 'not-found')))
  await page.route('**/api/v1/auth/session', (r) =>
    json(r, 200, { user: USER, organization: ORG, csrfToken: 'e2e-placeholder', idleExpiresAt: '2099-01-01T00:00:00Z', expiresAt: '2099-01-01T00:00:00Z', build: { version: 'e2e' } }),
  )
  await page.route('**/api/v1/me', (r) => json(r, 200, { user: USER, organization: ORG, permissions: o.permissions }))
  await page.route('**/api/v1/ai-settings', (r) => {
    if (r.request().method() === 'PUT') {
      const body = r.request().postDataJSON() as { features?: { feature: string; roles?: string[] }[] }
      puts.push({ body, ifMatch: r.request().headers()['if-match'] })
      if (o.put) return json(r, o.put.status, o.put.body)
      roles = body.features?.find((f) => f.feature === 'assistant')?.roles ?? roles
      version += 1
    }
    return json(r, 200, settings(), { ETag: `"${version}"` })
  })
  return puts
}

test('MOCKED: an administrator turns a role off with a reason; Save sends it over the version read', async ({ page }) => {
  const puts = await stubs(page, { permissions: ['ai-settings:read', 'ai-settings:update'] })
  await page.goto(`${ADMIN}/admin/ai-features`)
  const list = page.getByRole('list', { name: 'AI features' })
  await expect(list.getByRole('switch', { name: 'Chart summary' })).toBeChecked()
  const ma = list.getByRole('switch', { name: 'Assistant for medical assistants' })
  await expect(ma).toBeChecked()
  await ma.click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('list', { name: 'Changes to save' })).toHaveText('Assistant for medical assistants: off')
  await expect(dialog.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await dialog.getByLabel(/Why is it turned off/).fill('MA pilot paused')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Saved. The changes apply from the next AI request.')).toBeVisible()
  expect(puts).toEqual([{ body: { clinicEnabled: true, features: [{ feature: 'assistant', enabled: true, roles: ['MD', 'APP', 'RN'], reason: 'MA pilot paused' }] }, ifMatch: '"3"' }])
  await expect(list.getByRole('switch', { name: 'Assistant for medical assistants' })).not.toBeChecked()
})

test('MOCKED: a 412 says someone else changed the settings', async ({ page }) => {
  await stubs(page, { permissions: ['ai-settings:read', 'ai-settings:update'], put: { status: 412, body: problem(412, 'precondition-failed') } })
  await page.goto(`${ADMIN}/admin/ai-features`)
  await page.getByRole('list', { name: 'AI features' }).getByRole('switch', { name: 'Assistant for front desk' }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Someone else changed these settings. Reload to see the current ones.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Reload' })).toBeVisible()
})

test('MOCKED: read-only without ai-settings:update', async ({ page }) => {
  await stubs(page, { permissions: ['ai-settings:read'] })
  await page.goto(`${ADMIN}/admin/ai-features`)
  await expect(page.getByRole('switch', { name: 'AI features for the clinic' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0)
})

test('MOCKED: no AI features section without ai-settings:read', async ({ page }) => {
  await stubs(page, { permissions: ['roles:read'] })
  await page.goto(`${ADMIN}/admin/users`)
  await expect(page.getByRole('link', { name: 'AI features' })).toHaveCount(0)
})
