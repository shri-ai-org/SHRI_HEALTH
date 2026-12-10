/**
 * DEVELOPMENT ONLY: a preview of the Clinical Copilot's patient mode (D127, D128) with synthetic
 * answers, for reviewing the screen while the Copilot backend (#497) isn't on main. Routed only
 * when the dev server runs with VITE_COPILOT_PREVIEW=on (ShriApp); a production build drops it. The
 * conversation is the bubble's own (RealAssistantBody); only its data layer is replaced here, and
 * the strip switches what that layer answers. Synthetic data only: no patient, no API call.
 */

import { useState, type ContextType } from 'react'

import type { AssistantAnswer, ChartAnswer } from '../../../../src/api/generated/model'
import type { AssistantOutcome, CopilotOutcome, Suggestion } from '../../../shri-health/copilot'
import { DraftOrderContext } from '../assistant/CopilotAnswer'
import { RealAssistantBody } from '../assistant/RealAssistant'

type State = 'answers' | 'loading' | 'switched-off' | 'restricted' | 'feature-disabled' | 'rate-limited' | 'timeout'
const STATES: [State, string][] = [
  ['answers', 'Answers'],
  ['loading', 'Loading'],
  ['switched-off', '403 role switched off'],
  ['restricted', '403 Restricted chart'],
  ['feature-disabled', '409 switch off'],
  ['rate-limited', '429'],
  ['timeout', 'Timeout'],
]

const PATIENT = '00000000-0000-4000-8000-00000000c0b1'
const VISIT = '00000000-0000-4000-8000-00000000c0b2'
const SUGGESTIONS: Suggestion[] = [
  { question: 'How is the HbA1c trending?', intent: 'lab-trend' },
  { question: 'What follow-up should be planned?', intent: 'follow-up-plan' },
  { question: 'Has this patient had surgery?', intent: 'free-text' },
]
/** Stable, so the conversation reads the starters once. */
const suggestPreview = async () => SUGGESTIONS
const src = (label: string) => ({ resourceType: 'Observation', resourceId: crypto.randomUUID(), label })
const HBA1C = [
  ['2023-11-14', '6.8'], ['2024-03-12', '7.2'], ['2024-07-16', '7.5'], ['2024-11-19', '7.9'],
  ['2025-03-18', '7.6'], ['2025-07-15', '7.4'], ['2026-01-13', '7.2'], ['2026-09-15', '7.1'],
]

function answer(intent: string): ChartAnswer {
  const base = {
    id: crypto.randomUUID(),
    patientId: PATIENT,
    encounterId: VISIT,
    pageType: 'consultation',
    aiGenerated: true,
    generatedBy: { modelName: 'Preview (synthetic)', pipelineVersion: 'preview' },
    createdAt: new Date().toISOString(),
    insufficientEvidence: false,
  }
  if (intent === 'free-text') return { ...base, question: 'Has this patient had surgery?', statements: [], insufficientEvidence: true } as unknown as ChartAnswer
  return {
    ...base,
    question: intent === 'lab-trend' ? 'How is the HbA1c trending?' : 'What follow-up should be planned?',
    intent,
    statements: [
      { sequence: 1, text: 'HbA1c rose from 6.8% (Nov 2023) to 7.9% (Nov 2024), then fell to 7.1% by Sep 2026 on treatment.', sources: [src('HbA1c, Nov 14, 2023'), src('HbA1c, Sep 15, 2026')] },
      { sequence: 2, text: 'The last result is above the 7.0% goal recorded in the plan.', sources: [src('Visit note, Sep 15, 2026')] },
    ],
    labTrend: {
      labCode: '4548-4',
      display: 'Hemoglobin A1c',
      points: HBA1C.map(([d, v]) => ({ observationId: crypto.randomUUID(), effectiveAt: `${d}T16:00:00Z`, value: v, unit: '%', interpretation: 'H', referenceRange: '4.0-5.6', reportId: crypto.randomUUID() })),
    },
    suggestedActions: [
      { sequence: 1, kind: 'follow-up', text: 'Recheck HbA1c and review in 12 weeks.', canCreateDraft: true, followUpWeeks: 12, sources: [src('HbA1c, Sep 15, 2026')] },
      { sequence: 2, kind: 'order', text: 'Urine albumin-creatinine ratio: none in the last 12 months.', canCreateDraft: true, orderableTestId: crypto.randomUUID(), sources: [src('Care gap: kidney screening')] },
      { sequence: 3, kind: 'referral', text: 'Diabetic eye exam: none on record in the last year.', canCreateDraft: true, referralSpecialty: '207W00000X', sources: [src('Care gap: eye exam')] },
    ],
  } as unknown as ChartAnswer
}

