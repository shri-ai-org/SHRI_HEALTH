/**
 * #635 W10 · Therapy plans on the visit page (shri-health/therapyPlans.ts), behind
 * VITE_FEATURE_THERAPY_PLAN. Lists the patient's plans (open ones first) with their medicines and
 * sessions; MD and APP add a plan as a draft on this visit, then start, hold, resume, complete or
 * stop it. Holding and stopping ask for a reason. Nothing is deleted (D14). Never sample data.
 */
import { CalendarRange, Pill as PillIcon, Plus, Repeat, X } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'

import { formatDate } from '../../../shri-health/format'
import { problemText, type OrderProblem } from '../../../shri-health/labOrders'
import {
  MAX_NOTE,
  MAX_REASON,
  MAX_TITLE,
  STATUS_WORD,
  actionsFor,
  activityLine,
  changePlan,
  createPlan,
  emptyActivity,
  keepsKey,
  loadPatientPlans,
  planProblem,
  reasonRequired,
  textProblem,
  therapyRights,
  type ActivityDraft,
  type PatientPlans,
  type PlanAction,
  type PlanInput,
  type PlanOutcome,
  type TherapyRights,
} from '../../../shri-health/therapyPlans'
import type { TherapyPlan, TherapyPlanStatus } from '../../../../src/api/generated/model'
import type { Tone } from '../mocks/types'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Field, Select, TextInput } from '../ui/forms'
import { Card, CountBubble, Icon, Pill, PillTag } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

export interface TherapyPlanData {
  load: (patientId: string) => Promise<PatientPlans>
  create: (d: PlanInput, idempotencyKey: string) => Promise<PlanOutcome>
  change: (id: string, action: PlanAction, reason: string, idempotencyKey: string) => Promise<PlanOutcome>
}
const REAL: TherapyPlanData = { load: loadPatientPlans, create: createPlan, change: changePlan }

const TONE: Record<TherapyPlanStatus, Tone> = { draft: 'pend', active: 'norm', 'on-hold': 'warn', completed: 'neu', revoked: 'neu', 'entered-in-error': 'neu' }
const ACTION_WORD: Record<PlanAction, string> = { start: 'Start plan', hold: 'Hold', resume: 'Resume', complete: 'Complete', stop: 'Stop plan' }
const CONSEQUENCE: Record<PlanAction, string> = {
  start: 'The plan becomes active from its first day. Its medicines are not prescribed by this; write the prescriptions as usual.',
  hold: 'The plan pauses until someone resumes it. Your reason is kept on it.',
  resume: 'The plan becomes active again.',
  complete: 'The plan is marked finished. It stays on the chart.',
  stop: 'The plan is stopped before its end, not deleted: it stays on the chart with your reason.',
}

function actionText(p: OrderProblem): string {
  if (p.kind === 'forbidden') return "Your role can't change therapy plans."
  if (p.kind === 'not-a-draft') return 'This plan has already changed status. The list was read again.'
  if (p.kind === 'stale') return 'Someone changed this plan since you opened it. The list was read again; try once more.'
  return problemText(p)
}

function saveText(p: OrderProblem): string {
  if (p.kind === 'forbidden') return "Your role can't add therapy plans."
  if (p.kind === 'visit-closed') return 'This visit is closed, so a plan can no longer be added to it.'
  if (p.kind === 'invalid') return 'Some details are missing or not valid. Check the dates and each row, then try again.'
  return problemText(p)
}

const ROW_INPUT = 'min-h-[44px]'

