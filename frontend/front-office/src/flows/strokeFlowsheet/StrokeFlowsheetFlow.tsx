/**
 * W8: the medical assistant's stroke flowsheet at rooming (#85, 7759991689 and 7760817064): its own
 * action, not a rooming step. Tap a score per item (or "Not testable" with a reason), see the
 * total, review every score and the total, then Confirm and save or Go back. An MA's entry stays
 * "Pending verification" until an RN, MD or APP verifies it in the doctors' portal. Not opened from
 * any page yet (part D2 adds the action behind VITE_FEATURE_STROKE_FLOWSHEET).
 */
import { useEffect, useRef, useState } from 'react'
import { Activity } from 'lucide-react'

import { FlowSheet } from '../../components/flow/FlowSheet'
import { LoadFailed } from '../../components/flow/LoadFailed'
import { AckCard } from '../../components/flow/AckCard'
import { Button } from '../../components/ui/Button'
import { Alert } from '../../components/ui/Alert'
import { cn } from '../../utils/cn'
import { inputClass, labelClass } from '../../utils/formClasses'
import type { FlowProps } from '../registry'
import { FLOWSHEET_DEFINITIONS, itemName, reasonLabel, totalLabel, totalOf, type Answer, type FlowsheetDefinition } from '../../../../src/features/flowsheet/scoring'
import { FlowsheetNotTestable, type FlowsheetKind } from '../../../../src/api/generated/model'
import { loadFlowsheetVisit, loadFlowsheetVisitOf, saveFlowsheetEntry, useMayRecordFlowsheet } from '../../../shri-health/strokeFlowsheet'
import { newIdempotencyKey, problemMessage } from '../../../shri-health/client'

/** The section heading the front office's flows use. */
const SECTION = 'text-xs font-semibold uppercase tracking-wide text-ink-subtle'