/** Dashboard mode's synthetic answer: cited text, today's table, a prioritized list and patient cards (#508). */
type History = 'matches' | 'unmapped' | 'none' | 'nothing' | 'failed'
const HISTORY: [History, string][] = [
  ['matches', 'Matches'],
  ['unmapped', 'With terms it can’t search'],
  ['none', 'No matches'],
  ['nothing', 'Nothing searchable'],
  ['failed', 'Search failed'],
]

/** A history search answered in the bubble (D125, D128): the criteria, any terms it can't search, and the patients. */
function historyAnswer(kind: History): AssistantAnswer {
  const pt = (n: number) => `00000000-0000-4000-8000-0000000d0b0${n}`
  const filter = {
    conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus', includeDescendants: true }],
    labs: [{ code: '4548-4', display: 'Hemoglobin A1c', comparator: 'gt' as const, value: '9', unit: '%', from: '2025-01-01', to: '2025-12-31' }],
  }
  return {
    ...dashboardAnswer('history-search'),
    intent: 'history-search',
    blocks: [
      { type: 'criteria', filter: kind === 'nothing' ? { ageFrom: 65 } : filter, ...(kind === 'nothing' ? { unmapped: [{ term: 'women (sex)', kind: 'sex' }] } : {}), ...(kind === 'unmapped' ? { unmapped: [{ term: 'over 65 (age)', kind: 'age' }, { term: 'not on insulin (not on)', kind: 'negation' }] } : {}) },
      ...(kind === 'none' || kind === 'nothing' || kind === 'failed'
        ? []
        : [{ type: 'patients', title: 'Patients', patients: [
            { patientId: pt(1), displayName: 'Jordan Example', mrn: 'SYN-000201', detail: 'Hemoglobin A1c 9.6% on Oct 2, 2025' },
            { patientId: pt(2), displayName: 'Riley Testpatient', mrn: 'SYN-000202', detail: 'Hemoglobin A1c 10.1% on Jul 14, 2025' },
          ] }]),
    ],
    unavailable: kind === 'failed' ? ['history search (these criteria could not be searched)'] : [],
  } as AssistantAnswer
}

function dashboardAnswer(intent: string): AssistantAnswer {
  const enc = (n: number) => ({ resourceType: 'Encounter', resourceId: `00000000-0000-4000-8000-0000000d0e0${n}`, label: 'Visit' })
  const pt = (n: number) => `00000000-0000-4000-8000-0000000d0a0${n}`
  return {
    id: crypto.randomUUID(),
    mode: 'dashboard',
    intent,
    question: 'q',
    unavailable: ['messages'],
    insufficientEvidence: false,
    aiGenerated: true,
    generatedBy: { modelName: 'Preview (synthetic)', pipelineVersion: 'preview' },
    createdAt: new Date().toISOString(),
    blocks: [
      { type: 'text', text: 'You have 6 visits today; 2 patients are waiting and 3 items need your signature.', sources: [enc(1), enc(2)] },
      {
        type: 'table',
        title: 'Today’s visits',
        columns: ['Time', 'Patient', 'Visit', 'Status'],
        rows: [
          { cells: ['9:00 AM', 'Rowan Testpatient', 'Follow-up', 'Finished'], link: { resourceType: 'Patient', resourceId: pt(1) } },
          { cells: ['9:40 AM', 'Avery Sample', 'Diabetes check', 'Waiting'], link: { resourceType: 'Patient', resourceId: pt(2) } },
          { cells: ['10:20 AM', 'Jordan Example', 'New patient', 'Booked'], link: { resourceType: 'Patient', resourceId: pt(3) } },
        ],
      },
      {
        type: 'list',
        title: 'Pending for you',
        items: [
          { text: 'Sign the note for Rowan Testpatient’s 9:00 AM visit', priority: 'high', link: enc(1) },
          { text: 'Acknowledge a high potassium result', priority: 'high', link: { resourceType: 'Patient', resourceId: pt(2) } },
          { text: 'Review 2 refill requests', priority: 'normal' },
          { text: 'Read the lab’s updated reference ranges', priority: 'low' },
        ],
      },
      {
        type: 'patients',
        title: 'Waiting now',
        patients: [
          { patientId: pt(2), displayName: 'Avery Sample', mrn: 'SYN-000102', detail: 'Diabetes check at 9:40 AM, waiting since 9:31 AM' },
          { patientId: pt(3), displayName: 'Jordan Example', mrn: 'SYN-000103', detail: 'New patient at 10:20 AM, checked in early' },
        ],
      },
    ],
  } as unknown as AssistantAnswer
}

