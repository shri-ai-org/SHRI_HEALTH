/**
 * SHRI_HEALTH: the assistant on the API — chart questions and answers (D70; listSuggestedQuestions,
 * createChartQuestion, getChartAnswer). It asks about the patient in view: on a visit's pages the
 * visit is named too (consultation, prescribing), on the record the chart. Every statement links to
 * the record it comes from; when the chart doesn't hold the answer it says "Not in the chart" and
 * nothing else. Answers are AI-generated and labelled so; they never change the chart. With the AI
 * off, unavailable or over budget the assistant stays open and says "AI is unavailable right now"
 * on that question; nothing else on the screen changes. A render failure inside the assistant is
 * caught here and said the same way, so the drawer never closes or takes the page down.
 *
 * The Clinical Copilot, patient mode (D127, D128; #491): the starters carry their intent, an answer
 * may carry a lab trend and suggested drafts (CopilotAnswer), and each refusal is said for what it
 * is: a role whose AI is switched off loses the AI part, a restricted chart says "Restricted chart",
 * a clinic switch that is off is named, and an answer that takes too long says so.
 */

import { ArrowUp, CornerDownRight, Lock, RotateCcw } from 'lucide-react'
import { Component, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import type { ChartQuestionIntent, ChartQuestionPageType } from '../../../../src/api/generated/model'
import { routeForAiSource } from '../../../shri-health/aiSources'
import { askAssistant, askCopilot, copilotSuggestions, DASHBOARD_STARTERS, type AssistantOutcome, type CopilotOutcome } from '../../../shri-health/copilot'
import { maybeEncounter } from '../../../shri-health/encounter'
import { signedInUser } from '../../../shri-health/opd'
import { Icon, RoundButton } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

import { AnswerBlocks } from './AnswerBlocks'
import { CopilotAnswer } from './CopilotAnswer'

export interface ChartContext {
  patientId?: string
  encounterId?: string
  pageType: ChartQuestionPageType
}

/** What the assistant asks about, from the address: a visit's pages, or a patient's record. */
export function useChartContext(): ChartContext {
  const { pathname } = useLocation()
  const visit = /^\/encounter\/([^/]+)(?:\/([^/]+))?/.exec(pathname)
  const encounterId = visit?.[1]
  const fromVisit = maybeEncounter(encounterId)?.patientId
  if (visit) return { encounterId, patientId: fromVisit, pageType: visit[2] === 'rx' ? 'prescribing' : 'consultation' }
  const record = /^\/patient\/([^/]+)/.exec(pathname)
  return { patientId: record?.[1], pageType: 'chart' }
}

interface Turn {
  id: number
  patientId: string
  encounterId?: string
  q: string
  intent?: string
  /** Patient mode asks the chart (#491); dashboard mode, with no chart open, asks the assistant (#508). */
  mode: 'patient' | 'dashboard'
  outcome?: CopilotOutcome | AssistantOutcome
}

/** What the clinic's AI switches are called on the admin screen. */
const SWITCH_NAME: Record<string, string> = {
  'chart-summary': 'Chart summary',
  'medication-assistance': 'Medication assistance',
  'order-suggestion': 'Order suggestions',
  'ambient-documentation': 'Ambient documentation',
}

/** Each refusal in plain words, said on the question it answers. */
export function refusalText(o: Exclude<CopilotOutcome, { kind: 'ok' }>): string {
  switch (o.kind) {
    case 'switched-off':
      return 'The assistant isn’t turned on for your role.'
    case 'restricted':
      return 'Restricted chart. Open it through break-glass on the record to ask about it.'
    case 'not-found':
      return 'This patient or visit couldn’t be found. Reload the page.'
    case 'feature-disabled':
      return o.feature && SWITCH_NAME[o.feature]
        ? `The practice has turned off “${SWITCH_NAME[o.feature]}”, so this question can’t be answered.`
        : 'The practice has turned off the AI feature this question needs.'
    case 'invalid':
      return 'That question couldn’t be sent. Try rewording it.'
    case 'rate-limited':
      return 'Too many questions just now. Wait a minute, then try again.'
    case 'timeout':
      return 'The answer is taking too long. Try again in a moment.'
    case 'unavailable':
    case 'error':
      return AI_UNAVAILABLE
  }
}

/** Said on a question the AI couldn't answer, whatever the reason (off, down, over budget, offline). */
export const AI_UNAVAILABLE = 'AI is unavailable right now.'

/** Keeps a render failure inside the assistant: it says so in place and the drawer stays open. */
class AssistantBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="flex flex-col items-start gap-[8px] px-[18px] py-[12px]">
        <p role="alert" className="text-[14px] text-sh-warn-fg">
          {AI_UNAVAILABLE}
        </p>
        <button
          type="button"
          onClick={() => this.setState({ failed: false })}
          className="inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[8px] text-[13px] font-medium text-sh-ai transition-colors duration-150 hover:bg-sh-hover"
        >
          <Icon icon={RotateCcw} size={13} />
          Try again
        </button>
      </div>
    )
  }
}

