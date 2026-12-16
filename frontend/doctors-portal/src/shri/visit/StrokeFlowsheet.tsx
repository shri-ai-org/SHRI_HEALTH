/**
 * W8: the stroke flowsheet panel for the visit workspace's right rail (#85, 7758807707). Part F1:
 * the next-check timer, setting or stopping the checks (MD and APP), and quick entry with a live
 * total and a review step before anything is saved (#85, 7759991689). Part F2 adds the trend and the history with corrections. Not mounted yet: the visit page
 * mounts it in its rail (wiring B2), behind VITE_FEATURE_VISIT_WORKSPACE.
 */
import { Activity, ClipboardCheck, Timer } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'

import { FlowsheetNotTestable, NeuroCheckInterval, type FlowsheetKind } from '../../../../src/api/generated/model'
import {
  FLOWSHEET_DEFINITIONS,
  currentFlowsheetAccess,
  nextCheck,
  saveAssessment,
  setCheckInterval,
  stopChecks,
  totalLabel,
  totalOf,
  useNeuroChecks,
  type Answer,
  type FlowsheetAccess,
  type FlowsheetDefinition,
  type TimerTone,
} from '../../../shri-health/strokeFlowsheet'
import { visitWorkspaceOn } from '../../../shri-health/visitWorkspace'
import { cn } from '../lib/cn'
import { EmptyState } from '../ui/EmptyState'
import { Card, Icon, Pill } from '../ui/primitives'

const TONE: Record<TimerTone, string> = {
  neu: 'bg-sh-inner text-sh-text-2',
  norm: 'bg-sh-norm-bg text-sh-norm-fg',
  warn: 'bg-sh-warn-bg text-sh-warn-fg',
  crit: 'bg-sh-crit-bg text-sh-crit-fg',
}

export interface StrokeFlowsheetProps {
  encounterId: string
  /** The item lists; empty until their source is confirmed (#85). */
  definitions?: FlowsheetDefinition[]
  access?: FlowsheetAccess
}

export function StrokeFlowsheet({ encounterId, definitions = FLOWSHEET_DEFINITIONS, access = currentFlowsheetAccess() }: StrokeFlowsheetProps) {
  const [kind, setKind] = useState<FlowsheetKind>(definitions[0]!.kind)
  if (!visitWorkspaceOn()) return null
  const def = definitions.find((d) => d.kind === kind) ?? definitions[0]!
  return (
    <Card title="Stroke flowsheet" headerClassName="mb-[4px]" className="w-full gap-[18px]">
      <PanelSection title="Checks">
        <NextCheck encounterId={encounterId} access={access} />
      </PanelSection>
      <PanelSection title="Record a check" divided>
        <div role="group" aria-label="Score" className="grid auto-cols-fr grid-flow-col gap-[8px]">
          {definitions.map((d) => (
            <Pill key={d.kind} variant={d.kind === kind ? 'primary' : 'control'} size="md" className="justify-center" aria-pressed={d.kind === kind} onClick={() => setKind(d.kind)}>
              {d.title}
            </Pill>
          ))}
        </div>
        {/* A fresh form per score, so one score's taps never carry into the other. */}
        <QuickEntry key={def.kind} encounterId={encounterId} def={def} access={access} />
      </PanelSection>
    </Card>
  )
}

/** One section of the panel: the record cards' small section heading, then a thin divider between sections. */
function PanelSection({ title, divided = false, children }: { title: string; divided?: boolean; children: ReactNode }) {
  return (
    <section aria-label={title} className={cn('flex flex-col gap-[12px]', divided && 'border-t border-sh-line pt-[18px]')}>
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">{title}</h3>
      {children}
    </section>
  )
}

/** One control height for every select and text box: the medium pill's (34 px). */
const FIELD = 'h-[34px] rounded-full bg-sh-control px-[14px] text-[13px] text-sh-text'