/** One option pill: the same height and padding everywhere; the chosen one filled. */
const PILL =
  'inline-flex min-h-[44px] cursor-pointer items-center gap-[8px] rounded-full border border-sh-line bg-sh-card px-[16px] text-[13px] text-sh-text-2 transition-colors hover:bg-sh-hover has-checked:border-sh-primary has-checked:bg-sh-primary has-checked:text-sh-on-primary has-checked:hover:bg-sh-primary has-focus-visible:ring-2 has-focus-visible:ring-sh-accent'

export default function CopilotPreview() {
  const [state, setState] = useState<State>('answers')
  const [prescriber, setPrescriber] = useState(true)
  const [dashboard, setDashboard] = useState(false)
  const [history, setHistory] = useState<History>('matches')
  // "Create draft order" here never calls the API: a stand-in draft, then a line instead of the Orders page.
  const [drafted, setDrafted] = useState(false)
  const previewDraft: ContextType<typeof DraftOrderContext> = {
    draft: async () => {
      await new Promise((r) => setTimeout(r, 400))
      return { kind: 'done', order: { id: crypto.randomUUID(), display: 'Urine albumin-creatinine ratio', category: 'laboratory', priority: 'routine', status: 'draft', tracking: 'draft' } }
    },
    opened: () => setDrafted(true),
  }
  // Each change of state, role or mode starts a fresh conversation.
  const key = `${state}-${prescriber}-${dashboard}-${history}`

  const askDashboard = (q: { question: string; intent?: string }): Promise<AssistantOutcome> => {
    if (state === 'loading') return new Promise(() => undefined)
    // A question about patients' history (type one in the box) gets the chosen history answer.
    if (state === 'answers' && /history|diabet|a1c|patients (with|on)/i.test(`${q.intent ?? ''} ${q.question}`)) return Promise.resolve({ kind: 'ok', answer: historyAnswer(history) })
    if (state === 'answers') return Promise.resolve(/pending|summar|day|consult/i.test(`${q.intent ?? ''} ${q.question}`)
      ? { kind: 'ok', answer: dashboardAnswer(q.intent ?? 'free-text') }
      : { kind: 'ok', answer: { ...dashboardAnswer('free-text'), blocks: [], unavailable: [] } })
    if (state === 'feature-disabled') return Promise.resolve({ kind: 'feature-disabled', feature: 'chart-summary' })
    return Promise.resolve({ kind: state } as AssistantOutcome)
  }

  const ask = (q: { question: string; intent?: string }): Promise<CopilotOutcome> => {
    if (state === 'loading') return new Promise(() => undefined)
    // A typed question about HbA1c or follow-up gets the full answer; anything else is not in the chart.
    const intent = q.intent && q.intent !== 'free-text' ? q.intent : /hba1c|a1c|trend|follow/i.test(q.question) ? 'lab-trend' : 'free-text'
    if (state === 'answers') return Promise.resolve({ kind: 'ok', answer: answer(intent) })
    if (state === 'feature-disabled') return Promise.resolve({ kind: 'feature-disabled', feature: 'order-suggestion' })
    return Promise.resolve({ kind: state } as CopilotOutcome)
  }

  // The three option groups, drawn alike: a small label and a wrapping set of same-size pills.
  const SECTIONS: { legend: string; name: string; options: { label: string; checked: boolean; choose: () => void }[] }[] = [
    { legend: 'What the preview answers', name: 'copilot-state', options: STATES.map(([s, label]) => ({ label, checked: state === s, choose: () => setState(s) })) },
    {
      legend: 'Where the bubble is',
      name: 'copilot-mode',
      options: ([false, true] as const).map((d) => ({ label: d ? 'Dashboard mode (no chart open)' : 'Patient mode (a visit open)', checked: dashboard === d, choose: () => setDashboard(d) })),
    },
    {
      legend: 'History question (dashboard mode)',
      name: 'copilot-history',
      options: HISTORY.map(([h, label]) => ({ label, checked: history === h, choose: () => setHistory(h) })),
    },
    {
      legend: 'Signed in as',
      name: 'copilot-role',
      options: ([true, false] as const).map((md) => ({ label: md ? 'MD (may confirm drafts)' : 'RN (sees suggestions only)', checked: prescriber === md, choose: () => setPrescriber(md) })),
    },
  ]

  return (
    <div className="min-h-dvh bg-sh-canvas px-[16px] py-[24px] text-sh-text lg:h-dvh lg:overflow-hidden">
      {/* One centered column: a slim banner and the title, then the controls panel and the bubble side by side at
          desktop (same top, same height) and stacked on a phone. The bubble never grows past the window. */}
      <div className="mx-auto flex w-full max-w-[1000px] flex-col gap-[16px] lg:h-full lg:w-fit">
        <header className="flex flex-col gap-[8px]">
          <p className="w-fit rounded-full bg-sh-inner px-[12px] py-[4px] text-[12px] text-sh-text-3">Development preview · synthetic data · not the real API</p>
          <h1 className="text-[22px]/[1.2] font-semibold">Clinical Copilot</h1>
        </header>
        <div className="grid gap-[32px] lg:min-h-0 lg:max-h-[720px] lg:flex-1 lg:grid-cols-[480px_380px]">
          <section aria-label="Preview controls" className="flex min-w-0 flex-col rounded-sh-card border border-sh-line bg-sh-card p-[24px] lg:overflow-y-auto">
            <div className="flex flex-col divide-y divide-sh-line">
              {SECTIONS.map(({ legend, name, options }) => (
                <fieldset key={name} className="py-[16px] first:pt-0">
                  <legend className="float-left mb-[12px] w-full text-[12px] font-semibold uppercase tracking-[0.06em] text-sh-text-3">{legend}</legend>
                  <div className="clear-left flex flex-wrap gap-[8px]">
                    {options.map((o) => (
                      <label key={o.label} className={PILL}>
                        <input type="radio" name={name} checked={o.checked} onChange={o.choose} className="size-[14px] accent-current" />
                        {o.label}
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>
            {drafted && (
              <p role="status" className="mt-[16px] text-[13px] text-sh-text">
                Draft created (preview only). In the app, the visit’s Orders page opens now, with the draft marked “Suggested by the assistant”.
              </p>
            )}
            <p className="mt-auto border-t border-sh-line pt-[16px] text-[12px] text-sh-text-3">Switch the options to see each state; nothing here calls the real API. For a history answer, choose dashboard mode and ask, for example, “diabetics with an A1c over 9”.</p>
          </section>
        <section aria-label="Assistant" className="flex h-[min(640px,calc(100dvh-40px))] w-full max-w-[380px] justify-self-center flex-col lg:h-full overflow-hidden rounded-sh-modal bg-sh-surface shadow-sh-modal">
          <DraftOrderContext.Provider value={previewDraft}>
          <RealAssistantBody
            key={key}
            ask={ask}
            askDashboard={askDashboard}
            suggest={suggestPreview}
            context={dashboard ? { pageType: 'chart' } : { patientId: PATIENT, encounterId: VISIT, pageType: 'consultation' }}
            prescriber={prescriber}
          />
          </DraftOrderContext.Provider>
        </section>
        </div>
      </div>
    </div>
  )
}
