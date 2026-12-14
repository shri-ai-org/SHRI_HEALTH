import { expect, test } from '@playwright/test'

import { as, screenOk } from './audit'

// The screens behind the deploy kit's demo flags (8 Dec): history search in the doctors' portal's
// patient search (#565) and Administration > AI features in the front office (#567), built "on" for
// demo servers (SHRI_DEMO=true). Each must be on screen, not left behind an "off" flag. The
// server's to-do notes (#572) stay off until their routes are on main. Synthetic data only.

test('Flags: the doctor\'s patient search offers "Search by history"', async ({ page }) => {
  await as(page, 'doctor', '/clinician/')
  await page.keyboard.press('/')                          // "type / from anywhere"
  const box = page.getByRole('combobox', { name: 'Patient search' }).first()
  await expect(box, 'the patient search opens').toBeVisible({ timeout: 15_000 })
  await box.fill('HbA1c over 9')                          // not a name, MRN, phone or date of birth
  await expect(page.getByRole('option', { name: /Search by history/ }), 'the history offer').toBeVisible({ timeout: 15_000 })
  await screenOk(page, 'flags-history-search')
})

test('Flags: the administrator sees Administration > AI features', async ({ page }) => {
  await as(page, 'admin', '/admin/ai-features')
  await expect(page.getByRole('list', { name: 'AI features' }), 'the AI features list').toBeVisible({ timeout: 15_000 })
  await screenOk(page, 'flags-admin-ai-features')
})
