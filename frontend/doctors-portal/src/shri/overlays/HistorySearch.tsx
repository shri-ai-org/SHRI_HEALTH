/**
 * Search by history inside the patient search (D125; shri-health/historySearch.ts): the typed text
 * becomes a structured filter shown as editable chips, the doctor runs it, and the matches come
 * back 50 a page with the count. Nothing is searched until "Search" is clicked; the text and the
 * filter stay in memory only (D13). Behind VITE_FEATURE_HISTORY_SEARCH and patients:history-search.
 */
import { ChevronLeft, ChevronRight, History, RotateCw } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import type { HistorySearchFilter, PatientSummary } from '../../../../src/api/generated/model'
import {
  PAGE_SIZE,
  REAL_HISTORY_SEARCH,
  canRetry,
  emptyFilter,
  historyProblemText,
  historySearchOn,
  mayHistorySearch,
  type HistoryProblem,
  type HistorySearchData,
  type Translation,
} from '../../../shri-health/historySearch'
import { fromSummary } from '../../../shri-health/search'
import { P } from '../app/paths'
import { initials } from '../lib/initials'
import { CriteriaChips, noMatchesText } from '../ui/CriteriaChips'
import { Avatar, Icon, Pill } from '../ui/primitives'

/** The bar's calls and its gates; the development preview passes stand-ins. */
export const HistorySearchContext = createContext<{ data: HistorySearchData; on: () => boolean; may: () => boolean }>({
  data: REAL_HISTORY_SEARCH,
  on: () => historySearchOn(),
  may: () => mayHistorySearch(),
})

export function useHistorySearch() {
  return useContext(HistorySearchContext)
}

/** The first suggestion in the patient search: runs only when clicked (D125). */
export function HistoryOffer({ text, id, selected, onStart }: { text: string; id: string; selected: boolean; onStart: () => void }) {
  return (
    // The option itself is the target: focus and keys stay with the combobox (aria-activedescendant).
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <li
      id={id}
      role="option"
      aria-selected={selected}
      onClick={onStart}
      className={`flex cursor-pointer min-h-[52px] w-full items-center gap-[12px] rounded-[16px] px-[10px] text-left text-sh-text transition-colors duration-150 ${selected ? 'bg-sh-hover-strong' : 'hover:bg-sh-hover'}`}
    >
      <span className="grid size-[36px] shrink-0 place-items-center rounded-full bg-sh-inner text-sh-ai">
        <Icon icon={History} size={17} />
      </span>
      <span className="min-w-0 flex-1 truncate text-[14px]">
        Search by history: <span className="font-medium">‘{text}’</span>
      </span>
      <Icon icon={ChevronRight} size={16} className="text-sh-chev" />
    </li>
  )
}

type Phase =
  | { kind: 'translating' }
  | { kind: 'review' }
  | { kind: 'searching' }
  | { kind: 'results'; patients: PatientSummary[]; count: number; nextCursor?: string }
  | { kind: 'problem'; problem: HistoryProblem; retry: (() => void) | null }

