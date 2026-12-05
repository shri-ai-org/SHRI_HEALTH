import { expect, test } from '@playwright/test'

// MOCKED, NO API: the Clinical Copilot's patient mode (D127, D128) on the doctors' portal's
// development-only preview (dev/CopilotPreview.tsx), which answers with synthetic data. It checks the
// bubble's own conversation: starters, cited answers, the trend chart, drafts and each refusal.
// doctorCopilot.e2e.ts runs the same screen against the real API with only the AI stubbed.

const PREVIEW = process.env.PREVIEW_URL ?? 'http://localhost:5198/dev/copilot-preview'

test('MOCKED: a starter gets a cited answer, the trend chart and drafts; Confirm only on the follow-up for MD', async ({ page }) => {
  await page.goto(PREVIEW)
  const panel = page.getByRole('region', { name: 'Assistant' })
  await panel.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(panel.getByText(/HbA1c rose from 6.8%/)).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Source: HbA1c, Nov 14, 2023' })).toBeVisible()
  await expect(panel.getByRole('region', { name: 'Hemoglobin A1c' })).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Review follow-up in 12 weeks' })).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Create draft order' })).toBeVisible()
  await expect(panel.getByText('Referring from here isn’t available yet.')).toBeVisible()
  // As an RN, the same suggestions come without the button.
  await page.getByRole('radio', { name: 'RN (sees suggestions only)' }).check()
  await panel.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(panel.getByText('Recheck HbA1c and review in 12 weeks.')).toBeVisible()
  await expect(panel.getByRole('button', { name: /Review follow-up/ })).toHaveCount(0)
})

test('MOCKED: keyboard only, Enter asks and focus moves to the answer; nothing in the chart says so', async ({ page }) => {
  await page.goto(PREVIEW)
  const box = page.getByRole('textbox', { name: 'Ask the assistant' })
  await box.focus()
  await box.fill('Has this patient had surgery?')
  await box.press('Enter')
  await expect(page.getByText('Not in the chart.')).toBeVisible()
  await expect(page.locator(':focus')).toContainText('Not in the chart.')
  await expect(page.getByRole('log', { name: 'Conversation' })).toContainText('Not in the chart.')
})

for (const [state, text] of [
  ['403 Restricted chart', 'Restricted chart. Open it through break-glass on the record to ask about it.'],
  ['409 switch off', 'The practice has turned off “Order suggestions”, so this question can’t be answered.'],
  ['429', 'Too many questions just now. Wait a minute, then try again.'],
  ['Timeout', 'The answer is taking too long. Try again in a moment.'],
] as const) {
  test(`MOCKED: ${state} is said on the question`, async ({ page }) => {
    await page.goto(PREVIEW)
    await page.getByRole('radio', { name: state }).check()
    await page.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
    await expect(page.getByRole('alert')).toHaveText(text)
  })
}

test('MOCKED: a role whose AI is switched off loses the AI part; loading says so', async ({ page }) => {
  await page.goto(PREVIEW)
  await page.getByRole('radio', { name: 'Loading' }).check()
  await page.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(page.getByText('Looking in the chart…')).toBeVisible()
  await page.getByRole('radio', { name: '403 role switched off' }).check()
  await page.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(page.getByText('The assistant isn’t turned on for your role.', { exact: false })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Ask the assistant' })).toHaveCount(0)
})

test('MOCKED: dashboard mode draws a table, a prioritized list and patient cards that open the chart', async ({ page }) => {
  await page.goto(PREVIEW)
  await page.getByRole('radio', { name: 'Dashboard mode (no chart open)' }).check()
  const panel = page.getByRole('region', { name: 'Assistant' })
  await panel.getByRole('button', { name: 'What’s pending for me?' }).click()
  await expect(panel.getByText(/You have 6 visits today/)).toBeVisible()
  await expect(panel.getByRole('columnheader', { name: 'Status' })).toBeVisible()
  await expect(panel.getByText('High priority')).toHaveCount(2)
  await expect(panel.getByText('Not included: messages.')).toBeVisible()
  await panel.getByRole('button', { name: 'Open Avery Sample’s chart' }).click()
  await expect(page).toHaveURL(/\/patient\/00000000-0000-4000-8000-0000000d0a02$/)
})

test('MOCKED: dashboard mode says "Not in the chart" and each refusal, as patient mode does', async ({ page }) => {
  await page.goto(PREVIEW)
  await page.getByRole('radio', { name: 'Dashboard mode (no chart open)' }).check()
  await page.getByRole('textbox', { name: 'Ask the assistant' }).fill('Anything about the weather?')
  await page.getByRole('textbox', { name: 'Ask the assistant' }).press('Enter')
  await expect(page.getByText('Not in the chart.')).toBeVisible()
  await page.getByRole('radio', { name: '403 Restricted chart' }).check()
  await page.getByRole('button', { name: 'Summarize my day' }).click()
  await expect(page.getByRole('alert')).toHaveText('Restricted chart. Open it through break-glass on the record to ask about it.')
})

test('MOCKED: with the dictation flag on, the question box has the mic, and leaving the box stops it', async ({ page }) => {
  await page.addInitScript(() => {
    class StandIn {
      lang = 'en-US'; continuous = true; interimResults = true; maxAlternatives = 1
      onresult: ((e: unknown) => void) | null = null; onerror: ((e: unknown) => void) | null = null; onend: (() => void) | null = null
      start() {}
      stop() { setTimeout(() => this.onend?.(), 10) }
      abort() {}
    }
    const g = globalThis as unknown as { navigator: { mediaDevices: { getUserMedia: () => Promise<unknown> } }; AudioContext: new () => { createMediaStreamDestination: () => { stream: unknown } } }
    Object.assign(globalThis, { SpeechRecognition: StandIn, webkitSpeechRecognition: StandIn })
    g.navigator.mediaDevices.getUserMedia = async () => new g.AudioContext().createMediaStreamDestination().stream
  })
  await page.goto(PREVIEW)
  const panel = page.getByRole('region', { name: 'Assistant' })
  await panel.getByRole('button', { name: 'Dictate into ask the assistant' }).click()
  await expect(panel.getByRole('button', { name: 'Stop dictating into ask the assistant' })).toBeVisible()
  await page.getByRole('radio', { name: 'Loading' }).focus()
  await expect(panel.getByRole('button', { name: 'Dictate into ask the assistant' })).toBeVisible()
})

test('MOCKED: a suggested test becomes a draft for MD on a visit; RN gets no button', async ({ page }) => {
  await page.goto(PREVIEW)
  const panel = page.getByRole('region', { name: 'Assistant' })
  await panel.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  const create = panel.getByRole('button', { name: 'Create draft order' })
  expect((await create.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
  await create.click()
  await expect(page.getByText('Draft created (preview only).', { exact: false })).toBeVisible()
  await page.getByRole('radio', { name: 'RN (sees suggestions only)' }).check()
  await panel.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(panel.getByText('Urine albumin-creatinine ratio: none in the last 12 months.')).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Create draft order' })).toHaveCount(0)
})
