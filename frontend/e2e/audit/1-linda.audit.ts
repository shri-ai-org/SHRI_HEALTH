import { randomUUID } from 'node:crypto'

import { expect, test, type Page } from '@playwright/test'

import { API, as, lindaId, openEncounter, readyOrWip, screenOk, todaysVisit, unsafe } from './audit'
import { ACCOUNTS, type Account } from './signIn.setup'

// Sena's demo flow for Linda Thompson (the 16 Nov plan on #85; D119), on the stack the demo-audit
// job builds like the demo server. A step whose screen isn't merged yet is skipped with the reason,
// so the job runs now and each step turns on as its screen lands (remove its `test.skip`).
// Synthetic data only.

// Not serial: one failing step must not hide the rest of the audit. One worker runs the file
// in order, so the IDs found by the earlier steps carry over.
test.describe.configure({ mode: 'default' })

let patientId = ''
let appointmentId = ''
let encounterId = ''

/** Open a page of Linda's as `who`. A failed step restarts the worker, which loses the IDs the
 *  earlier steps found, so any that are missing are read again first (her chart, today's
 *  appointment, her open visit). */
async function asLinda(page: Page, who: Account, path: () => string): Promise<void> {
  if (!patientId || !appointmentId || !encounterId) {
    await as(page, who, ACCOUNTS[who].start)
    patientId ||= await lindaId(page)
    appointmentId ||= (await todaysVisit(page, patientId))?.id ?? ''
    encounterId ||= (await openEncounter(page, patientId)) ?? ''
  }
  await as(page, who, path())
}

test('1. The front desk finds Linda from a few typed letters', async ({ page }) => {
  await as(page, 'frontdesk', '/patients/search')
  patientId = await lindaId(page)
  // The header's typed search (run 2: a combobox named "Search patients").
  const search = page.getByRole('combobox', { name: 'Search patients' }).first()
  await search.fill('Thomp')
  await expect.soft(page.getByText(/Thompson,? Linda|Linda Thompson/).first(), 'Linda is listed').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '01-search')
})

test('1b. Registration has the consent checkbox, and Register waits for it', async ({ page }) => {
  // The wizard's walk to its consent page, as e2e/frontOfficeRegisterNames.e2e.ts does, with a
  // fictional person (D112). Nothing is submitted: the audit stops at the consent page.
  await as(page, 'frontdesk', '/register/new')
  await readyOrWip(page, '01b-register', page.getByRole('heading', { name: 'Registration Form' }))
  await page.locator('#reg-firstName').fill('Avery')
  await page.locator('#reg-lastName').fill('Consentaudit')
  await page.locator('#reg-date').fill('04/12/1988')
  await page.getByRole('radio', { name: 'Female', exact: true }).click()
  await page.locator('#reg-phoneNo').fill('(408) 555-0142')
  await page.locator('#reg-address').fill('100 Sample Way')
  await page.locator('#reg-city').fill('San Jose')
  await page.locator('#reg-state').selectOption('CA')
  await page.locator('#reg-country').selectOption('US')
  await page.locator('#reg-zip').fill('95112')
  await page.locator('#reg-relationFirstname').fill('Jordan')
  await page.locator('#reg-relationLastname').fill('Sample')
  await page.locator('#reg-relationPhoneno').fill('(408) 555-0143')
  await page.locator('#reg-relation').selectOption({ index: 1 })
  const consent = page.getByRole('checkbox', { name: /^The patient agrees to: / })
  for (let step = 0; step < 9 && !(await consent.isVisible()); step += 1) await page.getByRole('button', { name: 'Next' }).click()
  await expect.soft(consent, 'the consent checkbox, worded from the required consents').toBeVisible()
  await expect.soft(consent, 'it starts unticked').not.toBeChecked()
  await page.getByRole('button', { name: 'Next' }).click()
  await expect.soft(page.getByText('The patient must agree to the consents before registering.'), 'Register waits for the box').toBeVisible()
  await screenOk(page, '01b-consent')
})

test("2. Check-in from today's outpatients", async ({ page }) => {
  await as(page, 'frontdesk', '/patients/outpatients')
  patientId ||= await lindaId(page)
  const visit = await todaysVisit(page, patientId)
  expect(visit, "Linda is booked on the clinic's day (the reset after 13:30 IST)").toBeTruthy()
  appointmentId = visit!.id
  const row = page.getByRole('listitem').filter({ hasText: /Thompson/ }).first()
  await expect.soft(row, "Linda's row on Outpatients").toBeVisible({ timeout: 15_000 })
  await screenOk(page, '02-outpatients')
  if (visit!.encounterId) {
    encounterId = visit!.encounterId
    return
  }
  if (visit!.status !== 'booked') {
    // Already checked in (an earlier run on the same day). The desk can't read encounters, so the
    // clinician steps read her open visit themselves (asLinda).
    await expect.soft(row.getByText(/Checked in|Waiting for consultation|With doctor|Ready for clinician/i).first(), `Linda's row shows her ${visit!.status} visit`).toBeVisible()
    return
  }
  // The audit checks the screen, then checks in through the API so the later steps have a visit.
  await expect.soft(row.getByRole('button', { name: /Check in/i }), 'Check in is offered').toBeVisible()
  const res = await page.request.post(`${API}/appointments/${appointmentId}/check-in`, {
    headers: { 'Idempotency-Key': randomUUID(), ...(await unsafe(page)) },
    data: { selfPay: true },
  })
  expect(res.status(), await res.text()).toBe(200)
  encounterId = ((await res.json()) as { encounterId: string }).encounterId
})

