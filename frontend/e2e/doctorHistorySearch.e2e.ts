import { expect, test, type Page } from '@playwright/test'

// MOCKED: search by history in the doctors' portal's patient search (D125), on the development
// preview (/dev/history-search-preview, VITE_HISTORY_SEARCH_PREVIEW=on), whose stand-ins answer
// the translation and the search, so every state runs without #505 or the search route.
// Synthetic data only.

const PREVIEW = process.env.HISTORY_PREVIEW_URL ?? 'http://localhost:5198/dev/history-search-preview'
const QUESTION = 'diabetics with an A1c over 9 last year'

async function ask(page: Page, answer: string, text = QUESTION) {
  await page.goto(PREVIEW)
  await page.getByRole('radio', { name: answer }).check()
  const box = page.getByRole('combobox', { name: 'Patient search' })
  await box.fill(text)
  return page.getByRole('region', { name: 'Patient search preview' })
}

test('MOCKED: the offer comes first for a question and never for a phone, a date or an MRN', async ({ page }) => {
  const panel = await ask(page, 'A good translation')
  await expect(panel.getByRole('option').first()).toHaveText(`Search by history: ‘${QUESTION}’`)
  for (const text of ['(408) 555-0142', '04/12/1969', 'RFM-000003']) {
    await panel.getByRole('combobox', { name: 'Patient search' }).fill(text)
    await expect(panel.getByRole('option', { name: /Search by history/ })).toHaveCount(0)
  }
})

test('MOCKED: chips, then results with the count and paging; nothing personal in the address', async ({ page }) => {
  const urls: string[] = []
  page.on('request', (r) => urls.push(r.url()))
  const panel = await ask(page, 'Many patients')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  const chips = panel.getByRole('list', { name: 'Search criteria' })
  await expect(chips).toContainText('Hemoglobin A1c over 9%, Jan 1, 2025 to Dec 31, 2025')
  const remove = panel.getByRole('button', { name: 'Remove metformin (active)' })
  expect((await remove.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
  await remove.click()
  await expect(chips).not.toContainText('metformin')
  await panel.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(panel.getByRole('status')).toHaveText('137 patients · page 1 of 3')
  await expect(panel.getByRole('list', { name: 'History search results' }).getByRole('listitem')).toHaveCount(50)
  await panel.getByRole('button', { name: 'Next page' }).click()
  await expect(panel.getByRole('status')).toHaveText('137 patients · page 2 of 3')
  // D13: neither the question nor the criteria travel in an address.
  expect(urls.filter((u) => /diabetics|A1c|metformin/i.test(decodeURIComponent(u)))).toEqual([])
  expect(page.url()).toBe(PREVIEW)
})

test('MOCKED: terms not understood are listed; no patients says so', async ({ page }) => {
  let panel = await ask(page, 'With terms not understood')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  await expect(panel.getByText('I can’t search for “smokers” yet; showing all matches for the rest.')).toBeVisible()
  panel = await ask(page, 'No patients')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  await panel.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(panel.getByText('No patients match these criteria. To find more, remove a criterion or widen the dates.')).toBeVisible()
})

test('MOCKED: every refusal reads in plain words', async ({ page }) => {
  let panel = await ask(page, '403 role not allowed')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  await expect(panel.getByRole('option', { name: /Search by history/ })).toHaveCount(0)

  panel = await ask(page, '409 switch off')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  await expect(panel.getByRole('alert')).toContainText('turned off “History search”')

  panel = await ask(page, 'Timeout')
  await panel.getByRole('option', { name: /Search by history/ }).click()
  await expect(panel.getByRole('alert')).toContainText('taking too long')
  await expect(panel.getByRole('button', { name: 'Try again' })).toBeVisible()

  for (const [answer, words] of [
    ['422 search refused', 'needs at least one criterion'],
    ['429 too many searches', '30 history searches an hour'],
  ] as const) {
    panel = await ask(page, answer)
    await panel.getByRole('option', { name: /Search by history/ }).click()
    await panel.getByRole('button', { name: 'Search', exact: true }).click()
    await expect(panel.getByRole('alert')).toContainText(words)
  }
})