/** The conversation, the starters and the composer; the drawer and the page frame it. */
export function RealAssistantBody(props: ConversationProps) {
  return (
    <AssistantBoundary>
      <Conversation {...props} />
    </AssistantBoundary>
  )
}

interface ConversationProps {
  onSourceOpened?: () => void
  /** The data layer; tests pass their own. */
  ask?: typeof askCopilot
  suggest?: typeof copilotSuggestions
  askDashboard?: typeof askAssistant
  /** The development preview names its own patient, visit and role instead of the address and sign-in. */
  context?: ChartContext
  prescriber?: boolean
}

function Conversation({ onSourceOpened, ask: askApi = askCopilot, suggest = copilotSuggestions, context, prescriber: asPrescriber, askDashboard = askAssistant }: ConversationProps) {
  const fromAddress = useChartContext()
  const ctx = context ?? fromAddress
  const navigate = useNavigate()
  const [turns, setTurns] = useState<Turn[]>([])
  const [starters, setStarters] = useState<{ question: string; intent: string }[]>([])
  const [text, setText] = useState('')
  const latest = useRef<HTMLLIElement>(null)
  const answerRef = useRef<HTMLDivElement>(null)
  const [focusTurn, setFocusTurn] = useState<number | null>(null)
  /** MD and APP may create drafts (D127); the server's `canCreateDraft` must agree too. */
  const prescriber = asPrescriber ?? signedInUser()?.roles.some((r) => r === 'MD' || r === 'APP') ?? false
  /** A role whose AI is switched off (403 permission-denied) loses the AI part for this session. */
  const switchedOff = turns.some((t) => t.outcome?.kind === 'switched-off')

  const dashboard = !ctx.patientId
  useEffect(() => {
    let live = true
    // On a dashboard the starters are the dashboard's own questions.
    if (dashboard) {
      setStarters(DASHBOARD_STARTERS)
      return
    }
    suggest(ctx.pageType)
      .then((qs) => live && setStarters(qs.slice(0, 4)))
      // Without suggestions the composer still works; a refusal shows on the question asked.
      .catch(() => live && setStarters([]))
    return () => {
      live = false
    }
  }, [ctx.pageType, suggest, dashboard])

  // The conversation belongs to one patient: opening another chart starts a new one.
  useEffect(() => {
    setTurns([])
  }, [ctx.patientId])

  useEffect(() => {
    if (turns.length > 0) latest.current?.scrollIntoView({ block: 'start' })
  }, [turns.length])

  // Focus moves to an answer (or its refusal) when it arrives; the log announces it too.
  useEffect(() => {
    if (focusTurn !== null) answerRef.current?.focus({ preventScroll: false })
  }, [focusTurn])

  function ask(q: string, intent?: string) {
    const question = q.trim()
    if (question.length < 3) return
    const id = Date.now()
    const patientId = ctx.patientId
    const encounterId = ctx.encounterId
    setText('')
    if (!patientId) {
      // Dashboard mode (D128): no chart open; the answer is typed blocks from the caller's own records.
      setTurns((t) => [...t, { id, patientId: '', q: question, intent, mode: 'dashboard' }])
      void askDashboard({ question, intent }).then((outcome) => {
        setTurns((t) => t.map((x) => (x.id === id ? { ...x, outcome } : x)))
        setFocusTurn(id)
      })
      return
    }
    setTurns((t) => [...t, { id, patientId, encounterId, q: question, intent, mode: 'patient' }])
    void askApi({ question, intent: intent as ChartQuestionIntent | undefined, pageType: ctx.pageType, patientId, encounterId }).then((outcome) => {
      // An answer is kept only on its own turn, and only when it is about that turn's patient.
      if (outcome.kind === 'ok' && outcome.answer.patientId !== patientId) return
      setTurns((t) => t.map((x) => (x.id === id ? { ...x, outcome } : x)))
      setFocusTurn(id)
    })
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    ask(text)
  }
  const open = (patientId: string, src: Parameters<typeof routeForAiSource>[1]) => {
    onSourceOpened?.()
    navigate(routeForAiSource(patientId, src))
  }

  if (switchedOff) {
    return (
      <p role="status" className="px-[18px] py-[12px] text-[14px] text-sh-text-2">
        {refusalText({ kind: 'switched-off' })} Ask your administrator if you need it.
      </p>
    )
  }

  return (
    <>
      <div className="sh-scrollbar min-h-0 flex-1 overflow-y-auto px-[18px] pt-[18px] pb-[12px]">
        {turns.length === 0 && starters.length > 0 && (
          <section aria-labelledby="assistant-suggested" className="flex flex-col gap-[8px]">
            <h3 id="assistant-suggested" className="text-[12px] text-sh-text-3">
              Suggested questions
            </h3>
            {starters.map((s) => (
              <button
                key={s.question}
                type="button"
                onClick={() => ask(s.question, s.intent)}
                className="flex min-h-[44px] items-center gap-[10px] rounded-[16px] bg-sh-inner px-[14px] py-[10px] text-left text-[14px]/[1.4] text-sh-text transition-colors duration-150 hover:bg-sh-hover-strong"
              >
                <Icon icon={CornerDownRight} size={14} className="text-sh-muted" />
                <span className="min-w-0 flex-1">{s.question}</span>
              </button>
            ))}
          </section>
        )}
        {/* The log is a wrapper, so the list keeps its list semantics (axe: a list item must sit in a list). */}
        <div role="log" aria-live="polite" aria-label="Conversation">
        <ol aria-label="Questions and answers" className="flex flex-col gap-[12px]">
          {turns.filter((t) => t.patientId === (ctx.patientId ?? '')).map((t, i, shown) => (
            <li key={t.id} ref={i === shown.length - 1 ? latest : undefined} className="flex scroll-mt-[8px] flex-col gap-[8px]">
              <div className="ml-auto max-w-[88%] rounded-[18px] rounded-br-[6px] bg-sh-primary px-[14px] py-[9px] text-[14px]/[1.4] text-sh-on-primary">{t.q}</div>
              {!t.outcome && (
                <p role="status" className="text-[13px] text-sh-text-3">
                  {dashboard ? 'Looking it up…' : 'Looking in the chart…'}
                </p>
              )}
              {t.outcome && t.outcome.kind !== 'ok' && (
                <div ref={t.id === focusTurn ? answerRef : undefined} tabIndex={-1} className="flex flex-col items-start gap-[6px] outline-none">
                  <p role="alert" className={t.outcome.kind === 'restricted' ? 'flex items-center gap-[6px] text-[13px] font-medium text-sh-text' : 'text-[13px] text-sh-warn-fg'}>
                    {t.outcome.kind === 'restricted' && <Icon icon={Lock} size={13} />}
                    {refusalText(t.outcome)}
                  </p>
                  {(t.outcome.kind === 'timeout' || t.outcome.kind === 'rate-limited' || t.outcome.kind === 'unavailable' || t.outcome.kind === 'error') && (
                    <button
                      type="button"
                      onClick={() => {
                        setTurns((all) => all.filter((x) => x.id !== t.id))
                        ask(t.q, t.intent)
                      }}
                      className="inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[8px] text-[13px] font-medium text-sh-ai transition-colors duration-150 hover:bg-sh-hover"
                    >
                      <Icon icon={RotateCcw} size={13} />
                      Try again
                    </button>
                  )}
                </div>
              )}
              {t.outcome?.kind === 'ok' && 'blocks' in t.outcome.answer && (
                <AnswerBlocks answer={t.outcome.answer} prescriber={prescriber} focusRef={t.id === focusTurn ? answerRef : undefined} />
              )}
              {t.outcome?.kind === 'ok' && 'statements' in t.outcome.answer && (
                <CopilotAnswer
                  answer={t.outcome.answer}
                  prescriber={prescriber}
                  encounterId={t.encounterId}
                  onOpen={(src) => open(t.patientId, src)}
                  focusRef={t.id === focusTurn ? answerRef : undefined}
                />
              )}
            </li>
          ))}
        </ol>
        </div>
        {turns.length > 0 && (
          <button
            type="button"
            onClick={() => setTurns([])}
            className="mt-[12px] inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[8px] text-[13px] font-medium text-sh-ai transition-colors duration-150 hover:bg-sh-hover"
          >
            <Icon icon={RotateCcw} size={13} />
            New question
          </button>
        )}
      </div>
      {/* The question box is the shared VoiceField (its mic follows the D126 dictation flag); Enter asks, Shift+Enter is a new line. */}
      <form
        onSubmit={submit}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && (e.target as HTMLElement).tagName === 'TEXTAREA') {
            e.preventDefault()
            ask(text)
          }
        }}
        className="flex items-end gap-[6px] px-[14px] pb-[14px] pt-[6px]"
      >
        <VoiceField
          id="assistant-question"
          label="Ask the assistant"
          rows={2}
          tidy={false}
          // D126: the mic follows the dictation flag (demo and development only, until Q37), stops when focus leaves, and types at the cursor.
          mic="flag"
          value={text}
          onChange={(v) => setText(v)}
          placeholder={turns.length > 0 ? 'Ask a follow-up…' : dashboard ? 'Ask about your patients…' : 'Ask about this chart…'}
          typedPlaceholder={turns.length > 0 ? 'Ask a follow-up…' : dashboard ? 'Ask about your patients…' : 'Ask about this chart…'}
          className="min-w-0 flex-1"
          boxClassName="min-h-[64px] resize-none"
        />
        <RoundButton icon={ArrowUp} label="Ask" variant="primary" size={44} iconSize={16} strokeWidth={2.2} type="submit" disabled={text.trim().length < 3} className="mb-[2px] shrink-0" />
      </form>
    </>
  )
}