test('3. The medical assistant rooms Linda', async ({ page }) => {
  await asLinda(page, 'ma', () => `/patients/outpatients?flow=rooming&appointment=${appointmentId}`)
  await readyOrWip(page, '03-rooming', page.locator('#rooming-allergy').or(page.getByText(/Vitals/i)).first())
})

test("4. The doctor's chart: record, at a glance, History, Previous Visits", async ({ page }) => {
  await asLinda(page, 'doctor', () => `/clinician/patient/${patientId}/record`)
  await readyOrWip(page, '04-record', page.getByText(/At a glance/i).first())
  await expect.soft(page.getByText(/History/i).first(), 'History is on the record').toBeVisible()
  await asLinda(page, 'doctor', () => `/clinician/patient/${patientId}/appointments`)
  await expect.soft(page.getByText('Previous Visits').first(), 'Previous Visits').toBeVisible()
  await screenOk(page, '04-previous-visits')
})

test('5. Results with graphs over time', async ({ page }) => {
  await asLinda(page, 'doctor', () => `/clinician/patient/${patientId}/reports`)
  await readyOrWip(page, '05-results', page.getByRole('list', { name: 'Tests over time' }).or(page.locator('svg')).first())
})

test('6. Imaging with its illustrative image', async ({ page }) => {
  await asLinda(page, 'doctor', () => `/clinician/patient/${patientId}/reports`)
  const view = page.getByRole('button', { name: 'View image' }).first()
  await readyOrWip(page, '06-imaging-reports', view)
  await expect.soft(page.getByText(/illustrative images?, not diagnostic/i).first(), 'the image is labelled illustrative').toBeVisible()
  await view.click()
  await page.waitForURL(/\/radiology\/study\/[^/]+\/view/)
  await expect.soft(page.locator('p').filter({ hasText: /^Illustrative image · / }).first(), 'the viewer shows the image with its caption').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '06-imaging-viewer')
})

test('7. The AI visit summary: Accept, Edit or Reject', async ({ page }) => {
  // The summary is asked for, never decided here: Accept or Edit would write it into the note.
  await asLinda(page, 'doctor', () => `/clinician/encounter/${encounterId}/note`)
  const ask = page.getByRole('button', { name: 'Summarize this visit' })
  const summary = page.getByRole('region', { name: 'AI visit summary' })
  await readyOrWip(page, '07-note', ask.or(summary).first())
  if (await ask.isVisible()) await ask.click()
  const decision = summary.getByRole('group', { name: 'Decision for the AI visit summary' })
  await expect.soft(decision, 'the summary is ready with its decision').toBeVisible({ timeout: 30_000 })
  for (const choice of ['Accept', 'Edit', 'Reject']) {
    await expect.soft(decision.getByRole('button', { name: choice }), `${choice} is offered`).toBeEnabled()
  }
  await expect.soft(summary.getByRole('button', { name: /^Source: / }).first(), 'its statements cite records').toBeVisible()
  await screenOk(page, '07-ai-visit-summary')
})

test('8. ICD-10 suggestions, accepted or rejected one by one', async ({ page }) => {
  // The codes are asked for, never decided here: Accept would add a visit diagnosis.
  await asLinda(page, 'doctor', () => `/clinician/encounter/${encounterId}/note`)
  const ask = page.getByRole('button', { name: 'Suggest ICD-10 codes' })
  const codes = page.getByRole('list', { name: 'Suggested ICD-10-CM codes' })
  await readyOrWip(page, '08-note', ask.or(codes).first())
  if (await ask.isVisible()) await ask.click()
  const first = codes.getByRole('group', { name: /^Decision for / }).first()
  await expect.soft(first, 'each code has its own decision').toBeVisible({ timeout: 30_000 })
  await expect.soft(first.getByRole('button', { name: 'Accept' }), 'Accept is offered').toBeEnabled()
  await expect.soft(first.getByRole('button', { name: 'Reject' }), 'Reject is offered').toBeEnabled()
  await screenOk(page, '08-icd10-chips')
})

test('9. A prescription', async ({ page }) => {
  await asLinda(page, 'doctor', () => `/clinician/encounter/${encounterId}/rx`)
  await readyOrWip(page, '09-rx', page.getByLabel('Search the formulary'))
})

test('10. A follow-up request', async ({ page }) => {
  await asLinda(page, 'doctor', () => `/clinician/encounter/${encounterId}/follow-up`)
  await readyOrWip(page, '10-follow-up', page.getByRole('heading', { name: /follow-up/i }).first())
})

