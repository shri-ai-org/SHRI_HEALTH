import { randomInt, randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type Page, type Route } from '@playwright/test'

import { nextSlotToday } from './nextSlot'

// MOCKED AI: the Clinical Copilot in the assistant bubble, patient mode (D127, D128; #491). The
// local API is built from main and the Copilot backend (#497) isn't merged, so the AI endpoints
// (suggested questions, chart questions, chart answers) are stubbed at the browser exactly as #491's
// contract answers. Everything else is the real API: the front desk registers, books and checks in
// a synthetic patient, and the follow-up page reads and saves the real visit. Synthetic data only.

const DOCTORS_URL = 'http://localhost:5191'
const NOW = new Date().toISOString()
const surname = () => `Testcopilot${Array.from({ length: 6 }, () => String.fromCharCode(97 + randomInt(26))).join('')}`

async function ok<T>(res: Awaited<ReturnType<APIRequestContext['get']>>, status = 200): Promise<T> {
  expect(res.status(), await res.text()).toBe(status)
  return (await res.json()) as T
}

/** Register, book the next free slot today and check in, as the front desk: the visit and its patient. */
async function checkedInVisit(desk: APIRequestContext): Promise<{ encounterId: string; patientId: string }> {
  const patient = await ok<{ id: string }>(await desk.post('/api/v1/patients', {
    headers: { 'Idempotency-Key': randomUUID() },
    data: { name: { family: surname(), given: ['Rowan'] }, birthDate: `19${randomInt(50, 99)}-0${randomInt(1, 9)}-1${randomInt(0, 9)}` },
  }), 201)
  const facilities = await ok<{ items: { id: string; timeZone: string }[] }>(await desk.get('/api/v1/booking/facilities'))
  const facility = facilities.items[0]
  const types = await ok<{ items: { id: string }[] }>(await desk.get('/api/v1/booking/appointment-types'))
  const appointmentTypeId = types.items[0].id
  const slot = await nextSlotToday(desk, facility, appointmentTypeId)
  const appointment = await ok<{ id: string }>(await desk.post('/api/v1/appointments', {
    headers: { 'Idempotency-Key': randomUUID() },
    data: { patientId: patient.id, providerId: slot.providerId, facilityId: facility.id, appointmentTypeId, startAt: slot.startAt, ...(slot.overbook ? { overbook: true } : {}) },
  }), 201)
  const checkIn = await ok<{ encounterId: string }>(await desk.post(`/api/v1/appointments/${appointment.id}/check-in`,
    { headers: { 'Idempotency-Key': randomUUID() }, data: { selfPay: true } }))
  return { encounterId: checkIn.encounterId, patientId: patient.id }
}

const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })
const SRC = { resourceType: 'Observation', resourceId: randomUUID(), label: 'Hemoglobin A1c' }
const TREND = {
  labCode: '4548-4', display: 'Hemoglobin A1c',
  points: [['2025-01-10', '6.8'], ['2025-07-10', '7.9'], ['2026-01-10', '7.1']].map(([d, v]) => (
    { observationId: randomUUID(), effectiveAt: `${d}T16:00:00Z`, value: v, unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: randomUUID() })),
}

/** The stubbed Copilot: one starter with its intent, and the answer the test gives; records each question's body and URL. */
async function copilot(page: Page, answer: (q: { patientId: string; encounterId?: string }) => { status: number; body: unknown }) {
  const asked: { url: string; body: Record<string, unknown> }[] = []
  await page.route('**/api/v1/ai/suggested-questions*', (route) => json(route, 200, {
    pageType: 'consultation', questions: ['How is the HbA1c trending?'], suggestions: [{ question: 'How is the HbA1c trending?', intent: 'lab-trend' }] }))
  await page.route('**/api/v1/ai/chart-questions', (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>
    asked.push({ url: route.request().url(), body })
    const a = answer(body as { patientId: string; encounterId?: string })
    if (a.status >= 400) return json(route, a.status, a.body)
    return json(route, 202, { id: randomUUID(), kind: 'ai.chart-question', status: 'succeeded', createdAt: NOW, updatedAt: NOW, completedAt: NOW, result: { type: 'chart-answer', id: 'answer-1' } })
  })
  await page.route('**/api/v1/ai/chart-answers/*', (route) => json(route, 200, answer(asked[asked.length - 1].body as { patientId: string }).body))
  return asked
}

