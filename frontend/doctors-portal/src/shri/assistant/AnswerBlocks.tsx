/**
 * SHRI_HEALTH: one assistant answer in dashboard mode (D128; #508), drawn from its typed blocks:
 * cited text, a table, a list (each item with its priority and the record it opens), patient cards
 * that open the chart, a lab trend, and suggested drafts. Plain text only: nothing from the model is
 * drawn as HTML. Uncited text is not shown (D127); with nothing to show it says "Not in the chart."
 * Criteria chips (the history search, #504) are not drawn here yet. Links carry opaque IDs only (D13).
 */

import { ChevronRight, CircleHelp, Sparkles } from 'lucide-react'
import type { ReactNode, Ref } from 'react'
import { useNavigate } from 'react-router-dom'

import type { AiSourceLink, AnswerBlock, AnswerLink, AssistantAnswer, HistorySearchFilter, SuggestedAction } from '../../../../src/api/generated/model'
import { actionView, routeForAnswerLink, seriesFromLabTrend, shownBlocks, type ActionView } from '../../../shri-health/copilot'
import { labOrdersOn } from '../../../shri-health/labOrders'
import { cn } from '../lib/cn'
import { TrendPanel } from '../record/LabTrendCard'
import { Icon, PillTag } from '../ui/primitives'

import { Action, Sources } from './CopilotAnswer'
import { CriteriaChips, noMatchesText } from '../ui/CriteriaChips'

const PRIORITY: Record<string, { word: string; tone: string }> = {
  high: { word: 'High priority', tone: 'bg-sh-crit-bg text-sh-crit-fg' },
  normal: { word: 'Normal', tone: 'bg-sh-neu-bg text-sh-text-2' },
  low: { word: 'Low', tone: 'bg-sh-neu-bg text-sh-text-3' },
}

/** `label` names the link for screen readers when its visible text alone (a time, say) doesn't say what it opens. */
function LinkOrText({ link, label, children, onOpen }: { link?: AnswerLink; label?: string; children: ReactNode; onOpen: (to: string) => void }) {
  const to = link ? routeForAnswerLink(link) : null
  if (!to) return <span className="min-w-0 flex-1">{children}</span>
  return (
    <button type="button" onClick={() => onOpen(to)} aria-label={label} className="inline-flex min-h-[44px] min-w-0 flex-1 items-center gap-[4px] text-left text-sh-text underline-offset-2 hover:underline">
      <span className="min-w-0 flex-1">{children}</span>
      <Icon icon={ChevronRight} size={13} className="shrink-0 text-sh-muted" />
    </button>
  )
}

