import { expect, test } from '@playwright/test'

import { as, lindaId, openEncounter, screenOk } from './audit'

// Order sets and referrals come after the demo (Thulasi; Vimal on #85, 18 Nov): in the doctors'
// portal their menu items and addresses must open the shared "Work in progress" screen, never an
// error, "No screen at this address" or a blank page. A visit's lab orders are real screens now
// (VITE_FEATURE_LAB_ORDERS, on for demo servers), checked on Linda's open visit. Synthetic data only.

for (const [name, path, heading] of [
  ['orders', '/clinician/orders/sets', 'Orders'],
  ['referrals', '/clinician/referrals', 'Referrals'],
] as const) {
  test(`WIP: ${name} opens Work in progress`, async ({ page }) => {
    await as(page, 'doctor', path)
    await expect(page.getByRole('heading', { name: heading }).first(), `${name}: its heading`).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText(/This feature is work in progress/i), `${name}: Work in progress`).toBeVisible()
    await screenOk(page, `wip-${name.replace(/ /g, '-')}`)
  })
}

test("Orders on a visit: the visit's lab orders and a new order are real screens", async ({ page }) => {
  await as(page, 'doctor', '/clinician/')
  const encounter = await openEncounter(page, await lindaId(page))
  expect(encounter, 'needs Linda checked in (1-linda.audit.ts step 2 runs first)').toBeTruthy()
  for (const [path, heading, ready, name] of [
    [`/clinician/encounter/${encounter}/orders`, 'Orders', /No orders on this visit yet|\d+ open/, 'orders-visit'],
    [`/clinician/encounter/${encounter}/orders/new`, 'New order', /One lab test, saved as a draft on this visit/, 'orders-new'],
  ] as const) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    await expect.soft(page.getByRole('heading', { name: heading, exact: true }).first(), `${name}: its heading`).toBeVisible({ timeout: 15_000 })
    await expect.soft(page.getByText(ready).first(), `${name}: the real screen`).toBeVisible()
    await expect.soft(page.getByText(/work in progress/i), `${name}: not Work in progress`).toHaveCount(0)
    await expect.soft(page.getByRole('alert'), `${name}: no failed read`).toHaveCount(0)
    await screenOk(page, name)
  }
})

test('WIP: the doctor reaches Orders and Referrals from the menu', async ({ page }) => {
  await as(page, 'doctor', '/clinician/')
  // Both sit behind "More" on the rail (secondary items).
  const more = page.getByRole('button', { name: 'More' }).first()
  if (await more.isVisible()) await more.click()
  for (const label of ['Orders', 'Referrals']) {
    await expect(page.getByRole('link', { name: label }).first(), `${label} is on the menu`).toBeVisible({ timeout: 15_000 })
  }
  await page.getByRole('link', { name: 'Referrals' }).first().click()
  await expect(page.getByText(/This feature is work in progress/i)).toBeVisible({ timeout: 15_000 })
  await screenOk(page, 'wip-menu-referrals')
})