export function HistoryPanel({ text, onClose, onPicked, onForbidden }: { text: string; onClose: () => void; onPicked: () => void; onForbidden: () => void }) {
  const { data } = useHistorySearch()
  const [phase, setPhase] = useState<Phase>({ kind: 'translating' })
  const [translation, setTranslation] = useState<Translation | null>(null)
  const [filter, setFilter] = useState<HistorySearchFilter>({})
  // The cursors of the pages seen so far, for Previous page; the first page has none.
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined])
  const live = useRef(true)

  // The parent passes a new onForbidden on every render; a ref keeps `fail` and `translate` stable,
  // so a re-render of the search box never sends the question again (#85 7615232685).
  const forbidden = useRef(onForbidden)
  forbidden.current = onForbidden
  const fail = useCallback((problem: HistoryProblem, retry: () => void) => {
    if (problem.kind === 'forbidden') forbidden.current()
    else setPhase({ kind: 'problem', problem, retry: canRetry(problem) ? retry : null })
  }, [])

  const translate = useCallback(async () => {
    setPhase({ kind: 'translating' })
    const out = await data.translate(text)
    if (!live.current) return
    if (out.kind === 'problem') return fail(out.problem, () => void translate())
    setTranslation(out.translation)
    setFilter(out.translation.filter)
    setPhase({ kind: 'review' })
  }, [data, text, fail])

  // The question is read once per text: the panel opens on a click or Enter with the text, and only
  // a new text reads it again. Nothing retries by itself; "Try again" is the doctor's click.
  const latestTranslate = useRef(translate)
  latestTranslate.current = translate
  useEffect(() => {
    live.current = true
    void latestTranslate.current()
    return () => {
      live.current = false
    }
  }, [text])

  const search = async (pages: (string | undefined)[]) => {
    setPhase({ kind: 'searching' })
    const out = await data.search(filter, pages[pages.length - 1])
    if (!live.current) return
    if (out.kind === 'problem') return fail(out.problem, () => void search(out.problem.kind === 'bad-cursor' ? [undefined] : pages))
    setCursors(pages)
    setPhase({ kind: 'results', patients: out.patients, count: out.count, ...(out.nextCursor ? { nextCursor: out.nextCursor } : {}) })
  }

  const header = (
    <div className="flex items-center gap-[8px] px-[4px] pt-[10px]">
      <Pill variant="control" size="xl" icon={ChevronLeft} onClick={onClose}>
        Search by name
      </Pill>
      <p className="min-w-0 flex-1 truncate text-[12px] text-sh-text-3">History search: ‘{text}’</p>
    </div>
  )

  if (phase.kind === 'translating')
    return (
      <div className="flex flex-col gap-[10px]">
        {header}
        <p role="status" className="px-[12px] py-[8px] text-[13px] text-sh-text-2">
          Reading the question…
        </p>
      </div>
    )

  if (phase.kind === 'problem')
    return (
      <div className="flex flex-col gap-[10px]">
        {header}
        <div role="alert" className="flex flex-wrap items-center gap-[10px] px-[12px] py-[8px] text-[13px] text-sh-text">
          <span className="min-w-0 flex-1">{historyProblemText(phase.problem)}</span>
          {phase.retry && (
            <Pill variant="control" size="xl" icon={RotateCw} onClick={phase.retry}>
              Try again
            </Pill>
          )}
        </div>
        {translation && phase.problem.kind === 'invalid' && (
          <div className="px-[12px]">
            <CriteriaChips filter={filter} unmapped={translation.unmapped} onChange={setFilter} />
            <Pill variant="primary" size="xl" className="mt-[10px]" disabled={emptyFilter(filter)} onClick={() => void search([undefined])}>
              Search
            </Pill>
          </div>
        )}
      </div>
    )

  if (phase.kind === 'review' || phase.kind === 'searching')
    return (
      <div className="flex flex-col gap-[10px]">
        {header}
        <div className="flex flex-col gap-[10px] px-[12px] pb-[8px]">
          <p className="text-[12px] text-sh-text-3">Check the criteria, change any of them, then search. Only these are searched.</p>
          <CriteriaChips filter={filter} unmapped={translation?.unmapped ?? []} onChange={setFilter} />
          {emptyFilter(filter) && <p className="text-[12px] text-sh-text-2">Add at least one criterion: no criteria are left.</p>}
          <Pill variant="primary" size="xl" className="self-start" disabled={phase.kind === 'searching' || emptyFilter(filter)} onClick={() => void search([undefined])}>
            {phase.kind === 'searching' ? 'Searching…' : 'Search'}
          </Pill>
        </div>
      </div>
    )

  const page = cursors.length
  return (
    <div className="flex flex-col gap-[10px]">
      {header}
      <div className="flex flex-col gap-[8px] px-[12px]">
        <CriteriaChips filter={filter} label="Searched for" />
        <div className="flex flex-wrap items-center gap-[8px]">
          <p role="status" className="min-w-0 flex-1 text-[13px] font-semibold text-sh-text">
            {phase.count === 1 ? '1 patient' : `${phase.count.toLocaleString('en-US')} patients`}
            {phase.count > 0 && <span className="font-normal text-sh-text-3"> · page {page} of {Math.ceil(phase.count / PAGE_SIZE)}</span>}
          </p>
          <Pill variant="control" size="xl" onClick={() => setPhase({ kind: 'review' })}>
            Change criteria
          </Pill>
        </div>
      </div>
      {phase.patients.length === 0 ? (
        <p className="px-[12px] pb-[8px] text-[13px] text-sh-text-2">{noMatchesText(filter)}</p>
      ) : (
        <ul aria-label="History search results" className="flex flex-col gap-[2px]">
          {phase.patients.map((s) => {
            const p = fromSummary(s)
            return (
              <li key={p.id}>
                <Link to={P.record(p.id)} onClick={onPicked} className="flex h-[52px] items-center gap-[12px] rounded-[16px] px-[10px] text-sh-text transition-colors duration-150 hover:bg-sh-hover">
                  <Avatar initials={initials(p.name)} variant="pend" size={36} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium">{p.name}</span>
                    <span className="block truncate text-[12px] tabular-nums text-sh-text-3">{`${p.uhid} · ${p.age}/${p.sex}`}</span>
                  </span>
                  <Icon icon={ChevronRight} size={16} className="text-sh-chev" />
                </Link>
              </li>
            )
          })}
        </ul>
      )}
      {(page > 1 || phase.nextCursor) && (
        <div className="flex justify-between gap-[8px] px-[4px] pb-[4px]">
          <Pill variant="control" size="xl" icon={ChevronLeft} disabled={page <= 1} onClick={() => void search(cursors.slice(0, -1))}>
            Previous page
          </Pill>
          <Pill variant="control" size="xl" disabled={!phase.nextCursor} onClick={() => phase.nextCursor && void search([...cursors, phase.nextCursor])}>
            Next page
          </Pill>
        </div>
      )}
    </div>
  )
}
