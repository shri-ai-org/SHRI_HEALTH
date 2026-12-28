/**
 * #635 W3 · Nurse instructions on the visit's Orders screen (shri-health/nurseCommunications.ts),
 * behind VITE_FEATURE_NURSE_COMMUNICATION. MD and APP write one for the RN or MA, STAT if urgent:
 * one field, one choice, one press. RN and MA mark it done (the time and the user show on the row);
 * the ordering clinician may withdraw it with a reason. Nothing is deleted (D14). Never sample data.
 */
import { CheckCircle2, MessageSquareText, Send, Siren, XCircle } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { formatClinicDateTime } from '../../../shri-health/format'
import { problemText, type OrderProblem } from '../../../shri-health/labOrders'
import {
  MAX_INSTRUCTION,
  MAX_REASON,
  NURSE_ROLES,
  cancelNurseComm,
  completeNurseComm,
  loadVisitNurseComms,
  nurseCommRights,
  textProblem,
  writeNurseComm,
  type NurseCommInput,
  type NurseCommOutcome,
  type NurseCommRights,
  type NurseCommView,
  type NurseRole,
  type VisitNurseComms,
} from '../../../shri-health/nurseCommunications'
import { cn } from '../lib/cn'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CheckboxRow } from '../ui/forms'
import { Card, CountBubble, Icon, Pill, PillTag } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

export interface NurseCommData {
  load: (patientId: string, encounterId: string) => Promise<VisitNurseComms>
  write: (d: NurseCommInput, idempotencyKey: string) => Promise<NurseCommOutcome>
  complete: (id: string, note: string, idempotencyKey: string) => Promise<NurseCommOutcome>
  cancel: (id: string, reason: string, idempotencyKey: string) => Promise<NurseCommOutcome>
}
const REAL: NurseCommData = { load: loadVisitNurseComms, write: writeNurseComm, complete: completeNurseComm, cancel: cancelNurseComm }

type Acting = { kind: 'complete' | 'cancel'; item: NurseCommView }

function actionText(p: OrderProblem, kind: Acting['kind']): string {
  if (p.kind === 'forbidden') return kind === 'complete' ? 'Only the RN or MA it is for can mark it done.' : 'Only the clinician who wrote it can withdraw it.'
  if (p.kind === 'not-a-draft') return 'It has already been marked done or withdrawn. The list was read again.'
  return problemText(p)
}

