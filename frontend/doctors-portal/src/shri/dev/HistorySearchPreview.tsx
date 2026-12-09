/**
 * Development preview (`/dev/history-search-preview`, VITE_HISTORY_SEARCH_PREVIEW=on; a production
 * build drops it): the patient search with search by history (D125), answered by stand-ins, so
 * every state can be seen before #505 and the search route are on main. Synthetic data only.
 */
import { useState, type ContextType } from 'react'

import type { HistorySearchFilter, PatientSummary } from '../../../../src/api/generated/model'
import type { HistoryProblem, SearchOutcome, TranslateOutcome } from '../../../shri-health/historySearch'
import { HistorySearchContext } from '../overlays/HistorySearch'
import { PatientSearchPanel } from '../overlays/PatientSearch'

type Answer = 'good' | 'age-sex' | 'unmapped' | 'forbidden' | 'switched-off' | 'invalid' | 'rate-limited' | 'timeout' | 'empty' | 'many'

const ANSWERS: [Answer, string][] = [
  ['good', 'A good translation'],
  // Dev only: how the age and sex chips look once the translation sends them (#577).
  ['age-sex', 'With age and legal sex'],
  ['unmapped', 'With terms not understood'],
  ['forbidden', '403 role not allowed'],
  ['switched-off', '409 switch off'],
  ['invalid', '422 search refused'],
  ['rate-limited', '429 too many searches'],
  ['timeout', 'Timeout'],
  ['empty', 'No patients'],
  ['many', 'Many patients'],
]

const FILTER: HistorySearchFilter = {
  conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus', includeDescendants: true }],
  labs: [{ code: '4548-4', display: 'Hemoglobin A1c', comparator: 'gt', value: '9', unit: '%', from: '2025-01-01', to: '2025-12-31' }],
  medications: [{ code: '6809', display: 'metformin', activeOnly: true }],
}

// Obviously fictional names (D12, D112): Synthea-style, with the MRN prefix of the demo clinic.
const GIVEN = ['Avery', 'Jordan', 'Riley', 'Casey', 'Morgan', 'Quinn', 'Reese', 'Skyler', 'Dakota', 'Emerson']
const FAMILY = ['Sample', 'Example', 'Testpatient', 'Placeholder', 'Fictional']
const patient = (n: number): PatientSummary =>
  ({
    id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
    mrn: `SYN-${String(100000 + n)}`,
    name: { given: [GIVEN[n % GIVEN.length] as string], family: FAMILY[n % FAMILY.length] as string },
    birthDate: `${1950 + (n % 40)}-0${1 + (n % 9)}-1${n % 9}`,
    gender: n % 2 ? 'female' : 'male',
  }) as PatientSummary

const MANY = 137
const later = <T,>(value: T, ms = 600) => new Promise<T>((resolve) => setTimeout(() => resolve(value), ms))
const problem = (p: HistoryProblem) => ({ kind: 'problem' as const, problem: p })

function stand(answer: Answer): ContextType<typeof HistorySearchContext> {
  return {
    on: () => true,
    may: () => true,
    data: {
      translate: (): Promise<TranslateOutcome> => {
        if (answer === 'forbidden') return later(problem({ kind: 'forbidden' }))
        if (answer === 'switched-off') return later(problem({ kind: 'switched-off', feature: 'history-search' }))
        if (answer === 'timeout') return later(problem({ kind: 'timeout' }), 1200)
        if (answer === 'age-sex') return later({ kind: 'ok', translation: { filter: { ...FILTER, ageFrom: 50, ageTo: 70, gender: 'female' }, unmapped: [] } })
        return later({ kind: 'ok', translation: { filter: FILTER, unmapped: answer === 'unmapped' ? [{ term: 'smokers', kind: 'unknown' }] : [] } })
      },
      search: (_filter, cursor): Promise<SearchOutcome> => {
        if (answer === 'invalid') return later(problem({ kind: 'invalid' }))
        if (answer === 'rate-limited') return later(problem({ kind: 'rate-limited' }))
        if (answer === 'empty') return later({ kind: 'ok', patients: [], count: 0 })
        const count = answer === 'many' ? MANY : 3
        const from = cursor ? Number(cursor) : 0
        const items = Array.from({ length: Math.min(50, count - from) }, (_, i) => patient(from + i + 1))
        return later({ kind: 'ok', patients: items, count, ...(from + 50 < count ? { nextCursor: String(from + 50) } : {}) })
      },
    },
  }
}

const PILL =
  'inline-flex min-h-[44px] cursor-pointer items-center gap-[8px] rounded-full border border-sh-line bg-sh-card px-[16px] text-[13px] text-sh-text-2 transition-colors hover:bg-sh-hover has-checked:border-sh-primary has-checked:bg-sh-primary has-checked:text-sh-on-primary has-checked:hover:bg-sh-primary has-focus-visible:ring-2 has-focus-visible:ring-sh-accent'

export default function HistorySearchPreview() {
  const [answer, setAnswer] = useState<Answer>('good')
  return (
    <div className="min-h-dvh bg-sh-canvas px-[16px] py-[24px] text-sh-text lg:h-dvh lg:overflow-hidden">
      {/* One centered column, as the Copilot preview: the banner and title, then the controls panel and
          the search side by side at desktop (same top, same height), stacked on a phone. */}
      <div className="mx-auto flex w-full max-w-[1000px] flex-col gap-[16px] lg:h-full lg:w-fit">
        <header className="flex flex-col gap-[8px]">
          <p className="w-fit rounded-full bg-sh-inner px-[12px] py-[4px] text-[12px] text-sh-text-3">Development preview · synthetic data · not the real API</p>
          <h1 className="text-[22px]/[1.2] font-semibold">Search by history</h1>
        </header>
        <div className="grid gap-[32px] lg:min-h-0 lg:max-h-[720px] lg:flex-1 lg:grid-cols-[400px_560px] lg:grid-rows-[minmax(0,1fr)]">
          <section aria-label="Preview controls" className="flex min-w-0 flex-col rounded-sh-card border border-sh-line bg-sh-card p-[24px] lg:overflow-y-auto">
            <fieldset>
              <legend className="float-left mb-[12px] w-full text-[12px] font-semibold uppercase tracking-[0.06em] text-sh-text-3">What the search answers</legend>
              <div className="clear-left flex flex-wrap gap-[8px]">
                {ANSWERS.map(([a, label]) => (
                  <label key={a} className={PILL}>
                    <input type="radio" name="history-answer" checked={answer === a} onChange={() => setAnswer(a)} className="size-[14px] accent-current" />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <p className="mt-auto border-t border-sh-line pt-[16px] text-[12px] text-sh-text-3">
              Type a question that isn’t a name, for example “diabetics with an A1c over 9 last year”, then choose “Search by history”. Nothing here calls the real API for the history search.
            </p>
          </section>
          <section aria-label="Patient search preview" className="h-[min(640px,calc(100dvh-40px))] min-w-0 lg:h-full">
            <HistorySearchContext.Provider key={answer} value={stand(answer)}>
              <PatientSearchPanel />
            </HistorySearchContext.Provider>
          </section>
        </div>
      </div>
    </div>
  )
}
