import { expect, test, type Page } from '@playwright/test'

import { API, as, unsafe } from './audit'

// Sena's six Clinical Copilot questions (D127) on the demo patient Robert Miller (Anand's seed),
// asked as the doctor through the API the Copilot sidebar uses (PR 491, PR 497, both on main). Each
// check still waiting is skipped with its reason; remove its `test.skip` when that lands. Every
// statement must cite a record of Robert's chart. The rules behind C3 and C4 are fixed rules in
// code (D99); the AI only explains them. Synthetic data only.

test.describe.configure({ mode: 'default' })

const WAITING = {
  note: '"Prepare today\'s note" waits for its backend (PR 583, not merged) and its screen (not built); the contract is on main (PR 519)',
}

/** Robert Miller's care gaps in Anand's seed: the rules (PR 484) that must fire for him. */
const ROBERT_GAPS = ['diabetes-eye-exam', 'diabetes-urine-acr', 'diabetes-foot-exam', 'influenza-vaccine']

type Statement = { text: string; sources: { resourceType: string; resourceId: string }[]; ruleId?: string }
type Answer = {
  statements: Statement[]
  insufficientEvidence: boolean
  intent?: string
  generatedBy?: { modelName: string }
  labTrend?: { labCode: string; points: { observationId: string; value: string }[] }
  suggestedActions?: { kind: string; canCreateDraft: boolean; followUpWeeks?: number; sources: { resourceType: string }[] }[]
}

/** The gateway's stub (no model key, as on a development preview) answers with the same canned
 *  sentence citing the chart's first line, so it never explains a rule line: rule IDs are checked
 *  only when a model answered. */
function stub(answer: Answer): boolean {
  const yes = answer.generatedBy?.modelName === 'stub'
  if (yes) test.info().annotations.push({ type: 'note', description: "the AI gateway's stub answered: rule IDs on statements not checked" })
  return yes
}

async function robertId(page: Page): Promise<string> {
  const res = await page.request.post(`${API}/patients/search`, {
    headers: await unsafe(page),
    data: { criteria: { query: 'Miller Robert' }, limit: 10 },
  })
  expect(res.status(), await res.text()).toBe(200)
  const items = ((await res.json()) as { items: { id: string }[] }).items
  expect(items.length, 'Robert Miller is in the demo seed').toBeGreaterThan(0)
  return items[0].id
}

/** Ask one Copilot question and wait for the answer (createChartQuestion, then the operation). */
async function ask(page: Page, intent: string, question: string, encounterId?: string): Promise<Answer> {
  const patientId = await robertId(page)
  const res = await page.request.post(`${API}/ai/chart-questions`, {
    headers: await unsafe(page),
    data: { question, pageType: 'chart', patientId, intent, ...(encounterId ? { encounterId } : {}) },
  })
  expect(res.status(), await res.text()).toBe(202)
  let operation = (await res.json()) as { id: string; status: string; result?: { id: string } }
  for (let i = 0; i < 60 && !['succeeded', 'failed'].includes(operation.status); i++) {
    await page.waitForTimeout(1000)
    operation = (await (await page.request.get(`${API}/operations/${operation.id}`)).json()) as typeof operation
  }
  expect(operation.status, 'the answer is ready').toBe('succeeded')
  const answer = await page.request.get(`${API}/ai/chart-answers/${operation.result!.id}`)
  expect(answer.status(), await answer.text()).toBe(200)
  return (await answer.json()) as Answer
}

function cited(answer: Answer): void {
  expect(answer.statements.length, 'the answer has statements').toBeGreaterThan(0)
  for (const s of answer.statements) expect(s.sources.length, `"${s.text}" cites a record`).toBeGreaterThan(0)
}

test('C1. Summarize Robert Miller\'s history, every statement cited', async ({ page }) => {
  await as(page, 'doctor', '/')
  const answer = await ask(page, 'history-summary', "Summarize this patient's history.")
  cited(answer)
})

test('C2. The HbA1c trend: the series from his results, and a cited narrative', async ({ page }) => {
  await as(page, 'doctor', '/')
  const answer = await ask(page, 'lab-trend', 'Show the HbA1c trend.')
  expect(answer.labTrend?.labCode).toBe('4548-4')
  expect(answer.labTrend?.points.length, 'his HbA1c results').toBeGreaterThan(3)
  cited(answer)
})