function ActivityRow({ a, index, onChange, onRemove }: { a: ActivityDraft; index: number; onChange: (a: ActivityDraft) => void; onRemove: () => void }) {
  const id = useId()
  const set = (k: keyof ActivityDraft) => (e: { target: { value: string } }) => onChange({ ...a, [k]: e.target.value })
  const label = a.kind === 'medication' ? `Medicine ${index + 1}` : `Session ${index + 1}`
  return (
    <fieldset className="flex flex-col gap-[8px] rounded-[14px] bg-sh-card p-[12px]">
      <legend className="sr-only">{label}</legend>
      <div className="flex items-center gap-[8px]">
        <Icon icon={a.kind === 'medication' ? PillIcon : Repeat} size={16} className="text-sh-text-3" />
        <span className="text-[13px] font-semibold text-sh-text">{label}</span>
        <button type="button" onClick={onRemove} aria-label={`Remove ${label.toLowerCase()}`} className="ml-auto inline-flex size-[44px] items-center justify-center rounded-full text-sh-text-2 hover:bg-sh-hover">
          <Icon icon={X} size={16} />
        </button>
      </div>
      {a.kind === 'medication' ? (
        <div className="grid grid-cols-1 gap-[8px] min-[640px]:grid-cols-4">
          <Field label="Medicine" htmlFor={`${id}-name`} required className="min-[640px]:col-span-4">
            <TextInput id={`${id}-name`} className={ROW_INPUT} value={a.name} onChange={set('name')} maxLength={200} placeholder="For example: methotrexate 2.5 mg tablet" />
          </Field>
          <Field label="Dose" htmlFor={`${id}-dose`}>
            <TextInput id={`${id}-dose`} className={ROW_INPUT} value={a.dose} onChange={set('dose')} maxLength={100} placeholder="15 mg" />
          </Field>
          <Field label="Route" htmlFor={`${id}-route`}>
            <TextInput id={`${id}-route`} className={ROW_INPUT} value={a.route} onChange={set('route')} maxLength={100} placeholder="By mouth" />
          </Field>
          <Field label="How often" htmlFor={`${id}-freq`} className="min-[640px]:col-span-2">
            <TextInput id={`${id}-freq`} className={ROW_INPUT} value={a.frequency} onChange={set('frequency')} maxLength={100} placeholder="Once a week" />
          </Field>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-[8px] min-[640px]:grid-cols-4">
          <div className="col-span-2 min-[640px]:col-span-4">
            <VoiceField id={`${id}-desc`} label="Session" mic="flag" rows={1} value={a.description} onChange={(v) => onChange({ ...a, description: v })} maxLength={500} placeholder="For example: physical therapy, gait training" typedPlaceholder="For example: physical therapy, gait training" />
          </div>
          <Field label="Sessions" htmlFor={`${id}-count`} hint="Leave empty for no set number">
            <TextInput id={`${id}-count`} className={ROW_INPUT} inputMode="numeric" value={a.sessions} onChange={set('sessions')} maxLength={3} />
          </Field>
          <Field label="Repeat every" htmlFor={`${id}-every`}>
            <TextInput id={`${id}-every`} className={ROW_INPUT} inputMode="numeric" value={a.every} onChange={set('every')} maxLength={3} />
          </Field>
          <Field label="Unit" htmlFor={`${id}-unit`} className="col-span-2 min-[640px]:col-span-2">
            <Select id={`${id}-unit`} className={ROW_INPUT} value={a.unit} onChange={set('unit')}>
              <option value="day">Days</option>
              <option value="week">Weeks</option>
            </Select>
          </Field>
        </div>
      )}
    </fieldset>
  )
}

