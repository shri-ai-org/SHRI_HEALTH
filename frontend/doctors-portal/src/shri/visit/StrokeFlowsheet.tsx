/**
 * W8: the stroke flowsheet panel for the visit workspace's right rail (#85, 7758807707). Part F1:
 * the next-check timer, setting or stopping the checks (MD and APP), and quick entry with a live
 * total and a review step before anything is saved (#85, 7759991689). Part F2 adds the trend and the history with corrections. Not mounted yet: the visit page
 * mounts it in its rail (wiring B2), behind VITE_FEATURE_VISIT_WORKSPACE.
 */
import { ClipboardCheck, Sparkles, Timer, TriangleAlert } from 'lucide-react'
import { Component, useEffect, useRef, useState, type ReactNode } from 'react'

import { FlowsheetNotTestable, NeuroCheckInterval, type FlowsheetEntry, type FlowsheetKind, type FlowsheetSummary, type FlowsheetWarning } from '../../../../src/api/generated/model'
import {
  FLOWSHEET_DEFINITIONS,
  TREND_RANGES,
  acknowledgeWarning,
  activeWarnings,
  askForSummary,
  currentFlowsheetAccess,
  nextCheck,
  refreshFlowsheet,
  saveAssessment,
  setCheckInterval,
  stopChecks,
  totalLabel,
  totalOf,
  trendPoints,
  useFlowsheetEntries,
  useNeuroChecks,
  verifyEntry,
  watchFlowsheet,
  type Answer,
  type FlowsheetAccess,
  type FlowsheetDefinition,
  type TimerTone,
  type TrendRange,
  refreshNeuroChecks,
} from '../../../shri-health/strokeFlowsheet'
import { clinicDate, formatClinicDateTime, formatTime as clinicTime } from '../../../shri-health/format'
import { ApiError, newIdempotencyKey } from '../../../../src/api/client'
import { itemName, reasonLabel } from '../../../../src/features/flowsheet/scoring'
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
  patientId: string
  encounterId: string
  /** The item lists; the contract's (#670) unless a test gives its own. */
  definitions?: FlowsheetDefinition[]
  access?: FlowsheetAccess
}

export function StrokeFlowsheet({ patientId, encounterId, definitions = FLOWSHEET_DEFINITIONS, access = currentFlowsheetAccess() }: StrokeFlowsheetProps) {
  const [kind, setKind] = useState<FlowsheetKind>(definitions[0]!.kind)
  // Live: anyone's save, verification or correction reads the panel again (15 s fallback while the stream is down).
  const [, setTick] = useState(0)
  useEffect(() => watchFlowsheet(encounterId, patientId, () => setTick((t) => t + 1)), [encounterId, patientId])
  if (!visitWorkspaceOn()) return null
  const def = definitions.find((d) => d.kind === kind) ?? definitions[0]!
  return (
    // No fixed width: it fills its column (320 px in the Assist column today). `@container` lets the rows
    // respond to the card's own width, not the window's.
    <Card title="Stroke flowsheet" headerClassName="mb-0" className="@container h-full w-full gap-[20px] p-[20px]">
      {/* One column up to 700 px; from 700 px, Checks and Trend on the left (40%), Record a check and History on the right (60%). */}
      <PanelBoundary patientId={patientId} encounterId={encounterId}>
      <div className="grid grid-cols-1 gap-[20px] @min-[700px]:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="flex min-w-0 flex-col gap-[20px]">
          <PanelSection title="Checks">
            <NextCheck encounterId={encounterId} access={access} />
          </PanelSection>
          <PanelSection title="Trend" divided="always">
            <Trend patientId={patientId} encounterId={encounterId} definitions={definitions} />
          </PanelSection>
          {access.summary && <AiSummary encounterId={encounterId} />}
        </div>
        <div className="flex min-w-0 flex-col gap-[20px]">
        <PanelSection title="Record a check" divided="narrow">
          <div role="group" aria-label="Score" className="grid grid-cols-2 gap-[8px]">
            {definitions.map((d) => (
              <Pill key={d.kind} variant={d.kind === kind ? 'primary' : 'control'} size="md" className="max-[1023px]:min-h-[44px] justify-center" aria-pressed={d.kind === kind} onClick={() => setKind(d.kind)}>
                {d.title}
              </Pill>
            ))}
          </div>
          {/* A fresh form per score, so one score's taps never carry into the other. */}
          <QuickEntry key={def.kind} patientId={patientId} encounterId={encounterId} def={def} access={access} />
        </PanelSection>
        <PanelSection title={`${def.title} history`} divided="always">
          <EntryHistory key={def.kind} patientId={patientId} encounterId={encounterId} def={def} access={access} />
        </PanelSection>
        </div>
      </div>
      </PanelBoundary>
    </Card>
  )
}

