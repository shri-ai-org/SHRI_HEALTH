/**
 * SHRI_HEALTH: one Copilot answer in the assistant bubble, patient mode (D127, D128; #491). Only
 * cited statements are shown, each with links to its records; with none, "Not in the chart". A
 * lab trend is drawn from the observations the answer carries (never from the model), with the
 * Test results tab's own trend panel. Suggested drafts are suggestions: Confirm appears only for
 * MD and APP when the server allows the draft, and only where its own screen exists (a follow-up
 * opens the visit's follow-up page pre-filled; nothing is created until the doctor sends it there).
 * Orders and referrals have no screen yet, so they are text only.
 */

import { CalendarClock, CircleHelp, ClipboardList, Sparkles } from 'lucide-react'
import { createContext, useContext, useRef, useState, type Ref } from 'react'
import { useNavigate } from 'react-router-dom'

import type { AiSourceLink, ChartAnswer, SuggestedAction } from '../../../../src/api/generated/model'
import { actionView, citedStatements, seriesFromLabTrend, type ActionView } from '../../../shri-health/copilot'
import { aiSourceLabel } from '../../../shri-health/aiSources'
import { draftOrder, labOrdersOn, problemText, rememberSuggestedDraft, suggestedDraft, type OrderProblem } from '../../../shri-health/labOrders'
import { TrendPanel } from '../record/LabTrendCard'
import { formatValue } from '../logic/labTrends'
import { Icon, Pill, PillTag } from '../ui/primitives'

/**
 * Each source's label; labels that repeat are numbered ("Visit 1", "Visit 2"), so two links never
 * read the same (a source the server sends without a label falls back to its record type).
 */
export function sourceLabels(sources: AiSourceLink[]): string[] {
  const labels = sources.map(aiSourceLabel)
  const seen = new Map<string, number>()
  return labels.map((l) => {
    if (labels.filter((x) => x === l).length < 2) return l
    const n = (seen.get(l) ?? 0) + 1
    seen.set(l, n)
    return `${l} ${n}`
  })
}

export function Sources({ sources, onOpen }: { sources: AiSourceLink[]; onOpen: (src: AiSourceLink) => void }) {
  const labels = sourceLabels(sources)
  return (
    <span className="flex flex-wrap gap-x-[10px] gap-y-[2px]">
      {sources.map((src, j) => (
        <button
          key={`${src.resourceId}-${j}`}
          type="button"
          onClick={() => onOpen(src)}
          className="inline-flex min-h-[44px] items-center text-[12px] font-medium text-sh-ai underline-offset-2 hover:underline"
          aria-label={`Source: ${labels[j]}`}
        >
          {labels[j]}
        </button>
      ))}
    </span>
  )
}

const KIND: Record<string, string> = { order: 'Suggested test', referral: 'Suggested referral', 'follow-up': 'Suggested follow-up' }

/**
 * "Create draft order" for a suggested test (VITE_FEATURE_LAB_ORDERS, MD and APP): a routine draft
 * on the open visit with the suggestion's words as the reason and the answer as its provenance,
 * then the visit's Orders page, where the doctor reviews and signs it. One key per suggestion, the
 * same on a retry.
 */
/** The draft call and what follows it; the development preview swaps in stand-ins so it never calls the API. */
export const DraftOrderContext = createContext<{ draft: typeof draftOrder; opened?: (encounterId: string) => void }>({ draft: draftOrder })

function CreateDraftOrder({ a, encounterId, patientId, answerId }: { a: SuggestedAction; encounterId: string; patientId: string; answerId: string }) {
  const navigate = useNavigate()
  const { draft, opened } = useContext(DraftOrderContext)
  const key = useRef(crypto.randomUUID())
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<OrderProblem | null>(null)
  const create = async () => {
    if (busy || !a.orderableTestId) return
    setBusy(true)
    setProblem(null)
    const out = await draft(suggestedDraft({ patientId, encounterId, testId: a.orderableTestId, text: a.text, aiChartAnswerId: answerId }), key.current)
    setBusy(false)
    if (out.kind === 'done') {
      rememberSuggestedDraft(out.order.id)
      if (opened) opened(encounterId)
      else navigate(`/encounter/${encodeURIComponent(encounterId)}/orders`)
      return
    }
    setProblem(out.problem)
  }
  return (
    <>
      <Pill variant="accent" size="xl" icon={ClipboardList} className="self-start" disabled={busy} onClick={() => void create()}>
        {busy ? 'Creating the draft…' : 'Create draft order'}
      </Pill>
      {problem && (
        <p role="alert" className="text-[12px] text-sh-text">
          {problem.kind === 'restricted' ? 'Restricted chart' : problemText(problem)}
        </p>
      )}
    </>
  )
}