function NewPlanForm({ patientId, encounterId, data, onSaved, onCancel }: { patientId: string; encounterId: string; data: TherapyPlanData; onSaved: (p: TherapyPlan) => void; onCancel: () => void }) {
  const [title, setTitle] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [note, setNote] = useState('')
  const [rows, setRows] = useState<ActivityDraft[]>([])
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const sent = useRef<{ body: string; key: string } | null>(null)

  const input: PlanInput = { patientId, encounterId, title, start, end, note, activities: rows }
  const error = planProblem(input)
  const save = async () => {
    setTouched(true)
    if (error || busy) return
    const body = JSON.stringify(input)
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setProblem(null)
    const out = await data.create(input, sent.current.key)
    setBusy(false)
    if (out.kind === 'problem') {
      // A refusal is stored for its key: the next try (after a fix or not) sends a new one.
      if (!keepsKey(out.problem)) sent.current = null
      return setProblem(saveText(out.problem))
    }
    onSaved(out.plan)
  }

  return (
    <div className="mb-[14px] flex flex-col gap-[10px] rounded-[16px] bg-sh-inner p-[12px]">
      <VoiceField id="therapy-title" label="Plan title" mic="flag" rows={1} value={title} onChange={setTitle} maxLength={MAX_TITLE} required placeholder="For example: rheumatoid arthritis, 12 weeks" typedPlaceholder="For example: rheumatoid arthritis, 12 weeks" />
      <div className="grid grid-cols-1 gap-[8px] min-[640px]:grid-cols-2">
        <Field label="First day" htmlFor="therapy-start" required>
          <TextInput id="therapy-start" type="date" className={ROW_INPUT} value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <Field label="Last day" htmlFor="therapy-end" hint="Leave empty for an open-ended plan">
          <TextInput id="therapy-end" type="date" className={ROW_INPUT} value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} />
        </Field>
      </div>
      {rows.map((a, i) => (
        <ActivityRow key={i} a={a} index={rows.slice(0, i).filter((r) => r.kind === a.kind).length} onChange={(next) => setRows(rows.map((r, j) => (j === i ? next : r)))} onRemove={() => setRows(rows.filter((_, j) => j !== i))} />
      ))}
      <div className="flex flex-wrap gap-[8px]">
        <Pill variant="control" size="xl" icon={PillIcon} onClick={() => setRows([...rows, emptyActivity('medication')])}>
          Add medicine
        </Pill>
        <Pill variant="control" size="xl" icon={Repeat} onClick={() => setRows([...rows, emptyActivity('session')])}>
          Add session
        </Pill>
      </div>
      <VoiceField id="therapy-note" label="Note (optional)" mic="flag" rows={2} value={note} onChange={setNote} maxLength={MAX_NOTE} />
      {touched && error && <p className="text-[12px] text-sh-crit-fg">{error}</p>}
      {problem && (
        <p role="alert" className="text-[13px] text-sh-text">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap justify-end gap-[8px]">
        <Pill variant="control" size="xl" onClick={onCancel}>
          Cancel
        </Pill>
        <Pill variant="primary" size="xl" disabled={busy} onClick={() => void save()}>
          {busy ? 'Saving…' : 'Save as draft'}
        </Pill>
      </div>
    </div>
  )
}

export function TherapyPlanCard({
  patientId,
  encounterId,
  canAdd,
  rights = therapyRights(),
  data = REAL,
  compact = false,
}: {
  patientId: string
  encounterId: string
  /** On the visit page: no empty card, only a button to add a plan. */
  compact?: boolean
  /** False once the visit is signed: the list stays, adding a plan does not. */
  canAdd: boolean
  rights?: TherapyRights
  data?: TherapyPlanData
}) {
  const [state, setState] = useState<PatientPlans | null>(null)
  const [adding, setAdding] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [acting, setActing] = useState<{ plan: TherapyPlan; action: PlanAction } | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [actProblem, setActProblem] = useState<string | null>(null)
  const actSent = useRef<{ body: string; key: string } | null>(null)

  const load = useCallback(async () => {
    setState(await data.load(patientId))
  }, [data, patientId])
  useEffect(() => {
    void load()
  }, [load])

  const reasonError = acting ? textProblem(reason, MAX_REASON, reasonRequired(acting.action) ? 'Say why.' : null) : null
  const confirm = async () => {
    if (!acting || busy || reasonError) return
    const body = JSON.stringify([acting.action, acting.plan.id, reason.trim()])
    if (actSent.current?.body !== body) actSent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setActProblem(null)
    const out = await data.change(acting.plan.id, acting.action, reason, actSent.current.key)
    setBusy(false)
    if (out.kind === 'problem') {
      if (!keepsKey(out.problem)) actSent.current = null
      setActProblem(actionText(out.problem))
      if (out.problem.kind === 'not-a-draft' || out.problem.kind === 'stale') void load()
      return
    }
    setNotice(`${acting.plan.title}: ${STATUS_WORD[out.plan.status].toLowerCase()}.`)
    setActing(null)
    setReason('')
    await load()
  }

  const open = state?.kind === 'ok' ? state.items.filter((p) => p.status === 'active' || p.status === 'on-hold').length : 0

  const row = (p: TherapyPlan) => {
    const actions = rights.changeStatus ? actionsFor(p.status) : []
    const live = p.status === 'active' || p.status === 'on-hold' || p.status === 'draft'
    return (
      <li key={p.id} className={live ? 'rounded-[14px] bg-sh-inner p-[12px]' : 'rounded-[14px] p-[12px]'}>
        <div className="flex flex-wrap items-start gap-x-[12px] gap-y-[8px]">
          <span className="min-w-0 flex-1 basis-[240px]">
            <span className="flex flex-wrap items-center gap-[8px]">
              <span className={live ? 'text-[14px] font-semibold text-sh-text' : 'text-[14px] text-sh-text-2'}>{p.title}</span>
              <PillTag tone={TONE[p.status]} size="sm">
                {STATUS_WORD[p.status]}
              </PillTag>
            </span>
            <span className="mt-[4px] flex items-center gap-[6px] text-[12px] tabular-nums text-sh-text-2">
              <Icon icon={CalendarRange} size={13} className="text-sh-text-3" />
              {formatDate(p.start)} to {p.end ? formatDate(p.end) : 'no end date'}
            </span>
            {p.statusReason && (p.status === 'on-hold' || p.status === 'revoked') && <span className="mt-[4px] block text-[12px] text-sh-text-2">Reason: {p.statusReason}</span>}
          </span>
          {actions.length > 0 && (
            <span className="flex shrink-0 flex-wrap gap-[8px]">
              {actions.map((a) => (
                <Pill key={a} variant={a === 'start' || a === 'resume' ? 'primary' : 'control'} size="xl" aria-label={`${ACTION_WORD[a]}: ${p.title}`} onClick={() => setActing({ plan: p, action: a })}>
                  {ACTION_WORD[a]}
                </Pill>
              ))}
            </span>
          )}
        </div>
        {p.activities.length > 0 && (
          <ul aria-label={`In ${p.title}`} className="mt-[8px] flex flex-col gap-[4px]">
            {p.activities.map((a, i) => (
              <li key={a.id ?? i} className="flex items-center gap-[8px] text-[13px] text-sh-text">
                <Icon icon={a.kind === 'medication' ? PillIcon : Repeat} size={14} className="shrink-0 text-sh-text-3" />
                {activityLine(a)}
              </li>
            ))}
          </ul>
        )}
        {p.note && <p className="mt-[6px] text-[12px] text-sh-text-2">{p.note}</p>}
      </li>
    )
  }

  // A server without therapy plans yet answers "not found" for the list: nothing to show on the visit.
  if (compact && state?.kind === 'problem' && state.problem.kind === 'not-found') return null
  // Most patients have no plan: only the button shows until there is one, or one is being written.
  if (compact && !adding && !notice && (state === null || (state.kind === 'ok' && state.items.length === 0))) {
    if (state === null || !canAdd || !rights.create) return null
    return (
      <div>
        <Pill variant="control" size="xl" icon={Plus} onClick={() => setAdding(true)}>
          Add a therapy plan
        </Pill>
      </div>
    )
  }

  return (
    <Card
      titleSize="sm"
      title={
        <span className="inline-flex items-center gap-[10px]">
          Therapy plans
          {open > 0 && <CountBubble className="bg-sh-control">{open}</CountBubble>}
        </span>
      }
      right={
        canAdd && rights.create && !adding ? (
          <Pill variant="control" size="xl" icon={Plus} onClick={() => setAdding(true)}>
            New plan
          </Pill>
        ) : undefined
      }
    >
      {adding && (
        <NewPlanForm
          patientId={patientId}
          encounterId={encounterId}
          data={data}
          onCancel={() => setAdding(false)}
          onSaved={(p) => {
            setAdding(false)
            setNotice(`${p.title} saved as a draft. Start it when the patient is ready.`)
            void load()
          }}
        />
      )}
      {notice && (
        <p role="status" className="mb-[10px] text-[13px] text-sh-text">
          {notice}
        </p>
      )}
      {state === null && (
        <p role="status" className="text-[13px] text-sh-text-2">
          Loading therapy plans…
        </p>
      )}
      {state?.kind === 'problem' &&
        (state.problem.kind === 'forbidden' ? (
          <p className="text-[13px] text-sh-text-2">Your role can't see therapy plans.</p>
        ) : (
          <div className="flex flex-wrap items-center gap-[10px]">
            <p role="alert" className="text-[13px] text-sh-text">
              {problemText(state.problem)}
            </p>
            <Pill variant="control" size="xl" onClick={() => void load()}>
              Try again
            </Pill>
          </div>
        ))}
      {state?.kind === 'ok' && state.items.length === 0 && !adding && (
        <p className="flex items-center gap-[10px] text-[13px] text-sh-text-2">
          <span className="inline-flex size-[40px] shrink-0 items-center justify-center rounded-full bg-sh-inner text-sh-text-3">
            <Icon icon={Repeat} size={18} />
          </span>
          {canAdd && rights.create ? 'No therapy plans for this patient yet. Choose New plan to add one.' : 'No therapy plans for this patient.'}
        </p>
      )}
      {state?.kind === 'ok' && state.items.length > 0 && (
        <ul aria-label="Therapy plans for this patient" className="flex flex-col gap-[6px]">
          {state.items.map(row)}
        </ul>
      )}
      <ConfirmDialog
        open={acting !== null}
        title={acting ? `${ACTION_WORD[acting.action]}?` : ''}
        consequence={acting ? CONSEQUENCE[acting.action] : ''}
        confirmLabel={busy ? 'Saving…' : acting ? ACTION_WORD[acting.action] : ''}
        confirmDisabled={busy || Boolean(reasonError)}
        {...(acting?.action === 'stop' ? { tone: 'destructive' as const } : {})}
        onConfirm={() => void confirm()}
        onCancel={() => {
          setActing(null)
          setReason('')
          setActProblem(null)
        }}
      >
        <div className="flex flex-col gap-[10px]">
          {acting && <p className="text-[13px] text-sh-text">{acting.plan.title}</p>}
          <VoiceField
            id="therapy-reason"
            label={acting && reasonRequired(acting.action) ? 'Reason' : 'Reason (optional)'}
            mic="flag"
            rows={2}
            value={reason}
            onChange={setReason}
            maxLength={MAX_REASON}
            {...(acting && reasonRequired(acting.action) ? { required: true } : {})}
          />
          {reasonError && reason.trim().length > 0 && <p className="text-[12px] text-sh-crit-fg">{reasonError}</p>}
          {actProblem && (
            <p role="alert" className="text-[13px] text-sh-text">
              {actProblem}
            </p>
          )}
        </div>
      </ConfirmDialog>
    </Card>
  )
}