/**
 * One section of the panel: the record cards' small section heading, then a thin divider between
 * sections ("narrow": only in one column, where a section follows another). Each section is its own container, so its rows respond to its own
 * width: the 400 px switches inside behave the same in one column or two.
 */
function PanelSection({ title, divided, children }: { title: string; divided?: 'narrow' | 'always'; children: ReactNode }) {
  return (
    <section aria-label={title} className={cn('@container flex min-w-0 flex-col gap-[12px]', divided && 'border-t border-sh-line pt-[20px]', divided === 'narrow' && '@min-[700px]:border-t-0 @min-[700px]:pt-0')}>
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">{title}</h3>
      {children}
    </section>
  )
}

/** One control height for every select and text box: the medium pill's (34 px). */
const FIELD = 'h-[34px] max-[1023px]:h-[44px] rounded-full bg-sh-control px-[14px] text-[13px] text-sh-text'

/** The next check, counted down on the server's clock; MD and APP set or stop the interval here. */
function NextCheck({ encounterId, access }: { encounterId: string; access: FlowsheetAccess }) {
  const checks = useNeuroChecks(encounterId)
  const [now, setNow] = useState(() => Date.now())
  const [interval, setIntervalChoice] = useState<NeuroCheckInterval>(checks.intervalMinutes ?? 30)
  const [stopping, setStopping] = useState(false)
  const [reason, setReason] = useState('')
  const [message, setMessage] = useState<string>()
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(t)
  }, [])
  const line = nextCheck(checks, now)
  // Under 400 px the line drops its first word so it never wraps or cuts off: "Due in 12 min", "Due 4 min ago", "Overdue by 14 min".
  const short = /^(Next check due|Check due|Check overdue)/.test(line.text)
    ? line.text.replace(/^Next check due/, 'Due').replace(/^Check due/, 'Due').replace(/^Check overdue/, 'Overdue')
    : undefined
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
      {/* One line at any width; neither part wraps. */}
      <p role="status" className={cn('flex items-center gap-[8px] whitespace-nowrap rounded-[14px] px-[12px] py-[10px] text-[14px]', TONE[line.tone])}>
        <Icon icon={Timer} size={16} className="shrink-0" />
        <span className="min-w-0 truncate">
          {short ? (
            <>
              <span className="@min-[400px]:hidden">{short}</span>
              <span className="hidden @min-[400px]:inline">{line.text}</span>
            </>
          ) : (
            line.text
          )}
        </span>
        {running && checks.intervalMinutes && <span className="ml-auto shrink-0 text-[12px]">Every {checks.intervalMinutes} min</span>}
      </p>
      <Warnings encounterId={encounterId} warnings={checks.warnings} mayAcknowledge={!!access.acknowledge} />
      {access.order && (
        // One row of equal cells from 400 px; stacked below that (the 320 px Assist column).
        <div className="grid grid-cols-1 gap-[8px] @min-[400px]:grid-cols-3">
          <label className="min-w-0">
            <span className="sr-only">Check every</span>
            <select value={interval} onChange={(e) => setIntervalChoice(Number(e.target.value) as NeuroCheckInterval)} className={cn(FIELD, 'w-full')}>
              {Object.values(NeuroCheckInterval).map((m) => (
                <option key={m} value={m}>
                  Every {m} min
                </option>
              ))}
            </select>
          </label>
          <Pill
            variant="control"
            size="md"
            className={cn('max-[1023px]:min-h-[44px] min-w-0 justify-center whitespace-nowrap px-[10px]', !(running && !stopping) && '@min-[400px]:col-span-2')}
            disabled={busy}
            onClick={() => act(() => setCheckInterval(encounterId, interval))}
          >
            {running ? 'Change interval' : 'Start checks'}
          </Pill>
          {running && !stopping && (
            <Pill variant="control" size="md" className="max-[1023px]:min-h-[44px] min-w-0 justify-center whitespace-nowrap px-[10px]" disabled={busy} onClick={() => setStopping(true)}>
              Stop checks
            </Pill>
          )}
        </div>
      )}
      {access.order && stopping && (
        <div className="grid grid-cols-2 gap-[8px] @min-[400px]:grid-cols-[minmax(0,1fr)_auto_auto]">
          <label className="col-span-2 min-w-0 @min-[400px]:col-span-1">
            <span className="sr-only">Reason for stopping</span>
            <input value={reason} placeholder="Reason for stopping" onChange={(e) => setReason(e.target.value)} className={cn(FIELD, 'w-full')} />
          </label>
          <Pill variant="primary" size="md" className="max-[1023px]:min-h-[44px] justify-center" disabled={busy || reason.trim() === ''} onClick={() => act(() => stopChecks(encounterId, reason.trim()))}>
            Stop
          </Pill>
          <Pill variant="control" size="md" className="max-[1023px]:min-h-[44px] justify-center" onClick={() => setStopping(false)}>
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



/** Tap a score per item; the total updates as you go. Saved all at once, never part of it. */
function QuickEntry({ patientId, encounterId, def, access }: { patientId: string; encounterId: string; def: FlowsheetDefinition; access: FlowsheetAccess }) {
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [message, setMessage] = useState<{ tone: 'ok' | 'err'; text: string }>()
  const [busy, setBusy] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  // One review, one request: its Idempotency-Key and its effectiveAt (on the server's clock) are fixed
  // when the review opens, so a retry after a lost answer sends exactly the same request (#674, 7766173189).
  const checks = useNeuroChecks(encounterId)
  const key = useRef(newIdempotencyKey())
  const at = useRef(new Date())
  /** Items marked "Not testable" whose reason isn't chosen yet: not an answer until it is. */
  const [untestable, setUntestable] = useState<Record<string, boolean>>({})
  if (def.items.length === 0)
    return <EmptyState compact icon={ClipboardCheck} why={`The ${def.title} item list is waiting for clinical confirmation. Nothing can be scored here yet.`} />
  if (!access.enter) return <p className="text-[13px] text-sh-text-2">Your role can view the checks but not record them.</p>
  const t = totalOf(def, answers)
  const notTestableOn = (code: string) => untestable[code] || (answers[code] !== undefined && 'notTestable' in answers[code]!)

  async function save() {
    setBusy(true)
    const res = await saveAssessment(encounterId, def, answers, at.current, key.current)
    setBusy(false)
    if (res.ok) refreshFlowsheet(patientId)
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
                <dt className="text-sh-text-2">{itemName(item.label)}</dt>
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
          <Pill variant="primary" size="md" className="max-[1023px]:min-h-[44px]" disabled={busy} onClick={save}>
            Confirm and save
          </Pill>
          <Pill variant="control" size="md" className="max-[1023px]:min-h-[44px]" disabled={busy} onClick={() => setReviewing(false)}>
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
          <fieldset key={item.code} aria-label={itemName(item.label)}>
            {/* The item's name on the left and "Not testable" on the right, on one line; 8 px to the scores. */}
            <legend className="mb-[8px] flex w-full items-center justify-between gap-[8px]">
              <span className="min-w-0 text-[14px] text-sh-text">{itemName(item.label)}</span>
              {item.notTestable && (
                <Pill
                  className="shrink-0 whitespace-nowrap max-[1023px]:min-h-[44px]"
                  variant={notTestableOn(item.code) ? 'primary' : 'control'}
                  size="sm"
                  aria-pressed={notTestableOn(item.code)}
                  aria-label={`${itemName(item.label)}: not testable`}
                  onClick={() => {
                    setUntestable((x) => ({ ...x, [item.code]: !notTestableOn(item.code) }))
                    // Turning it on or off clears the score; the reason makes it an answer.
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
            </legend>
            <div className="flex flex-col gap-[8px]">
              {/* The scores: equal cells across the full width, whatever the card's width. */}
              <div className="grid gap-[8px]" style={{ gridTemplateColumns: `repeat(${item.options.length}, minmax(0, 1fr))` }}>
                {item.options.map((o) => {
                  const on = a !== undefined && 'value' in a && a.value === o.value
                  return (
                    <Pill
                      key={o.value}
                      variant={on ? 'primary' : 'control'}
                      size="md"
                      aria-pressed={on}
                      title={o.label}
                      className="max-[1023px]:min-h-[44px] min-w-0 justify-center px-0 tabular-nums"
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
              </div>
              {item.notTestable && notTestableOn(item.code) && (
                <select
                  aria-label={`${itemName(item.label)}: reason not testable`}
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
      {/* Total and what's left on the left, Review on the right. */}
      <div className="flex items-center justify-between gap-[12px] rounded-[14px] bg-sh-inner px-[12px] py-[10px]">
        <span className="flex min-w-0 flex-col text-[14px] text-sh-text" aria-live="polite">
          <span>
            Total <strong className="font-semibold tabular-nums">{totalLabel(t)}</strong>
          </span>
          {!t.allAnswered && <span className="text-[12px] text-sh-text-3">{def.items.filter((i) => !answers[i.code]).length} to score</span>}
        </span>
        <Pill
          variant="primary"
          size="md"
          className="max-[1023px]:min-h-[44px] shrink-0 whitespace-nowrap"
          aria-label={`Review ${def.title}`}
          disabled={!t.allAnswered}
          onClick={() => {
            setMessage(undefined)
            key.current = newIdempotencyKey()
            at.current = new Date(Date.now() + checks.skewMs)
            setReviewing(true)
          }}
        >
          {/* "Review" alone under 400 px, so the total keeps its line. */}
          <span className="@min-[400px]:hidden">Review</span>
          <span className="hidden @min-[400px]:inline">Review {def.title}</span>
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

/** A label for a trend or history time, on the clinic's clock, never the year: the time over 6 hours, the day and time otherwise. */
const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__
function trendTime(at: number, range: TrendRange): string {
  const iso = new Date(at).toISOString()
  if (range === '6h') return clinicTime(iso)
  const day = new Intl.DateTimeFormat(REAL_API ? 'en-US' : 'en-GB', { month: 'short', day: 'numeric' }).format(clinicDate(iso))
  return REAL_API ? `${day}, ${clinicTime(iso)}` : `${day} ${clinicTime(iso)}`
}

/**
 * Deterioration warnings, from the server's fixed rules only: red, with both values and their
 * times, until the server sends `acknowledgedAt` or `withdrawnAt`. The limits are never held here.
 */
function Warnings({ encounterId, warnings, mayAcknowledge }: { encounterId: string; warnings: FlowsheetWarning[]; mayAcknowledge: boolean }) {
  const red = activeWarnings(warnings)
  const [busy, setBusy] = useState<string>()
  const [message, setMessage] = useState<string>()
  if (red.length === 0) return null
  return (
    <ul aria-label="Warnings" className="flex flex-col gap-[8px]">
      {red.map((w) => (
        <li key={w.id} className="flex items-start gap-[8px] rounded-[14px] bg-sh-crit-bg px-[12px] py-[10px] text-[14px] text-sh-crit-fg">
          <Icon icon={TriangleAlert} size={16} className="mt-[2px] shrink-0" />
          <span className="min-w-0">
            <strong className="font-semibold">
              {w.rule === 'nihss-rise' ? `NIHSS up ${Math.abs(w.change)}` : `GCS down ${Math.abs(w.change)}`} from the visit’s best
            </strong>
            <span className="block text-[13px]">
              Best {w.best.total} at {clinicTime(w.best.effectiveAt)} · latest {w.latest.total} at {clinicTime(w.latest.effectiveAt)}
              {w.latest.verification === 'pending' && ' (pending)'}
            </span>
          </span>
          {mayAcknowledge && (
            <Pill
              variant="control"
              size="sm"
              className="max-[1023px]:min-h-[44px] ml-auto shrink-0 whitespace-nowrap"
              disabled={busy === w.id}
              onClick={async () => {
                setBusy(w.id)
                const res = await acknowledgeWarning(encounterId, w.id)
                setBusy(undefined)
                setMessage(res.ok ? undefined : res.message)
              }}
            >
              Acknowledge
            </Pill>
          )}
        </li>
      ))}
      {message && (
        <li role="alert" className="text-[13px] text-sh-crit-fg">
          {message}
        </li>
      )}
    </ul>
  )
}

/** The trend of both totals: the last 6 hours by default, 24 hours, or all. */
function Trend({ patientId, encounterId, definitions }: { patientId: string; encounterId: string; definitions: FlowsheetDefinition[] }) {
  const [range, setRange] = useState<TrendRange>('6h')
  const { skewMs } = useNeuroChecks(encounterId)
  return (
    <div className="flex flex-col gap-[12px]">
      <div role="group" aria-label="Trend range" className="grid grid-cols-3 gap-[8px]">
        {TREND_RANGES.map((r) => (
          <Pill key={r.range} variant={r.range === range ? 'primary' : 'control'} size="md" className="max-[1023px]:min-h-[44px] justify-center" aria-pressed={r.range === range} onClick={() => setRange(r.range)}>
            {r.label}
          </Pill>
        ))}
      </div>
      {definitions.map((d) => (
        <TrendLine key={d.kind} patientId={patientId} kind={d.kind} title={d.title} range={range} skewMs={skewMs} />
      ))}
    </div>
  )
}

const RANGE_WORDS: Record<TrendRange, string> = { '6h': 'in the last 6 hours', '24h': 'in the last 24 hours', all: 'yet' }

/** One score's totals as a quiet line. A pending entry (an MA's, not yet verified) is a hollow point. */
function TrendLine({ patientId, kind, title, range, skewMs }: { patientId: string; kind: FlowsheetKind; title: string; range: TrendRange; skewMs: number }) {
  const points = trendPoints(useFlowsheetEntries(patientId, kind, range, skewMs))
  if (points.length === 0) return <p className="rounded-[12px] bg-sh-inner px-[12px] py-[10px] text-[13px] text-sh-text-2">No {title} checks {RANGE_WORDS[range]}.</p>
  const W = 300
  const H = 56
  const P = 6
  const first = points[0]!
  const latest = points[points.length - 1]!
  const before = points.length > 1 ? points[points.length - 2]! : undefined
  const single = points.length === 1
  const span = Math.max(1, latest.at - first.at)
  const low = Math.min(...points.map((p) => p.total))
  const high = Math.max(...points.map((p) => p.total))
  const x = (at: number) => (single ? W / 2 : P + ((at - first.at) / span) * (W - 2 * P))
  const y = (total: number) => (high === low ? H / 2 : H - P - ((total - low) / (high - low)) * (H - 2 * P))
  // The change since the reading before, unless the server says the two can't be compared.
  const change = !before ? undefined : !latest.comparable ? 'not comparable (different items tested)' : `${latest.total - before.total >= 0 ? '+' : '−'}${Math.abs(latest.total - before.total)} since the last check`
  return (
    <figure className="rounded-[12px] bg-sh-inner px-[12px] py-[8px]">
      <figcaption className="flex items-baseline justify-between gap-[8px] text-[13px] text-sh-text">
        <span>{title}</span>
        <span className="text-[12px] text-sh-text-2">
          Latest <strong className="font-semibold tabular-nums text-sh-text">{latest.total}</strong>
          {latest.pending && ' · pending'}
        </span>
      </figcaption>
      <div className="mt-[4px] flex gap-[6px]">
        <div aria-hidden="true" className="flex w-[18px] flex-col justify-between text-right text-[10px] tabular-nums text-sh-text-3">
          <span>{high}</span>
          {high !== low && <span>{low}</span>}
        </div>
        <div className="relative min-w-0 flex-1">
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[56px] w-full overflow-visible" role="img" aria-label={`${title} trend: ${points.length} ${points.length === 1 ? 'check' : 'checks'}, from ${first.total} to ${latest.total}${points.some((p) => p.pending) ? `, ${points.filter((p) => p.pending).length} pending` : ''}`}>
            {!single && <polyline points={points.map((p) => `${x(p.at)},${y(p.total)}`).join(' ')} fill="none" stroke="currentColor" strokeWidth={1.5} vectorEffect="non-scaling-stroke" className="text-sh-primary" />}
            {points.map((p) => (
              <circle key={p.at} cx={x(p.at)} cy={y(p.total)} r={3} strokeWidth={1.5} vectorEffect="non-scaling-stroke" data-pending={p.pending || undefined} className={cn('stroke-sh-primary', p.pending ? 'fill-sh-card' : 'fill-sh-primary')} />
            ))}
          </svg>
          {single && (
            <span className="absolute left-[calc(50%+10px)] top-1/2 -translate-y-1/2 whitespace-nowrap text-[11px] tabular-nums text-sh-text-3">
              <span className="font-semibold text-sh-text-2">{first.total}</span> · {trendTime(first.at, range)}
            </span>
          )}
        </div>
      </div>
      {!single && (
        <p aria-hidden="true" className="mt-[2px] flex justify-between pl-[24px] text-[11px] text-sh-text-3">
          <span>{trendTime(first.at, range)}</span>
          <span>{trendTime(latest.at, range)}</span>
        </p>
      )}
      {change && <p className="mt-[4px] text-[12px] text-sh-text-2">{change}</p>}
    </figure>
  )
}

/** One entry's total in words: "10, 1 not testable". */
const entryTotal = (e: FlowsheetEntry) => totalLabel({ total: e.total, notTestable: e.items.filter((i) => i.notTestable).length })

/** Every entry of this score, newest first: corrections and their versions, and who verified what. RN, MD and APP verify an MA's entry here. */
function EntryHistory({ patientId, encounterId, def, access }: { patientId: string; encounterId: string; def: FlowsheetDefinition; access: FlowsheetAccess }) {
  const { skewMs } = useNeuroChecks(encounterId)
  const entries = useFlowsheetEntries(patientId, def.kind, 'all', skewMs, true)
  const [busy, setBusy] = useState<string>()
  const [message, setMessage] = useState<string>()
  if (entries.length === 0) return <p className="text-[13px] text-sh-text-2">No {def.title} entries yet.</p>
  return (
    <div className="flex flex-col gap-[8px]">
      <ul className="flex flex-col gap-[8px]">
        {entries.map((e) => {
          const replaced = e.status === 'entered-in-error' || e.correctedByEntryId !== undefined
          const pending = e.verification === 'pending' && !replaced
          return (
            <li key={e.id} className="flex flex-col gap-[4px] rounded-[12px] bg-sh-inner px-[12px] py-[10px]">
              <div className="flex items-center justify-between gap-[8px] text-[14px]">
                <span className={cn('font-semibold tabular-nums', replaced ? 'text-sh-text-3 line-through' : 'text-sh-text')}>{entryTotal(e)}</span>
                {pending && access.verify && (
                  <Pill variant="control" size="sm" className="shrink-0 whitespace-nowrap max-[1023px]:min-h-[44px]" disabled={busy === e.id} aria-label={`Verify the ${def.title} of ${formatClinicDateTime(e.effectiveAt)}`}
                    onClick={async () => {
                      setBusy(e.id)
                      const res = await verifyEntry(patientId, encounterId, e)
                      setBusy(undefined)
                      setMessage(res.ok ? undefined : res.message)
                    }}
                  >
                    Verify
                  </Pill>
                )}
              </div>
              <p className="text-[12px] text-sh-text-2">
                {formatClinicDateTime(e.effectiveAt)} · {e.recordedBy.displayName}
                {e.correctsEntryId && ' · Correction of an earlier entry'}
              </p>
              <p className="text-[12px] text-sh-text-2">
                {e.correctedByEntryId ? 'Corrected' : e.status === 'entered-in-error' ? 'Entered in error' : pending ? 'Pending verification' : e.verifiedBy ? `Verified by ${e.verifiedBy.displayName}${e.verifiedAt ? ` · ${formatClinicDateTime(e.verifiedAt)}` : ''}` : 'Verified when saved'}
                {e.statusReason && ` · Reason: ${e.statusReason}`}
              </p>
            </li>
          )
        })}
      </ul>
      {message && (
        <p role="alert" className="text-[13px] text-sh-crit-fg">
          {message}
        </p>
      )}
    </div>
  )
}

/** A failed read in the panel says so in the card, with Try again, instead of taking down the visit page. */
class PanelBoundary extends Component<{ patientId: string; encounterId: string; children: ReactNode }, { error: unknown }> {
  state: { error: unknown } = { error: null }
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const forbidden = error instanceof ApiError && error.status === 403
    return (
      <div role="alert" className="flex flex-col items-start gap-[8px] text-[14px] text-sh-text">
        <p>{forbidden ? 'You don’t have access to this patient’s stroke flowsheet.' : 'The stroke flowsheet could not be loaded.'}</p>
        {!forbidden && (
          <Pill variant="control" size="md" className="max-[1023px]:min-h-[44px]" onClick={() => { refreshNeuroChecks(this.props.encounterId); refreshFlowsheet(this.props.patientId); this.setState({ error: null }) }}>
            Try again
          </Pill>
        )}
      </div>
    )
  }
}

/**
 * The AI trend summary (MD and APP), made by our backend from verified entries only, each value with
 * its time, labelled as the server labels it. Made only when asked; hidden where AI is off or the
 * role may not (#85, 7760817064). Nothing here is computed in the browser.
 */
function AiSummary({ encounterId }: { encounterId: string }) {
  const [state, setState] = useState<{ kind: 'idle' | 'loading' | 'hidden' } | { kind: 'summary'; summary: FlowsheetSummary } | { kind: 'error'; message: string }>({ kind: 'idle' })
  if (state.kind === 'hidden') return null
  const ask = async () => {
    setState({ kind: 'loading' })
    setState(await askForSummary(encounterId))
  }
  return (
    <PanelSection title="AI summary" divided="always">
      {state.kind === 'summary' && (
        <div className="flex flex-col gap-[8px] rounded-[12px] bg-sh-inner px-[12px] py-[10px]">
          <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">{state.summary.label}</p>
          {state.summary.insufficientEvidence ? (
            <p className="text-[14px] text-sh-text-2">Not enough verified checks for a summary yet.</p>
          ) : (
            state.summary.statements.map((st, i) => (
              <div key={i} className="flex flex-col gap-[2px]">
                <p className="text-[14px] text-sh-text">{st.text}</p>
                {/* D127 rule 2: each statement shows the verified readings it rests on, with their times. */}
                <p className="text-[12px] tabular-nums text-sh-text-2">
                  Based on {st.readings.map((r) => `${r.total} at ${clinicTime(r.effectiveAt)}`).join(', ')}
                </p>
              </div>
            ))
          )}
        </div>
      )}
      {state.kind === 'error' && (
        <p role="alert" className="text-[13px] text-sh-crit-fg">
          {state.message}
        </p>
      )}
      <Pill variant="control" size="md" icon={Sparkles} className="max-[1023px]:min-h-[44px] justify-center" disabled={state.kind === 'loading'} onClick={ask}>
        {state.kind === 'loading' ? 'Summarizing…' : state.kind === 'summary' ? 'Summarize again' : 'Summarize the trend'}
      </Pill>
    </PanelSection>
  )
}