export function Action({ a, view, encounterId, patientId, answerId, onOpen }: { a: SuggestedAction; view: Exclude<ActionView, 'hidden'>; encounterId?: string; patientId?: string; answerId?: string; onOpen: (src: AiSourceLink) => void }) {
  const navigate = useNavigate()
  return (
    <li className="flex flex-col gap-[6px] rounded-[14px] bg-sh-surface px-[12px] py-[10px]">
      <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-sh-text-3">{KIND[a.kind] ?? 'Suggestion'}</span>
      <p className="text-[14px]/[1.4] text-sh-text">{a.text}</p>
      <Sources sources={a.sources} onOpen={onOpen} />
      {view === 'confirm' && a.kind === 'order' && encounterId && patientId && answerId ? (
        <CreateDraftOrder a={a} encounterId={encounterId} patientId={patientId} answerId={answerId} />
      ) : view === 'needs-visit' ? (
        <p className="text-[12px] text-sh-text-3">Open a visit to order.</p>
      ) : view === 'confirm' && a.kind === 'follow-up' && encounterId ? (
        <Pill
          variant="accent"
          size="xl"
          icon={CalendarClock}
          className="self-start"
          // The follow-up page opens pre-filled; the request is made only when the doctor sends it there.
          onClick={() => navigate(`/encounter/${encodeURIComponent(encounterId)}/follow-up`, { state: { copilotFollowUpWeeks: a.followUpWeeks } })}
        >
          Review follow-up in {a.followUpWeeks} {a.followUpWeeks === 1 ? 'week' : 'weeks'}
        </Pill>
      ) : a.kind === 'referral' ? (
        <p className="text-[12px] text-sh-text-3">Referring from here isn’t available yet.</p>
      ) : a.kind === 'order' && !labOrdersOn() ? (
        <p className="text-[12px] text-sh-text-3">Ordering from here isn’t available yet.</p>
      ) : null}
    </li>
  )
}

export function CopilotAnswer({
  answer,
  prescriber,
  encounterId,
  onOpen,
  focusRef,
}: {
  answer: ChartAnswer
  /** MD or APP: the roles that may create drafts (D127). */
  prescriber: boolean
  /** The visit the question was asked from, if any. */
  encounterId?: string
  onOpen: (src: AiSourceLink) => void
  focusRef?: Ref<HTMLDivElement>
}) {
  const statements = citedStatements(answer)
  const visit = answer.encounterId ?? encounterId
  const trend = answer.labTrend ? seriesFromLabTrend(answer.labTrend) : null
  const actions = (answer.suggestedActions ?? [])
    .map((a) => ({ a, view: actionView(a, { prescriber, encounterId: visit, labOrders: labOrdersOn() }) }))
    .filter((x): x is { a: SuggestedAction; view: Exclude<ActionView, 'hidden'> } => x.view !== 'hidden')
  const nothing = statements.length === 0 && !trend && actions.length === 0

  return (
    <div ref={focusRef} tabIndex={-1} className="flex flex-col gap-[8px] rounded-[18px] rounded-bl-[6px] bg-sh-inner px-[14px] py-[10px] outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-sh-accent">
      <PillTag tone="neu" size="xs" icon={Sparkles} className="self-start font-medium">
        AI-generated · {answer.generatedBy.modelName}
      </PillTag>
      {nothing ? (
        <p className="flex items-start gap-[8px] text-[14px] text-sh-text">
          <Icon icon={CircleHelp} size={14} className="mt-[3px] shrink-0 text-sh-muted" />
          Not in the chart.
        </p>
      ) : (
        statements.length > 0 && (
          <ul className="flex flex-col gap-[8px]">
            {statements.map((st) => (
              <li key={st.sequence} className="flex flex-col gap-[4px]">
                <p className="text-[14px]/[1.4] text-sh-text">{st.text}</p>
                <Sources sources={st.sources} onOpen={onOpen} />
              </li>
            ))}
          </ul>
        )
      )}

      {/* The series as stored: two or more values draw the chart; one is a value; none says so. */}
      {trend &&
        (trend.readings.length > 1 ? (
          <TrendPanel s={trend} />
        ) : trend.readings.length === 1 ? (
          <p className="text-[13px] text-sh-text-2">
            <span className="font-medium text-sh-text">{trend.name}</span> {formatValue(trend.readings[0].value)}
            {trend.unit ? ` ${trend.unit}` : ''}: one result so far.
          </p>
        ) : (
          <p className="text-[13px] text-sh-text-2">No {trend.name} results in the chart.</p>
        ))}

      {actions.length > 0 && (
        <section aria-label="Suggested drafts" className="flex flex-col gap-[6px]">
          <p className="text-[12px] text-sh-text-3">Suggestions only: nothing is created until you confirm it.</p>
          <ul className="flex flex-col gap-[6px]">
            {actions.map(({ a, view }) => (
              <Action key={a.sequence} a={a} view={view} encounterId={visit} patientId={answer.patientId} answerId={answer.id} onOpen={onOpen} />
            ))}
          </ul>
        </section>
      )}

      {/* A partial answer: what the chart says, and that it doesn't say it all. */}
      {answer.insufficientEvidence && !nothing && (
        <p className="flex items-start gap-[8px] text-[13px] text-sh-text-2">
          <Icon icon={CircleHelp} size={13} className="mt-[2px] shrink-0 text-sh-muted" />
          The chart doesn&rsquo;t fully answer this.
        </p>
      )}
    </div>
  )
}