test('11. Check-out at the desk', async ({ page }) => {
  await as(page, 'frontdesk', '/patients/outpatients')
  const row = page.getByRole('listitem').filter({ hasText: /Thompson/ }).first()
  await expect.soft(row.getByRole('button', { name: /Check out/i }).or(row.getByText(/Checked in|Ready for clinician/i)).first(),
    'Linda is checked in, with check-out ahead').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '11-check-out')
})

test('12. Portal: her visit summaries', async ({ page }) => {
  await as(page, 'linda', '/portal/appointments')
  const past = page.getByRole('region', { name: 'Past Appointments' })
  const visit = past.getByRole('link').filter({ hasText: 'Visit summary' }).first()
  await readyOrWip(page, '12-portal-visits', visit)
  await visit.click()
  await page.waitForURL(/\/portal\/visit-summaries\//)
  await expect.soft(page.getByRole('heading', { name: 'Visit Summary' }), 'the summary opens').toBeVisible({ timeout: 15_000 })
  await expect.soft(page.getByText('Visit Date'), 'with its visit date').toBeVisible()
  await expect.soft(page.getByRole('button', { name: 'Open visit summary' }).or(page.getByText(/Held by your clinician/)).first(),
    'released to open, or held by the clinician (D90)').toBeVisible()
  await screenOk(page, '12-portal-visit-summary')
})

test('13. Portal: her lab results', async ({ page }) => {
  await as(page, 'linda', '/portal/test-results')
  const results = page.getByRole('list', { name: 'Your test results' })
  await readyOrWip(page, '13-portal-results', results)
  await expect.soft(page.getByRole('heading', { name: 'Over time' }), 'her results over time').toBeVisible()
  await expect.soft(results.getByText(/eGFR/).first(), 'her eGFR is listed').toBeVisible()
})

test('14. Portal: her medications, read only', async ({ page }) => {
  await as(page, 'linda', '/portal/prescriptions')
  await readyOrWip(page, '14-portal-medications', page.getByRole('list', { name: 'Your medications' }))
  await expect.soft(page.getByText(/omeprazole/i).first(), 'the refill-ready omeprazole is listed').toBeVisible()
})

test('14b. Portal: a refill request', async ({ page }) => {
  // The action and its confirmation are checked; the request is never sent (Cancel).
  await as(page, 'linda', '/portal/prescriptions')
  const med = page.getByRole('list', { name: 'Your medications' }).getByRole('listitem').filter({ hasText: /omeprazole/i }).first()
  const ask = med.getByRole('button', { name: /^Request a refill of omeprazole/i })
  const open = med.getByText(/^Refill (requested|approved|declined)$/)
  await readyOrWip(page, '14b-portal-refill', ask.or(open).first())
  if (!(await ask.isVisible())) return // a request from an earlier run is open, and its status shows
  await expect.soft(ask, 'Request refill is enabled').toBeEnabled()
  await ask.click()
  const confirm = page.getByRole('dialog', { name: 'Request a refill?' })
  await expect.soft(confirm, 'it asks before sending').toBeVisible()
  await expect.soft(confirm.getByRole('button', { name: 'Send request' }), 'Send request is offered').toBeEnabled()
  await screenOk(page, '14b-portal-refill')
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toBeHidden()
})

test('15. Billing shows Work in progress', async ({ page }) => {
  await as(page, 'frontdesk', '/payments')
  await expect.soft(page.getByText(/Work in progress/i).first(), 'billing is Work in progress').toBeVisible()
  await screenOk(page, '15-billing-wip')
})

test('16. Orders and referrals show Work in progress (after the demo; checked in 3-wip.audit.ts)', async ({ page }) => {
  await as(page, 'doctor', '/clinician/orders/sets')
  await expect.soft(page.getByText(/This feature is work in progress/i).first(), 'orders are Work in progress').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '16-orders-wip')
})

test('17. Administration: users and roles, FHIR view, partner messages (read only)', async ({ page }) => {
  await as(page, 'admin', '/')
  await expect(page.getByRole('link', { name: 'Administration' }).first(), 'Administration is in the menu').toBeVisible({ timeout: 15_000 })
  await as(page, 'admin', '/admin/users')
  await expect.soft(page.getByText('Front desk').first(), 'the roles are listed').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '17-admin-users')
  await as(page, 'admin', '/admin/integrations')
  await expect.soft(page.getByText('Partner messages').first(), 'partner messages open').toBeVisible({ timeout: 15_000 })
  await screenOk(page, '17-admin-integrations')
  await as(page, 'admin', '/admin/fhir')
  await page.getByLabel('Patient', { exact: true }).fill('Thomp')
  await page.getByRole('button', { name: 'Search' }).click()
  await page.getByRole('button', { name: /Thompson/ }).first().click()
  await expect.soft(page.getByText(/FHIR R4 record/).first(), "Linda's FHIR record opens").toBeVisible({ timeout: 15_000 })
  await expect.soft(page.getByLabel('Resources by type').getByText(/Patient/), 'it holds her Patient resource').toBeVisible()
  await screenOk(page, '17-admin-fhir')
})

test('17b. The front desk has no Administration entry', async ({ page }) => {
  await as(page, 'frontdesk', '/')
  await expect(page.getByRole('link', { name: 'Administration' })).toHaveCount(0)
})