function Block({ b, prescriber, encounterId, onOpen, onSource }: { b: AnswerBlock; prescriber: boolean; encounterId?: string; onOpen: (to: string) => void; onSource: (src: AiSourceLink) => void }) {
  const title = b.title ? <h4 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-sh-text-3">{b.title}</h4> : null
  switch (b.type) {
    case 'criteria':
      return (
        <section className="flex flex-col gap-[6px]">
          {title}
          <CriteriaChips filter={b.filter ?? {}} unmapped={b.unmapped ?? []} label="Searched for" />
        </section>
      )
    case 'text':
      return (
        <section className="flex flex-col gap-[4px]">
          {title}
          <p className="text-[14px]/[1.4] text-sh-text">{b.text}</p>
          <Sources sources={b.sources ?? []} onOpen={onSource} />
        </section>
      )
    case 'table':
      return (
        <section className="flex min-w-0 flex-col gap-[4px]">
          {title}
          {/* A narrow panel scrolls the table, never the page. */}
          <div className="sh-scrollbar max-w-full overflow-x-auto" tabIndex={0} role="region" aria-label={b.title ?? 'Table'}>
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr>
                  {b.columns!.map((c) => (
                    <th key={c} scope="col" className="whitespace-nowrap border-b border-sh-line px-[6px] py-[4px] text-left font-medium text-sh-text-2">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {b.rows!.map((r, i) => (
                  <tr key={i}>
                    {r.cells.map((cell, j) => (
                      <td key={j} className="border-b border-sh-line px-[6px] py-[4px] align-top text-sh-text">
                        {j === 0 && r.link ? (
                          <LinkOrText link={r.link} label={`Open ${r.cells.filter(Boolean).join(', ')}`} onOpen={onOpen}>
                            {cell}
                          </LinkOrText>
                        ) : (
                          cell
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )
    case 'list':
      return (
        <section className="flex flex-col gap-[4px]">
          {title}
          <ul className="flex flex-col gap-[6px]">
            {b.items!.map((it, i) => (
              <li key={i} className="flex flex-wrap items-start gap-x-[8px] gap-y-[2px] text-[14px]/[1.4]">
                {it.priority && PRIORITY[it.priority] && (
                  <span className={cn('mt-[2px] shrink-0 rounded-full px-[8px] py-[1px] text-[11px] font-medium', PRIORITY[it.priority].tone)}>{PRIORITY[it.priority].word}</span>
                )}
                <LinkOrText link={it.link} onOpen={onOpen}>
                  {it.text}
                </LinkOrText>
                {it.sources && it.sources.length > 0 && <Sources sources={it.sources} onOpen={onSource} />}
              </li>
            ))}
          </ul>
        </section>
      )
    case 'patients':
      return (
        <section className="flex flex-col gap-[4px]">
          {title}
          <ul className="flex flex-col gap-[6px]">
            {b.patients!.map((p) => (
              <li key={p.patientId}>
                <button
                  type="button"
                  onClick={() => onOpen(`/patient/${encodeURIComponent(p.patientId)}`)}
                  aria-label={`Open ${p.displayName}’s chart`}
                  className="flex min-h-[44px] w-full items-center gap-[10px] rounded-[14px] bg-sh-surface px-[12px] py-[8px] text-left transition-colors duration-150 hover:bg-sh-hover"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium text-sh-text">{p.displayName}</span>
                    <span className="block truncate text-[12px] text-sh-text-3">{[p.mrn && `MRN ${p.mrn}`, p.detail].filter(Boolean).join(' · ')}</span>
                  </span>
                  <Icon icon={ChevronRight} size={14} className="shrink-0 text-sh-muted" />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )
    case 'trend': {
      const s = seriesFromLabTrend(b.labTrend!)
      return s.readings.length > 1 ? <TrendPanel s={s} /> : <p className="text-[13px] text-sh-text-2">{s.readings.length === 1 ? `${s.name}: one result so far.` : `No ${s.name} results in the chart.`}</p>
    }
    case 'actions': {
      const shown = b.actions!.map((a) => ({ a, view: actionView(a, { prescriber, encounterId, labOrders: labOrdersOn() }) })).filter((x): x is { a: SuggestedAction; view: Exclude<ActionView, 'hidden'> } => x.view !== 'hidden')
      if (shown.length === 0) return null
      return (
        <section aria-label="Suggested drafts" className="flex flex-col gap-[6px]">
          <p className="text-[12px] text-sh-text-3">Suggestions only: nothing is created until you confirm it.</p>
          <ul className="flex flex-col gap-[6px]">
            {shown.map(({ a, view }) => (
              <Action key={a.sequence} a={a} view={view} encounterId={encounterId} onOpen={onSource} />
            ))}
          </ul>
        </section>
      )
    }
    default:
      return null
  }
}

/** The clinical criteria the history search runs on (#580); age, sex and the "can't search yet"
 *  terms alone search nothing. */
function searchable(f: HistorySearchFilter): boolean {
  return Boolean(f.conditions?.length || f.medications?.length || f.labs?.length || f.visitReasons?.length)
}
const searchFailed = (unavailable: string[]) => unavailable.some((u) => u.startsWith('history search'))
const NOTHING_SEARCHABLE = 'Nothing here can be searched yet. To search, add a condition, medicine, lab result or visit reason.'

export function AnswerBlocks({ answer, prescriber, focusRef }: { answer: AssistantAnswer; prescriber: boolean; focusRef?: Ref<HTMLDivElement> }) {
  const navigate = useNavigate()
  const blocks = shownBlocks(answer)
  const searched = blocks.find((b) => b.type === 'criteria')
  // A dashboard source opens its patient or visit; other records have no screen to open from here.
  const onSource = (src: AiSourceLink) => {
    const to = routeForAnswerLink(src)
    if (to) navigate(to)
  }
  return (
    <div ref={focusRef} tabIndex={-1} className="flex min-w-0 flex-col gap-[10px] rounded-[18px] rounded-bl-[6px] bg-sh-inner px-[14px] py-[10px] outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-sh-accent">
      <PillTag tone="neu" size="xs" icon={Sparkles} className="self-start font-medium">
        AI-generated · {answer.generatedBy.modelName}
      </PillTag>
      {blocks.length === 0 ? (
        <p className="flex items-start gap-[8px] text-[14px] text-sh-text">
          <Icon icon={CircleHelp} size={14} className="mt-[3px] shrink-0 text-sh-muted" />
          Not in the chart.
        </p>
      ) : (
        blocks.map((b, i) => <Block key={i} b={b} prescriber={prescriber} encounterId={answer.encounterId} onOpen={navigate} onSource={onSource} />)
      )}
      {/* A history search that found nobody says so, and how to widen it (Vimal on #85, 8 Dec).
          Only after a search ran: with nothing searchable, or a search that failed, nobody was looked for. */}
      {searched && !blocks.some((b) => b.type === 'patients') && !searchFailed(answer.unavailable) && (
        <p className="text-[13px] text-sh-text-2">{searchable(searched.filter ?? {}) ? noMatchesText(searched.filter ?? {}) : NOTHING_SEARCHABLE}</p>
      )}
      {/* Parts the doctor may not read, or that have no source yet, are named, never guessed. */}
      {answer.unavailable.length > 0 && <p className="text-[12px] text-sh-text-3">Not included: {answer.unavailable.join(', ')}.</p>}
      {answer.insufficientEvidence && blocks.length > 0 && (
        <p className="flex items-start gap-[8px] text-[13px] text-sh-text-2">
          <Icon icon={CircleHelp} size={13} className="mt-[2px] shrink-0 text-sh-muted" />
          The records don&rsquo;t fully answer this.
        </p>
      )}
    </div>
  )
}