/** The next check, counted down on the server's clock; MD and APP set or stop the interval here. */
function NextCheck({ encounterId, access }: { encounterId: string; access: FlowsheetAccess }) {
  const checks = useNeuroChecks(encounterId)
  const [now, setNow] = useState(() => Date.now())
  const [interval, setIntervalChoice] = useState<NeuroCheckInterval>(checks.intervalMinutes ?? 15)
  const [stopping, setStopping] = useState(false)
  const [reason, setReason] = useState('')
  const [message, setMessage] = useState<string>()
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(t)
  }, [])
  const line = nextCheck(checks, now)
  const running = checks.status !== 'not-ordered' && checks.status !== 'stopped'

  async function act(run: () => Promise<{ ok: boolean; message?: string }>) {
    setBusy(true)
    const res = await run()
    setBusy(false)
    setMessage(res.ok ? undefined : res.message)
    if (res.ok) {
      setStopping(false)
      setReason('')
    }
  }

  return (
    <div className="flex flex-col gap-[12px]">
      <p role="status" className={cn('flex items-center gap-[8px] rounded-[14px] px-[14px] py-[10px] text-[14px]', TONE[line.tone])}>
        <Icon icon={Timer} size={16} />
        {line.text}
        {running && checks.intervalMinutes && <span className="ml-auto text-[12px] font-normal">Every {checks.intervalMinutes} min</span>}
      </p>
      {access.order && (
        // The card is 320 px wide in the Assist column: the interval box takes the row, the two actions share the next.
        <div className="grid grid-cols-2 gap-[8px]">
          <label className="col-span-2 flex flex-col gap-[4px] text-[12px] text-sh-text-3">
            Check every
            <select value={interval} onChange={(e) => setIntervalChoice(Number(e.target.value) as NeuroCheckInterval)} className={cn(FIELD, 'w-full')}>
              {Object.values(NeuroCheckInterval).map((m) => (
                <option key={m} value={m}>
                  {m} min
                </option>
              ))}
            </select>
          </label>
          <Pill variant="control" size="md" className={cn('justify-center', !(running && !stopping) && 'col-span-2')} disabled={busy} onClick={() => act(() => setCheckInterval(encounterId, interval))}>
            {running ? 'Change interval' : 'Start checks'}
          </Pill>
          {running && !stopping && (
            <Pill variant="control" size="md" className="justify-center" disabled={busy} onClick={() => setStopping(true)}>
              Stop checks
            </Pill>
          )}
        </div>
      )}
      {access.order && stopping && (
        <div className="grid grid-cols-2 gap-[8px]">
          <label className="col-span-2 flex flex-col gap-[4px] text-[12px] text-sh-text-3">
            Reason for stopping
            <input value={reason} onChange={(e) => setReason(e.target.value)} className={cn(FIELD, 'w-full')} />
          </label>
          <Pill variant="primary" size="md" className="justify-center" disabled={busy || reason.trim() === ''} onClick={() => act(() => stopChecks(encounterId, reason.trim()))}>
            Stop
          </Pill>
          <Pill variant="control" size="md" className="justify-center" onClick={() => setStopping(false)}>
            Cancel
          </Pill>
        </div>
      )}
      {message && (
        <p role="alert" className="text-[13px] text-sh-crit-fg">
          {message}
        </p>
      )}
    </div>
  )
}

/** "eyes-swollen-shut" → "Eyes swollen shut": the contract's reason, in words. */
const reasonLabel = (r: string) => r.charAt(0).toUpperCase() + r.slice(1).replace(/-/g, ' ')