const chartAnswer = (patientId: string, encounterId: string, extra: object) => ({
  id: randomUUID(), patientId, encounterId, pageType: 'consultation', question: 'How is the HbA1c trending?', intent: 'lab-trend',
  aiGenerated: true, createdAt: NOW, generatedBy: { modelName: 'Claude (stub)', pipelineVersion: 'test' }, insufficientEvidence: false,
  statements: [{ sequence: 1, text: 'HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.', sources: [SRC] }], ...extra,
})

test('MOCKED AI: a starter sends its intent, the answer cites its records and draws the trend; a follow-up opens pre-filled', async ({ page, request }) => {
  const { encounterId, patientId } = await checkedInVisit(request)
  const asked = await copilot(page, () => ({ status: 200, body: chartAnswer(patientId, encounterId, {
    labTrend: TREND,
    suggestedActions: [
      { sequence: 1, kind: 'follow-up', text: 'Recheck HbA1c in 12 weeks.', canCreateDraft: true, followUpWeeks: 12, sources: [SRC] },
      { sequence: 2, kind: 'order', text: 'Urine albumin-creatinine ratio.', canCreateDraft: true, orderableTestId: randomUUID(), sources: [SRC] },
    ] }) }))

  await page.goto(`${DOCTORS_URL}/encounter/${encounterId}`)
  await page.getByRole('button', { name: 'Assistant' }).click()
  await page.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(page.getByText('HbA1c rose from 6.8% to 7.9%, then fell to 7.1%.')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Hemoglobin A1c' })).toBeVisible()
  // VITE_FEATURE_LAB_ORDERS is on for this server: MD on a visit can turn the suggested test into a draft.
  await expect(page.getByRole('button', { name: 'Create draft order' })).toBeVisible()
  // The intent goes with the question, in the body only (D13).
  expect(asked[0].body).toMatchObject({ question: 'How is the HbA1c trending?', intent: 'lab-trend', patientId, encounterId })
  expect(asked[0].url).not.toContain('HbA1c')

  // Confirm opens the visit's follow-up page pre-filled; nothing is asked for until the doctor sends it.
  await page.getByRole('button', { name: 'Review follow-up in 12 weeks' }).click()
  await expect(page).toHaveURL(new RegExp(`/encounter/${encounterId}/follow-up$`))
  await expect(page.getByTestId('fu-notice')).toContainText('Filled in from the assistant’s suggestion: 12 weeks')
  await expect(page.getByTestId('fu-status')).toHaveText('No revisit asked for yet.')
  const form = page.getByRole('form', { name: 'Follow-up' })
  await expect(form.getByRole('spinbutton')).toHaveValue('12')
})

test('MOCKED AI: a restricted chart says "Restricted chart"; a clinic switch that is off is named', async ({ page, request }) => {
  const { encounterId } = await checkedInVisit(request)
  let refusal: { status: number; body: Record<string, unknown> } = { status: 403, body: { type: 'about:blank', title: 'Forbidden', status: 403, code: 'break-glass-required' } }
  await copilot(page, () => refusal)
  await page.goto(`${DOCTORS_URL}/encounter/${encounterId}`)
  await page.getByRole('button', { name: 'Assistant' }).click()
  await page.getByRole('button', { name: 'How is the HbA1c trending?' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Restricted chart.' })).toBeVisible()
  refusal = { status: 409, body: { type: 'about:blank', title: 'Conflict', status: 409, code: 'feature-disabled', feature: 'order-suggestion' } }
  await page.getByRole('textbox', { name: 'Ask the assistant' }).fill('What follow-up is due?')
  await page.getByRole('button', { name: 'Ask' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'The practice has turned off “Order suggestions”' })).toBeVisible()
})