export function NurseInstructionsCard({
  patientId,
  encounterId,
  rights = nurseCommRights(),
  data = REAL,
}: {
  patientId: string
  encounterId: string
  rights?: NurseCommRights
  data?: NurseCommData
}) {
  const [state, setState] = useState<VisitNurseComms | null>(null)
  const [text, setText] = useState('')
  const [role, setRole] = useState<NurseRole>('RN')
  const [stat, setStat] = useState(false)
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<OrderProblem | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [acting, setActing] = useState<Acting | null>(null)
  const [actNote, setActNote] = useState('')
  const [actProblem, setActProblem] = useState<string | null>(null)
  const sent = useRef<{ body: string; key: string } | null>(null)
  const actSent = useRef<{ body: string; key: string } | null>(null)

  const load = useCallback(async () => {
    setState(await data.load(patientId, encounterId))
  }, [data, patientId, encounterId])
  useEffect(() => {
    void load()
  }, [load])

  const textError = textProblem(text, MAX_INSTRUCTION, 'Write the instruction.')
  const send = async () => {
    setTouched(true)
    if (textError || busy) return
    const input: NurseCommInput = { patientId, encounterId, instruction: text, stat, role }
    const body = JSON.stringify(input)
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setProblem(null)
    const out = await data.write(input, sent.current.key)
    setBusy(false)
    if (out.kind === 'problem') return setProblem(out.problem)
    setText('')
    setStat(false)
    setTouched(false)
    sent.current = null
    setNotice(`Sent to the ${role}${out.item.stat ? ' as STAT' : ''}.`)
    await load()
  }

  const reasonError = acting?.kind === 'cancel' ? textProblem(actNote, MAX_REASON, 'Say why it is withdrawn.') : textProblem(actNote, MAX_REASON, null)
  const confirm = async () => {
    if (!acting || busy || reasonError) return
    const body = JSON.stringify([acting.kind, acting.item.id, actNote.trim()])
    if (actSent.current?.body !== body) actSent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setActProblem(null)
    const out = acting.kind === 'complete' ? await data.complete(acting.item.id, actNote, actSent.current.key) : await data.cancel(acting.item.id, actNote, actSent.current.key)
    setBusy(false)
    if (out.kind === 'problem') {
      setActProblem(actionText(out.problem, acting.kind))
      if (out.problem.kind === 'not-a-draft') void load()
      return
    }
    setNotice(acting.kind === 'complete' ? 'Marked done.' : 'Withdrawn.')
    setActing(null)
    setActNote('')
    await load()
  }

  const open = state?.kind === 'ok' ? state.items.filter((n) => n.status === 'active').length : 0

  const row = (n: NurseCommView) => (
    <li key={n.id} className={cn('flex flex-wrap items-start gap-x-[12px] gap-y-[8px] rounded-[14px] p-[12px]', n.status === 'active' ? 'bg-sh-inner' : '')}>
      <span className="min-w-0 flex-1 basis-[240px]">
        <span className="flex flex-wrap items-center gap-[8px]">
          {n.stat && n.status === 'active' && (
            <PillTag tone="crit" size="sm" icon={Siren}>
              STAT
            </PillTag>
          )}
          <span className={cn('text-[14px] text-sh-text', n.status !== 'active' && 'text-sh-text-2')}>{n.instruction}</span>
        </span>
        <span className="mt-[4px] block text-[12px] tabular-nums text-sh-text-3">
          {n.forRole ? `For the ${n.forRole} · ` : ''}
          {formatClinicDateTime(n.orderedAt)} by {n.orderedBy}
        </span>
        {n.status === 'completed' && (
          <span className="mt-[4px] flex items-center gap-[6px] text-[12px] tabular-nums text-sh-text-2">
            <Icon icon={CheckCircle2} size={13} className="text-sh-norm" />
            Done {n.completedAt ? formatClinicDateTime(n.completedAt) : ''} by {n.completedBy ?? 'the assignee'}
            {n.completionNote ? ` · ${n.completionNote}` : ''}
          </span>
        )}
        {n.status === 'revoked' && (
          <span className="mt-[4px] flex items-center gap-[6px] text-[12px] tabular-nums text-sh-text-2">
            <Icon icon={XCircle} size={13} />
            Withdrawn {n.cancelledAt ? formatClinicDateTime(n.cancelledAt) : ''} by {n.cancelledBy ?? 'the clinician'}
            {n.cancelReason ? ` · ${n.cancelReason}` : ''}
          </span>
        )}
      </span>
      {n.status === 'active' && (rights.complete || rights.cancel) && (
        <span className="flex shrink-0 flex-wrap gap-[8px]">
          {rights.cancel && (
            <Pill variant="control" size="xl" aria-label={`Withdraw: ${n.instruction}`} onClick={() => setActing({ kind: 'cancel', item: n })}>
              Withdraw
            </Pill>
          )}
          {rights.complete && (
            <Pill variant="primary" size="xl" icon={CheckCircle2} aria-label={`Mark done: ${n.instruction}`} onClick={() => setActing({ kind: 'complete', item: n })}>
              Mark done
            </Pill>
          )}
        </span>
      )}
    </li>
  )

  return (
    <Card
      titleSize="sm"
      title={
        <span className="inline-flex items-center gap-[10px]">
          Nurse instructions
          {open > 0 && <CountBubble className="bg-sh-control">{open}</CountBubble>}
        </span>
      }
    >
      {rights.write && (
        <div className="mb-[14px] flex flex-col gap-[10px] rounded-[16px] bg-sh-inner p-[12px]">
          <VoiceField
            id="nurse-instruction"
            label="Instruction for the nursing staff"
            mic="flag"
            rows={2}
            value={text}
            onChange={setText}
            maxLength={MAX_INSTRUCTION}
            placeholder="For example: neuro checks every 15 minutes for 1 hour"
          />
          {touched && textError && <p className="text-[12px] text-sh-crit-fg">{textError}</p>}
          <div className="flex flex-wrap items-center gap-[8px]">
            <span role="group" aria-label="For" className="inline-flex gap-[4px] rounded-full bg-sh-card p-[4px]">
              {NURSE_ROLES.map((r) => (
                <button
                  key={r}
                  type="button"
                  aria-pressed={role === r}
                  onClick={() => setRole(r)}
                  className="min-h-[44px] min-w-[64px] rounded-full px-[14px] text-[14px] font-semibold text-sh-text-2 transition-colors duration-150 hover:bg-sh-hover aria-pressed:bg-sh-primary aria-pressed:text-sh-on-primary"
                >
                  For {r}
                </button>
              ))}
            </span>
            <CheckboxRow className="w-auto" checked={stat} onChange={setStat}>
              STAT
            </CheckboxRow>
            <Pill variant="primary" size="xl" icon={Send} className="ml-auto" disabled={busy} onClick={() => void send()}>
              {busy && !acting ? 'Sending…' : `Send to ${role}`}
            </Pill>
          </div>
          {problem && (
            <p role="alert" className="text-[13px] text-sh-text">
              {problemText(problem)}
            </p>
          )}
        </div>
      )}
      {notice && (
        <p role="status" className="mb-[10px] text-[13px] text-sh-text">
          {notice}
        </p>
      )}
      {state === null && (
        <p role="status" className="text-[13px] text-sh-text-2">
          Loading nurse instructions…
        </p>
      )}
      {state?.kind === 'problem' &&
        (state.problem.kind === 'forbidden' ? (
          <p className="text-[13px] text-sh-text-2">Your role can't see nurse instructions.</p>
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
      {state?.kind === 'ok' && state.items.length === 0 && (
        <p className="flex items-center gap-[10px] text-[13px] text-sh-text-2">
          <span className="inline-flex size-[40px] shrink-0 items-center justify-center rounded-full bg-sh-inner text-sh-text-3">
            <Icon icon={MessageSquareText} size={18} />
          </span>
          {rights.write ? 'No nurse instructions on this visit yet. Write one above.' : 'No nurse instructions on this visit.'}
        </p>
      )}
      {state?.kind === 'ok' && state.items.length > 0 && (
        <ul aria-label="Nurse instructions on this visit" className="flex flex-col gap-[6px]">
          {state.items.map(row)}
        </ul>
      )}
      <ConfirmDialog
        open={acting !== null}
        title={acting?.kind === 'complete' ? 'Mark this instruction done?' : 'Withdraw this instruction?'}
        consequence={
          acting?.kind === 'complete'
            ? 'The time and your name are recorded on it, and it leaves the nursing queue.'
            : 'It is withdrawn, not deleted: it stays on the visit with your reason, and it leaves the nursing queue.'
        }
        confirmLabel={busy ? 'Saving…' : acting?.kind === 'complete' ? 'Mark done' : 'Withdraw'}
        confirmDisabled={busy || Boolean(reasonError)}
        {...(acting?.kind === 'cancel' ? { tone: 'destructive' as const } : {})}
        onConfirm={() => void confirm()}
        onCancel={() => {
          setActing(null)
          setActNote('')
          setActProblem(null)
        }}
      >
        <div className="flex flex-col gap-[10px]">
          {acting && <p className="text-[13px] text-sh-text">{acting.item.instruction}</p>}
          <VoiceField
            id="nurse-instruction-act"
            label={acting?.kind === 'cancel' ? 'Why it is withdrawn' : 'Note (optional)'}
            mic="flag"
            rows={2}
            value={actNote}
            onChange={setActNote}
            maxLength={MAX_REASON}
            {...(acting?.kind === 'cancel' ? { required: true } : {})}
          />
          {reasonError && actNote.trim().length > 0 && <p className="text-[12px] text-sh-crit-fg">{reasonError}</p>}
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