export function StrokeFlowsheetFlow({ params, onClose, definitions = FLOWSHEET_DEFINITIONS }: FlowProps & { definitions?: FlowsheetDefinition[] }) {
  const mayRecord = useMayRecordFlowsheet()
  const [visit, setVisit] = useState<{ encounterId: string; skewMs: number }>()
  const encounterId = visit?.encounterId
  const [loadError, setLoadError] = useState<string>()
  const [loadTry, setLoadTry] = useState(0)
  const [kind, setKind] = useState<FlowsheetKind>(definitions[0]!.kind)
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [untestable, setUntestable] = useState<Record<string, boolean>>({})
  const [reviewing, setReviewing] = useState(false)
  const [saved, setSaved] = useState<{ pending: boolean; total: string }>()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  // One review, one request: its key and its time (on the server's clock) are fixed when it opens, so
  // a retry after a lost answer sends exactly the same request.
  const key = useRef(newIdempotencyKey())
  const at = useRef(new Date())
  const def = definitions.find((d) => d.kind === kind) ?? definitions[0]!
  const t = totalOf(def, answers)
  const notTestableOn = (code: string) => untestable[code] || (answers[code] !== undefined && 'notTestable' in answers[code]!)

  useEffect(() => {
    if (!mayRecord) return
    // From an appointment (Outpatients), or straight from the visit (the neuro checks worklist).
    const load = params.encounter
      ? loadFlowsheetVisitOf(params.encounter)
      : params.appointment
        ? loadFlowsheetVisit(params.appointment)
        : undefined
    if (!load) return
    let live = true
    load
      .then((v) => live && setVisit(v))
      .catch((e: unknown) => live && setLoadError(problemMessage(e)))
    return () => {
      live = false
    }
  }, [params.appointment, params.encounter, mayRecord, loadTry])

  function switchTo(next: FlowsheetKind) {
    setKind(next)
    setAnswers({})
    setUntestable({})
    setError(undefined)
  }

  async function save() {
    if (!encounterId) return
    setBusy(true)
    const res = await saveFlowsheetEntry(encounterId, def, answers, key.current, at.current)
    setBusy(false)
    if (res.ok) setSaved({ pending: res.pending, total: totalLabel(t) })
    else setError(res.message)
  }

  if (saved)
    return (
      <FlowSheet title="Stroke flowsheet" icon={Activity} iconTone="teal" onClose={onClose}>
        <AckCard title={saved.pending ? `${def.title} saved · Pending verification` : `${def.title} saved`} icon={Activity} onDone={onClose}>
          Total {saved.total}. {saved.pending ? 'An RN, MD or APP verifies it in the doctors’ portal.' : ''}
        </AckCard>
      </FlowSheet>
    )

  const footer = reviewing ? (
    <div className="flex items-center justify-end gap-3">
      <Button variant="secondary" size="md" disabled={busy} onClick={() => setReviewing(false)}>
        Go back
      </Button>
      <Button variant="primary" size="md" disabled={busy || !encounterId} onClick={save}>
        Confirm and save
      </Button>
    </div>
  ) : (
    <div className="flex items-center justify-between gap-3">
      <span className="flex min-w-0 flex-col text-sm text-ink" aria-live="polite">
        <span>
          Total <strong className="font-semibold tabular-nums">{totalLabel(t)}</strong>
        </span>
        {!t.allAnswered && <span className="text-xs text-ink-subtle">{def.items.filter((i) => !answers[i.code]).length} to score</span>}
      </span>
      <Button
        variant="primary"
        size="md"
        className="shrink-0 whitespace-nowrap"
        disabled={!t.allAnswered || !encounterId}
        onClick={() => {
          setError(undefined)
          key.current = newIdempotencyKey()
          at.current = new Date(Date.now() + (visit?.skewMs ?? 0))
          setReviewing(true)
        }}
      >
        Review {def.title}
      </Button>
    </div>
  )

  return (
    <FlowSheet title="Stroke flowsheet" subtitle="Record a neuro check" icon={Activity} iconTone="teal" onClose={onClose} footer={mayRecord && !loadError ? footer : undefined}>
      {!mayRecord ? (
        <Alert tone="warning">Only a medical assistant or a nurse records the stroke flowsheet here.</Alert>
      ) : loadError ? (
        <LoadFailed message={loadError} onRetry={() => { setLoadError(undefined); setLoadTry((n) => n + 1) }} />
      ) : reviewing ? (
        <section aria-label={`Review ${def.title}`} className="flex flex-col gap-3">
          <h3 className={SECTION}>Check before saving</h3>
          <dl className="flex flex-col gap-2 text-sm">
            {def.items.map((item) => {
              const a = answers[item.code]!
              return (
                <div key={item.code} className="flex justify-between gap-3">
                  <dt className="min-w-0 text-ink-muted">{itemName(item.label)}</dt>
                  <dd className="shrink-0 tabular-nums text-ink">{'value' in a ? a.value : `Not testable (${reasonLabel(a.notTestable).toLowerCase()})`}</dd>
                </div>
              )
            })}
            <div className="mt-1 flex justify-between gap-3 border-t border-border-soft pt-2">
              <dt className="font-semibold text-ink">Total</dt>
              <dd className="font-semibold tabular-nums text-ink">{totalLabel(t)}</dd>
            </div>
          </dl>
          {error && <Alert tone="critical">{error}</Alert>}
        </section>
      ) : (
        <div className="flex flex-col gap-5">
          <div role="group" aria-label="Score" className="grid grid-cols-2 gap-2">
            {definitions.map((d) => (
              <Button key={d.kind} variant={d.kind === kind ? 'primary' : 'secondary'} size="md" aria-pressed={d.kind === kind} onClick={() => switchTo(d.kind)}>
                {d.title}
              </Button>
            ))}
          </div>
          <section aria-label={`${def.title} items`} className="flex flex-col gap-3">
            <h3 className={SECTION}>{def.title} items</h3>
            {def.items.map((item) => {
              const a = answers[item.code]
              return (
                <fieldset key={item.code} aria-label={itemName(item.label)} className="flex flex-col gap-2">
                  <legend className="flex w-full items-center justify-between gap-2">
                    <span className="min-w-0 text-sm text-ink">{itemName(item.label)}</span>
                    {item.notTestable && (
                      <Button
                        variant={notTestableOn(item.code) ? 'primary' : 'secondary'}
                        size="xs"
                        className="shrink-0 whitespace-nowrap"
                        aria-pressed={notTestableOn(item.code)}
                        aria-label={`${itemName(item.label)}: not testable`}
                        onClick={() => {
                          setUntestable((x) => ({ ...x, [item.code]: !notTestableOn(item.code) }))
                          setAnswers((x) => {
                            const next = { ...x }
                            delete next[item.code]
                            return next
                          })
                        }}
                      >
                        Not testable
                      </Button>
                    )}
                  </legend>
                  {/* Equal cells across the full width, whatever the screen. */}
                  <div className="mt-2 grid gap-2" style={{ gridTemplateColumns: `repeat(${item.options.length}, minmax(0, 1fr))` }}>
                    {item.options.map((o) => {
                      const on = a !== undefined && 'value' in a && a.value === o.value
                      return (
                        <Button
                          key={o.value}
                          variant={on ? 'primary' : 'secondary'}
                          size="md"
                          className="min-w-0 px-0 tabular-nums"
                          aria-pressed={on}
                          title={o.label}
                          onClick={() => {
                            setUntestable((x) => ({ ...x, [item.code]: false }))
                            setAnswers((x) => ({ ...x, [item.code]: { value: o.value } }))
                          }}
                        >
                          {o.value}
                          <span className="sr-only">: {o.label}</span>
                        </Button>
                      )
                    })}
                  </div>
                  {item.notTestable && notTestableOn(item.code) && (
                    <label className="flex flex-col">
                      <span className={cn(labelClass, 'sr-only')}>{itemName(item.label)}: reason not testable</span>
                      <select
                        value={a !== undefined && 'notTestable' in a ? a.notTestable : ''}
                        onChange={(e) =>
                          setAnswers((x) => {
                            const next = { ...x }
                            if (e.target.value) next[item.code] = { notTestable: e.target.value as FlowsheetNotTestable }
                            else delete next[item.code]
                            return next
                          })
                        }
                        className={inputClass}
                      >
                        <option value="">Reason…</option>
                        {Object.values(FlowsheetNotTestable).map((r) => (
                          <option key={r} value={r}>
                            {reasonLabel(r)}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </fieldset>
              )
            })}
          </section>
        </div>
      )}
    </FlowSheet>
  )
}
