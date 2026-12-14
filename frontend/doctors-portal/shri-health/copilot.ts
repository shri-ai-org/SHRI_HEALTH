// SHRI_HEALTH data layer for the Clinical Copilot in the assistant bubble, patient mode (D127, D128;
// #491's contract): the suggested questions with their intent (listSuggestedQuestions), one question
// (createChartQuestion, 202) and its answer (getChartAnswer), polled through the operation. Each
// refusal the screen handles is its own outcome, so the bubble can say exactly what happened: a role
// whose AI is switched off (403 permission-denied) is not a restricted chart (403
// break-glass-required). Generated client only; no sample answers.
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { createAssistantQuestion, createChartQuestion, getAssistantAnswer, getChartAnswer, listSuggestedQuestions } from '../../src/api/generated/endpoints/ai/ai'
import { getOperation } from '../../src/api/generated/endpoints/platform/platform'
import type {
  AnswerBlock,
  AnswerLink,
  AssistantAnswer,
  AssistantIntent,
  ChartAnswer,
  ChartAnswerStatement,
  ChartQuestionIntent,
  ChartQuestionPageType,
  LabTrend,
  Operation,
  SuggestedAction,
  SuggestedQuestionList,
} from '../../src/api/generated/model'
import type { LabSeries, TrendFlag } from '../src/shri/logic/labTrends'

/** A suggested question and the Copilot intent sent with it. */
export interface Suggestion {
  question: string
  intent: ChartQuestionIntent
}

/** The starters for this kind of page; without `suggestions` (an older API) each is free text. */
export async function copilotSuggestions(pageType: ChartQuestionPageType): Promise<Suggestion[]> {
  const list = (await listSuggestedQuestions({ pageType })).data as SuggestedQuestionList
  if (list.suggestions?.length) return list.suggestions.map((s) => ({ question: s.question, intent: s.intent }))
  return list.questions.map((question) => ({ question, intent: 'free-text' }))
}

/** What asking came to, one per answer the bubble handles. */
export type CopilotOutcome =
  | { kind: 'ok'; answer: ChartAnswer }
  | { kind: 'switched-off' } // 403 permission-denied: the role's AI is off
  | { kind: 'restricted' } // 403 break-glass-required
  | { kind: 'not-found' } // 404: the patient or visit isn't there
  | { kind: 'feature-disabled'; feature?: string } // 409: names the switch that is off
  | { kind: 'invalid' } // 400 or 422
  | { kind: 'rate-limited' } // 429
  | { kind: 'timeout' } // the answer didn't come in time
  | { kind: 'unavailable' } // the model is down, declined, over budget or its output was rejected
  | { kind: 'error' } // anything else, a dropped connection included

export function copilotOutcome(err: unknown): Exclude<CopilotOutcome, { kind: 'ok' }> {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  switch (err.status) {
    case 403:
      return err.problem.code === 'break-glass-required' ? { kind: 'restricted' } : { kind: 'switched-off' }
    case 404:
      return { kind: 'not-found' }
    case 409: {
      if (err.problem.code !== 'feature-disabled') return { kind: 'error' }
      const feature = (err.problem as { feature?: unknown }).feature
      return { kind: 'feature-disabled', ...(typeof feature === 'string' ? { feature } : {}) }
    }
    case 400:
    case 422:
      return { kind: 'invalid' }
    case 429:
      return { kind: 'rate-limited' }
    case 503:
      return { kind: 'unavailable' }
    default:
      return { kind: 'error' }
  }
}

/** How often, and for how long, the answer is waited for. */
export const POLL_MS = 1000
export const POLL_LIMIT = 30

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export interface CopilotQuestion {
  question: string
  intent?: ChartQuestionIntent
  pageType: ChartQuestionPageType
  patientId: string
  encounterId?: string
}