test('C3. Medication concerns come from the fixed rules, each explained with its rule', async ({ page }) => {
  await as(page, 'doctor', '/')
  // The fixed rules themselves (listMedicationAlerts, Thulasi's; `evaluated` since PR 562): run on his chart, never AI.
  const rules = await page.request.get(`${API}/patients/${await robertId(page)}/medication-alerts`)
  expect(rules.status(), await rules.text()).toBe(200)
  const list = (await rules.json()) as { partial: boolean; alerts: { ruleId: string }[]; evaluated?: { ruleId: string }[] }
  const ran = new Set((list.evaluated ?? []).map((r) => r.ruleId))
  expect.soft(list.partial, 'every medication rule could run for the doctor').toBe(false)
  expect.soft(ran.has('metformin-egfr'), 'the metformin and eGFR rule ran on his metformin').toBe(true)
  for (const a of list.alerts) expect.soft(ran.has(a.ruleId), `alert ${a.ruleId} comes from a rule that ran`).toBe(true)
  // The Copilot explains them (PR 541): every statement cited; a statement tied to a rule names one that ran.
  const answer = await ask(page, 'medication-concerns', 'Are there any medication concerns?')
  expect(answer.intent).toBe('medication-concerns')
  cited(answer)
  for (const s of answer.statements) if (s.ruleId) expect.soft(ran.has(s.ruleId), `"${s.text}" names a rule that ran`).toBe(true)
  if (!stub(answer)) for (const a of list.alerts) expect.soft(answer.statements.some((s) => s.ruleId === a.ruleId), `alert ${a.ruleId} is explained`).toBe(true)
})

test('C4. Investigations to consider: his four care gaps, cited, drafts only for the doctor', async ({ page }) => {
  await as(page, 'doctor', '/')
  // The care-gap rules (admin.care_gaps(), PR 484) have no HTTP read of their own yet (listCareGaps
  // is in the contract, not served); the Copilot reads them through its rule reader (PR 541).
  const answer = await ask(page, 'care-gaps', 'Which care is due or overdue?')
  expect(answer.intent).toBe('care-gaps')
  cited(answer)
  for (const s of answer.statements) if (s.ruleId) expect.soft(ROBERT_GAPS, `"${s.text}" names one of his gaps`).toContain(s.ruleId)
  for (const action of answer.suggestedActions ?? []) expect.soft(action.canCreateDraft, 'the doctor may confirm a draft').toBe(true)
  if (stub(answer)) return
  const rules = new Set(answer.statements.map((s) => s.ruleId).filter(Boolean))
  for (const rule of ROBERT_GAPS) expect.soft(rules.has(rule), `the ${rule} gap is explained`).toBe(true)
})

test('C5. Prepare today\'s note: drafted from today\'s dictation with his chart as context, every section cited', async ({ page }) => {
  test.skip(true, WAITING.note)
  await as(page, 'doctor', '/')
})

test('C6. The follow-up plan: a cited draft, nothing created until the doctor confirms', async ({ page }) => {
  await as(page, 'doctor', '/')
  const patientId = await robertId(page)
  const visits = await page.request.get(`${API}/patients/${patientId}/encounters?limit=1`)
  expect(visits.status(), await visits.text()).toBe(200)
  const encounterId = ((await visits.json()) as { items: { id: string }[] }).items[0].id
  const before = (await (await page.request.get(`${API}/encounters/${encounterId}`)).json()) as { followUp?: unknown }
  const answer = await ask(page, 'follow-up-plan', 'What should the follow-up plan be?', encounterId)
  cited(answer)
  const drafts = (answer.suggestedActions ?? []).filter((a) => a.kind === 'follow-up')
  expect(drafts.length, 'one follow-up draft, timed by the fixed rule').toBe(1)
  expect(drafts[0].canCreateDraft, 'the doctor may confirm it').toBe(true)
  expect(drafts[0].followUpWeeks).toBeGreaterThanOrEqual(1)
  expect(drafts[0].sources.length, 'the draft cites its records').toBeGreaterThan(0)
  const after = (await (await page.request.get(`${API}/encounters/${encounterId}`)).json()) as { followUp?: unknown }
  expect(after.followUp, 'nothing is created until the doctor confirms').toEqual(before.followUp)
})
