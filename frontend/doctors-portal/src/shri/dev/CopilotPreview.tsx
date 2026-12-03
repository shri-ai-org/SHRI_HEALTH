/**
 * DEVELOPMENT ONLY: a preview of the Clinical Copilot's patient mode (D127, D128) with synthetic
 * answers, for reviewing the screen while the Copilot backend (#497) isn't on main. Routed only
 * when the dev server runs with VITE_COPILOT_PREVIEW=on (ShriApp); a production build drops it. The
 * conversation is the bubble's own (RealAssistantBody); only its data layer is replaced here, and
 * the strip switches what that layer answers. Synthetic data only: no patient, no API call.
 */

import { useState } from 'react'

import type { ChartAnswer } from '../../../../src/api/generated/model'
import type { CopilotOutcome, Suggestion } from '../../../shri-health/copilot'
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

export default function CopilotPreview() {
  const [state, setState] = useState<State>('answers')
  const [prescriber, setPrescriber] = useState(true)
  // Each change of state or role starts a fresh conversation.
  const key = `${state}-${prescriber}`

  const ask = (q: { question: string; intent?: string }): Promise<CopilotOutcome> => {
    if (state === 'loading') return new Promise(() => undefined)
    // A typed question about HbA1c or follow-up gets the full answer; anything else is not in the chart.
    const intent = q.intent && q.intent !== 'free-text' ? q.intent : /hba1c|a1c|trend|follow/i.test(q.question) ? 'lab-trend' : 'free-text'
    if (state === 'answers') return Promise.resolve({ kind: 'ok', answer: answer(intent) })
    if (state === 'feature-disabled') return Promise.resolve({ kind: 'feature-disabled', feature: 'order-suggestion' })
    return Promise.resolve({ kind: state } as CopilotOutcome)
  }

  return (
    <div className="min-h-dvh bg-sh-canvas px-[16px] py-[20px] text-sh-text">
      <div className="mx-auto flex w-full max-w-[880px] flex-col gap-[16px]">
        <header>
          <p className="text-[12px] font-semibold uppercase tracking-[0.08em] text-sh-warn-fg">Development preview · synthetic data · not the real API</p>
          <h1 className="text-[22px] font-semibold">Clinical Copilot, patient mode</h1>
        </header>
        <fieldset className="flex flex-wrap gap-[8px]">
          <legend className="mb-[6px] text-[13px] font-medium text-sh-text-2">What the preview answers</legend>
          {STATES.map(([s, label]) => (
            <label key={s} className="inline-flex min-h-[36px] cursor-pointer items-center gap-[6px] rounded-full bg-sh-inner px-[12px] text-[13px] has-checked:bg-sh-primary has-checked:text-sh-on-primary">
              <input type="radio" name="copilot-state" value={s} checked={state === s} onChange={() => setState(s)} className="size-[14px]" />
              {label}
            </label>
          ))}
        </fieldset>
        <fieldset className="flex flex-wrap gap-[8px]">
          <legend className="mb-[6px] text-[13px] font-medium text-sh-text-2">Signed in as</legend>
          {([true, false] as const).map((md) => (
            <label key={String(md)} className="inline-flex min-h-[36px] cursor-pointer items-center gap-[6px] rounded-full bg-sh-inner px-[12px] text-[13px] has-checked:bg-sh-primary has-checked:text-sh-on-primary">
              <input type="radio" name="copilot-role" checked={prescriber === md} onChange={() => setPrescriber(md)} className="size-[14px]" />
              {md ? 'MD (may confirm drafts)' : 'RN (sees suggestions only)'}
            </label>
          ))}
        </fieldset>
        {/* The bubble's panel at its own width (380px; full width on a phone). */}
        <section aria-label="Assistant" className="flex h-[640px] w-full max-w-[380px] flex-col overflow-hidden rounded-sh-modal bg-sh-surface shadow-sh-modal">
          <RealAssistantBody
            key={key}
            ask={ask}
            suggest={async () => SUGGESTIONS}
            context={{ patientId: PATIENT, encounterId: VISIT, pageType: 'consultation' }}
            prescriber={prescriber}
          />
        </section>
      </div>
    </div>
  )
}