/** One question; the question text goes only in the request body (D13). */
export async function askCopilot(q: CopilotQuestion, wait: (ms: number) => Promise<unknown> = pause): Promise<CopilotOutcome> {
  try {
    const res = await createChartQuestion(
      {
        question: q.question,
        pageType: q.pageType,
        patientId: q.patientId,
        ...(q.encounterId ? { encounterId: q.encounterId } : {}),
        ...(q.intent && q.intent !== 'free-text' ? { intent: q.intent } : {}),
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    let op = res.data as Operation
    for (let i = 0; i < POLL_LIMIT && (op.status === 'queued' || op.status === 'running'); i++) {
      await wait(POLL_MS)
      op = (await getOperation(op.id)).data as Operation
    }
    if (op.status === 'queued' || op.status === 'running') return { kind: 'timeout' }
    if (op.status !== 'succeeded' || !op.result) return { kind: 'unavailable' }
    return { kind: 'ok', answer: (await getChartAnswer(op.result.id)).data as ChartAnswer }
  } catch (err) {
    return copilotOutcome(err)
  }
}

/** Only cited statements are shown as facts (D127); the contract requires a source, and this holds if one slips through. */
export const citedStatements = (answer: ChartAnswer): ChartAnswerStatement[] => answer.statements.filter((s) => s.sources.length > 0)

/** The laboratory's flags as the trend chart names them. */
const FLAG: Record<string, TrendFlag> = { H: 'high', L: 'low', HH: 'critical-high', LL: 'critical-low', A: 'abnormal' }

/** The contract's lab trend as the chart's series: values as stored, never from the model; "4.0-5.6" as the band. */
export function seriesFromLabTrend(t: LabTrend): LabSeries {
  const unit = t.points.find((p) => p.unit)?.unit
  const range = /^\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*$/.exec(t.points[t.points.length - 1]?.referenceRange ?? '')
  return {
    key: t.labCode,
    name: t.display,
    ...(unit ? { unit } : {}),
    ...(range ? { low: Number(range[1]), high: Number(range[2]) } : {}),
    readings: t.points
      .filter((p) => Number.isFinite(Number(p.value)))
      .map((p) => ({ at: p.effectiveAt, value: Number(p.value), ...(p.interpretation && FLAG[p.interpretation] ? { flag: FLAG[p.interpretation] } : {}) })),
  }
}

/** How a suggested draft is shown: with Confirm, as text only, or not at all. */
export type ActionView = 'confirm' | 'read-only' | 'needs-visit' | 'hidden'

/**
 * Confirm only for MD and APP and only when the server says `canCreateDraft`, and only where the
 * draft's own screen exists: a follow-up opens the visit's follow-up page pre-filled (it needs the
 * visit, D98; without one it isn't shown). With VITE_FEATURE_LAB_ORDERS an order becomes a draft on
 * the open visit; with no visit open it says so. Referrals have no screen yet, so they are text.
 */
export function actionView(a: SuggestedAction, opts: { prescriber: boolean; encounterId?: string; labOrders?: boolean }): ActionView {
  if (a.kind === 'follow-up') {
    if (!opts.encounterId) return 'hidden'
    return a.canCreateDraft && opts.prescriber && a.followUpWeeks !== undefined ? 'confirm' : 'read-only'
  }
  if (a.kind === 'order' && opts.labOrders && a.canCreateDraft && opts.prescriber && a.orderableTestId) {
    return opts.encounterId ? 'confirm' : 'needs-visit'
  }
  return 'read-only'
}

/* ------------------------------------------------ dashboard mode (D128; #508) */

/** What asking in dashboard mode came to: an answer of typed blocks, or the same refusals as patient mode. */
export type AssistantOutcome = { kind: 'ok'; answer: AssistantAnswer } | Exclude<CopilotOutcome, { kind: 'ok' }>

/** The dashboard's starters (no chart open), one per dashboard intent. */
export const DASHBOARD_STARTERS: { question: string; intent: AssistantIntent }[] = [
  { question: 'Summarize my day', intent: 'summarize-my-day' },
  { question: 'What’s pending for me?', intent: 'pending-for-me' },
  { question: 'My consultations this month', intent: 'consultations' },
]

/** One dashboard question (no patient); the question goes only in the request body (D13). */
export async function askAssistant(q: { question: string; intent?: AssistantIntent }, wait: (ms: number) => Promise<unknown> = pause): Promise<AssistantOutcome> {
  try {
    const res = await createAssistantQuestion({ question: q.question, ...(q.intent ? { intent: q.intent } : {}) }, { 'Idempotency-Key': newIdempotencyKey() })
    let op = res.data as Operation
    for (let i = 0; i < POLL_LIMIT && (op.status === 'queued' || op.status === 'running'); i++) {
      await wait(POLL_MS)
      op = (await getOperation(op.id)).data as Operation
    }
    if (op.status === 'queued' || op.status === 'running') return { kind: 'timeout' }
    if (op.status !== 'succeeded' || !op.result) return { kind: 'unavailable' }
    return { kind: 'ok', answer: (await getAssistantAnswer(op.result.id)).data as AssistantAnswer }
  } catch (err) {
    return copilotOutcome(err)
  }
}

/** Where a block's link opens, by its record type; only opaque IDs go in the address (D13). Others have no screen here. */
export function routeForAnswerLink(link: AnswerLink): string | null {
  const id = encodeURIComponent(link.resourceId)
  if (link.resourceType === 'Patient') return `/patient/${id}`
  if (link.resourceType === 'Encounter') return `/encounter/${id}`
  return null
}

/** The blocks shown as they are: text only when cited (D127), kinds this screen draws, and none that is empty. */
export function shownBlocks(answer: AssistantAnswer): AnswerBlock[] {
  return answer.blocks.filter((b) => {
    switch (b.type) {
      case 'text':
        return Boolean(b.text?.trim()) && (b.sources?.length ?? 0) > 0
      case 'table':
        return (b.columns?.length ?? 0) > 0 && (b.rows?.length ?? 0) > 0
      case 'list':
        return (b.items?.length ?? 0) > 0
      case 'patients':
        return (b.patients?.length ?? 0) > 0
      case 'trend':
        return Boolean(b.labTrend)
      case 'actions':
        return (b.actions?.length ?? 0) > 0
      case 'criteria':
        // A history search: what was understood, and what couldn't be searched (Vimal on #85, 8 Dec).
        return Boolean(b.filter) || (b.unmapped?.length ?? 0) > 0
      default:
        // A kind this screen doesn't know is skipped (the contract says so).
        return false
    }
  })
}