/** Tap a score per item; the total updates as you go. Saved all at once, never part of it. */
function QuickEntry({ encounterId, def, access }: { encounterId: string; def: FlowsheetDefinition; access: FlowsheetAccess }) {
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [message, setMessage] = useState<{ tone: 'ok' | 'err'; text: string }>()
  const [busy, setBusy] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  /** Items marked "Not testable" whose reason isn't chosen yet: not an answer until it is. */
  const [untestable, setUntestable] = useState<Record<string, boolean>>({})
  if (def.items.length === 0)
    return <EmptyState compact icon={ClipboardCheck} why={`The ${def.title} item list is waiting for clinical confirmation. Nothing can be scored here yet.`} />
  if (!access.enter) return <p className="text-[13px] text-sh-text-2">Your role can view the checks but not record them.</p>
  const t = totalOf(def, answers)

  async function save() {
    setBusy(true)
    const res = await saveAssessment(encounterId, def, answers)
    setBusy(false)
    if (res.ok) {
      setAnswers({})
      setUntestable({})
      setReviewing(false)
      setMessage({ tone: 'ok', text: `${def.title} saved: ${totalLabel(t)}.` })
    } else setMessage({ tone: 'err', text: res.message })
  }

  // Every entry is reviewed before it's saved: each item's score and the total, then Confirm and save or Go back.
  if (reviewing)
    return (
      <section aria-label={`Review ${def.title}`} className="flex flex-col gap-[12px] rounded-[14px] bg-sh-inner px-[14px] py-[12px]">
        <h3 className="text-[14px] font-semibold text-sh-text">Check before saving</h3>
        <dl className="flex flex-col gap-[4px] text-[14px]">
          {def.items.map((item) => {
            const a = answers[item.code]!
            return (
              <div key={item.code} className="flex justify-between gap-[12px]">
                <dt className="text-sh-text-2">{item.label}</dt>
                <dd className="tabular-nums text-sh-text">{'value' in a ? a.value : `Not testable (${reasonLabel(a.notTestable).toLowerCase()})`}</dd>
              </div>
            )
          })}
          <div className="mt-[4px] flex justify-between gap-[12px] border-t border-sh-line pt-[6px]">
            <dt className="font-semibold text-sh-text">Total</dt>
            <dd className="font-semibold tabular-nums text-sh-text">{totalLabel(t)}</dd>
          </div>
        </dl>
        <div className="flex flex-wrap gap-[8px]">
          <Pill variant="primary" size="md" disabled={busy} onClick={save}>
            Confirm and save
          </Pill>
          <Pill variant="control" size="md" disabled={busy} onClick={() => setReviewing(false)}>
            Go back
          </Pill>
        </div>
        {message?.tone === 'err' && (
          <p role="alert" className="text-[13px] text-sh-crit-fg">
            {message.text}
          </p>
        )}
      </section>
    )

  return (
    <div className="flex flex-col gap-[12px]">
      {def.items.map((item) => {
        const a = answers[item.code]
        return (
          <fieldset key={item.code}>
            <legend className="mb-[6px] text-[14px] text-sh-text">{item.label}</legend>
            {/* Equal cells across the row; "Not testable" takes the last two, so its words fit at 320 px. */}
            <div className="grid gap-[6px]" style={{ gridTemplateColumns: `repeat(${item.options.length + (item.notTestable ? 2 : 0)}, minmax(0, 1fr))` }}>
              {item.options.map((o) => {
                const on = a !== undefined && 'value' in a && a.value === o.value
                return (
                  <Pill
                    key={o.value}
                    variant={on ? 'primary' : 'control'}
                    size="md"
                    aria-pressed={on}
                    title={o.label}
                    className="min-w-0 justify-center px-0 tabular-nums"
                    onClick={() => {
                      setUntestable((x) => ({ ...x, [item.code]: false }))
                      setAnswers((x) => ({ ...x, [item.code]: { value: o.value } }))
                    }}
                  >
                    {o.value}
                    <span className="sr-only">: {o.label}</span>
                  </Pill>
                )
              })}
              {item.notTestable && (
                <Pill
                  className="col-span-2 min-w-0 justify-center px-[8px]"
                  variant={(untestable[item.code] || (a !== undefined && 'notTestable' in a)) ? 'primary' : 'control'}
                  size="md"
                  aria-pressed={(untestable[item.code] || (a !== undefined && 'notTestable' in a))}
                  aria-label={`${item.label}: not testable`}
                  onClick={() => {
                    const on = !(untestable[item.code] || (a !== undefined && 'notTestable' in a))
                    setUntestable((x) => ({ ...x, [item.code]: on }))
                    // Turning it on clears the score; the reason makes it an answer.
                    setAnswers((x) => {
                      const next = { ...x }
                      delete next[item.code]
                      return next
                    })
                  }}
                >
                  Not testable
                </Pill>
              )}
              {item.notTestable && (untestable[item.code] || (a !== undefined && 'notTestable' in a)) && (
                <select
                  aria-label={`${item.label}: reason not testable`}
                  value={a !== undefined && 'notTestable' in a ? a.notTestable : ''}
                  onChange={(e) =>
                    setAnswers((x) => {
                      const next = { ...x }
                      if (e.target.value) next[item.code] = { notTestable: e.target.value as FlowsheetNotTestable }
                      else delete next[item.code]
                      return next
                    })
                  }
                  className={cn(FIELD, 'w-full')}
                  style={{ gridColumn: '1 / -1' }}
                >
                  <option value="">Reason…</option>
                  {Object.values(FlowsheetNotTestable).map((r) => (
                    <option key={r} value={r}>
                      {reasonLabel(r)}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </fieldset>
        )
      })}
      <div className="flex flex-wrap items-center gap-[12px] rounded-[14px] bg-sh-inner px-[14px] py-[10px]">
        <Icon icon={Activity} size={16} />
        <span className="flex flex-col text-[14px] text-sh-text" aria-live="polite">
          <span>
            Total <strong className="font-semibold tabular-nums">{totalLabel(t)}</strong>
          </span>
          {!t.allAnswered && <span className="text-[12px] text-sh-text-3">{def.items.filter((i) => !answers[i.code]).length} to score</span>}
        </span>
        <Pill
          variant="primary"
          size="md"
          className="ml-auto"
          disabled={!t.allAnswered}
          onClick={() => {
            setMessage(undefined)
            setReviewing(true)
          }}
        >
          Review {def.title}
        </Pill>
      </div>
      {message && (
        <p role={message.tone === 'err' ? 'alert' : 'status'} className={cn('text-[13px]', message.tone === 'err' ? 'text-sh-crit-fg' : 'text-sh-text-2')}>
          {message.text}
        </p>
      )}
    </div>
  )
}
