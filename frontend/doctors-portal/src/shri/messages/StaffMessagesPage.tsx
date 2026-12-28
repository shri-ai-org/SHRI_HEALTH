/**
 * SHRI_HEALTH: Messages (Anand 8138423043): patients' portal messages and nurse instructions in one
 * staff inbox (#475, #476, #846). A patient message is read with its thread, answered to the patient
 * (their portal thread) or with a note among staff, and marked done, which closes the portal thread.
 * A nurse instruction opens the visit's Orders screen, where it is completed (W3). A restricted chart
 * shows as "Restricted chart" with no details and no actions. Oldest first.
 * Behind VITE_FEATURE_STAFF_MESSAGES (off by default). Generated client only; no sample data.
 */
import { ArrowLeft, Check, ClipboardList, Lock, MessageSquare, Send } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import type { InboxItem } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import {
  keepsKey,
  loadMessage,
  loadMessages,
  markDone,
  MAX_REPLY,
  NURSE_INSTRUCTION,
  PATIENT_MESSAGE,
  patientNameOf,
  readProblem,
  sendReply,
  type ActionOutcome,
  type ReadProblem,
} from '../../../shri-health/staffMessages'
import { ScreenFrame } from '../app/ScreenFrame'
import { Alert } from '../ui/Alert'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { EmptyState } from '../ui/EmptyState'
import { Card, Chip, Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

export type ListState = { kind: 'loading' } | { kind: 'ok'; items: InboxItem[] } | { kind: 'problem'; problem: ReadProblem }
export type DetailState = { kind: 'none' } | { kind: 'loading'; id: string } | { kind: 'ok'; item: InboxItem } | { kind: 'problem'; id: string; problem: ReadProblem }
export type Filter = 'all' | 'patient' | 'nurse'

const TAP = 'max-[1023px]:min-h-[44px]'

const LIST_PROBLEM: Record<ReadProblem, { tone: 'warn' | 'crit'; title: string; retry: boolean }> = {
  forbidden: { tone: 'warn', title: "Your account can't see the messages inbox.", retry: false },
  restricted: { tone: 'warn', title: "Your account can't see the messages inbox.", retry: false },
  'not-found': { tone: 'crit', title: "Couldn't read the messages.", retry: true },
  'rate-limited': { tone: 'warn', title: 'Too many reads. Wait a few minutes, then try again.', retry: true },
  error: { tone: 'crit', title: "Couldn't read the messages.", retry: true },
}

const DETAIL_PROBLEM: Record<ReadProblem, string> = {
  forbidden: "Your account can't open this item.",
  restricted: "Restricted chart: open the patient's chart with break-glass access to read this message.",
  'not-found': 'This item is no longer in your inbox. The list has been updated.',
  'rate-limited': 'Too many reads. Wait a few minutes, then try again.',
  error: "Couldn't read this item. Try again.",
}

/** What the user reads after an action that didn't go through. */
export function actionProblem(outcome: Exclude<ActionOutcome, { kind: 'done' }>, what: 'reply' | 'done'): string {
  switch (outcome.kind) {
    case 'restricted':
      return "Restricted chart: open the patient's chart with break-glass access to answer this message."
    case 'forbidden':
      return what === 'reply' ? "Your account can't answer this message." : "Your account can't mark this message done."
    case 'not-found':
      return 'This message is no longer in your inbox. The list has been updated.'
    case 'conflict':
      return 'This message was already closed. The list has been updated.'
    case 'invalid':
      return what === 'reply' ? "The reply couldn't be sent as written. Check it and try again." : "This message couldn't be marked done."
    case 'rate-limited':
      return 'Too many actions. Wait a few minutes, then try again.'
    case 'error':
      return what === 'reply' ? "Couldn't send the reply. Check your connection, then try again." : "Couldn't mark the message done. Try again."
  }
}

const isPatient = (i: InboxItem) => i.itemType === PATIENT_MESSAGE

function who(i: InboxItem): string {
  return i.restricted ? 'Restricted chart' : (patientNameOf(i) ?? 'Patient')
}

export interface StaffMessagesViewProps {
  list: ListState
  detail: DetailState
  filter: Filter
  notice: { tone: 'info' | 'warn' | 'crit'; text: string } | null
  busy: boolean
  reply: string
  onFilter: (f: Filter) => void
  onRetry: () => void
  onOpen: (id: string) => void
  onBack: () => void
  onReply: (text: string) => void
  onSend: (toPatient: boolean) => void
  onDone: () => void
}

export function StaffMessagesView(props: StaffMessagesViewProps) {
  const { list, detail, filter, notice, onFilter, onRetry, onOpen } = props
  const items = list.kind === 'ok' ? list.items : []
  const patients = items.filter(isPatient).length
  const nurses = items.length - patients
  const shown = items.filter((i) => filter === 'all' || (filter === 'patient' ? isPatient(i) : !isPatient(i)))
  const openId = detail.kind === 'none' ? null : detail.kind === 'ok' ? detail.item.id : detail.id

  let body
  if (list.kind === 'loading') {
    body = (
      <p role="status" className="py-[12px] text-[14px] text-sh-text-2">
        Reading the messages…
      </p>
    )
  } else if (list.kind === 'problem') {
    const p = LIST_PROBLEM[list.problem]
    body = (
      <Alert
        tone={p.tone}
        title={p.title}
        action={
          p.retry ? (
            <Pill variant="control" size="xl" onClick={onRetry}>
              Try again
            </Pill>
          ) : undefined
        }
      />
    )
  } else if (shown.length === 0) {
    body = <EmptyState icon={MessageSquare} why={items.length === 0 ? 'No messages are waiting. New patient messages and nurse instructions show up here.' : 'Nothing of this kind is waiting. Choose All to see the rest.'} />
  } else {
    body = (
      <ul className="flex flex-col gap-[6px]" aria-label="Messages waiting">
        {shown.map((i) => (
          <li key={i.id}>
            <button
              type="button"
              aria-current={openId === i.id ? 'true' : undefined}
              onClick={() => onOpen(i.id)}
              className={`flex w-full min-h-[44px] flex-col gap-[2px] rounded-[14px] px-[12px] py-[10px] text-left outline-none focus-visible:ring-2 focus-visible:ring-sh-accent ${openId === i.id ? 'bg-sh-accent-soft' : 'bg-sh-inner hover:bg-sh-control'}`}
            >
              <span className="flex items-center gap-[8px] text-[14px] font-semibold text-sh-text">
                {i.restricted && <Lock size={14} aria-hidden />}
                <span className="truncate">{who(i)}</span>
                <span className="ml-auto shrink-0 text-[12px] font-normal tabular-nums text-sh-text-2">{formatClinicDateTime(i.createdAt)}</span>
              </span>
              <span className="text-[12.5px] text-sh-text-2">
                {isPatient(i) ? 'Patient message' : 'Nurse instruction'}
                {i.overdue ? ' · Overdue' : ''}
                {i.priority !== 'routine' ? ` · ${i.priority === 'asap' ? 'ASAP' : i.priority[0].toUpperCase() + i.priority.slice(1)}` : ''}
              </span>
              {!i.restricted && <span className="truncate text-[13px] text-sh-text">{i.title}</span>}
            </button>
          </li>
        ))}
      </ul>
    )
  }

  const tabs: { key: Filter; label: string; count?: number }[] = [
    { key: 'all', label: 'All', count: list.kind === 'ok' ? items.length : undefined },
    { key: 'patient', label: 'Patient messages', count: list.kind === 'ok' ? patients : undefined },
    { key: 'nurse', label: 'Nurse instructions', count: list.kind === 'ok' ? nurses : undefined },
  ]

  return (
    <ScreenFrame
      screenId="S-06-23"
      heading="Messages"
      sub="Patients’ messages from the portal and nurse instructions for you and your roles, oldest first."
      chips={list.kind === 'ok' ? <Chip num={String(items.length)} word="waiting" tone={items.length > 0 ? 'pend' : 'neu'} /> : undefined}
    >
      <div aria-live="polite">{notice && <Alert tone={notice.tone} title={notice.text} />}</div>
      <div className="grid grid-cols-1 gap-[12px] min-[1024px]:grid-cols-[360px_minmax(0,1fr)]">
        <Card className={`flex flex-col gap-[10px] ${openId ? 'max-[1023px]:hidden' : ''}`}>
          <div role="group" aria-label="Show" className="flex flex-wrap gap-[6px]">
            {tabs.map((t) => (
              <Pill key={t.key} size="sm" variant={filter === t.key ? 'primary' : 'control'} aria-pressed={filter === t.key} className={TAP} onClick={() => onFilter(t.key)}>
                {t.label}
                {t.count !== undefined ? ` (${t.count})` : ''}
              </Pill>
            ))}
          </div>
          {body}
        </Card>
        <div className={openId ? '' : 'max-[1023px]:hidden'}>
          <Detail {...props} />
        </div>
      </div>
    </ScreenFrame>
  )
}

function Detail({ detail, busy, reply, onReply, onSend, onDone, onBack, onOpen }: StaffMessagesViewProps) {
  const [confirmDone, setConfirmDone] = useState(false)
  const [touched, setTouched] = useState(false)
  const back = (
    <Pill size="sm" variant="ghost" icon={ArrowLeft} className={`self-start min-[1024px]:hidden ${TAP}`} onClick={onBack}>
      Back to messages
    </Pill>
  )

  if (detail.kind === 'none')
    return (
      <Card>
        <EmptyState icon={MessageSquare} why="Choose a message to read it and reply." compact />
      </Card>
    )
  if (detail.kind === 'loading')
    return (
      <Card className="flex flex-col gap-[8px]">
        {back}
        <p role="status" className="text-[14px] text-sh-text-2">
          Reading the message…
        </p>
      </Card>
    )
  if (detail.kind === 'problem')
    return (
      <Card className="flex flex-col gap-[8px]">
        {back}
        <Alert
          tone={detail.problem === 'error' ? 'crit' : 'warn'}
          title={DETAIL_PROBLEM[detail.problem]}
          action={
            detail.problem === 'error' || detail.problem === 'rate-limited' ? (
              <Pill variant="control" size="xl" onClick={() => onOpen(detail.id)}>
                Try again
              </Pill>
            ) : undefined
          }
        />
      </Card>
    )

  const i = detail.item
  const name = patientNameOf(i)
  const replyError = reply.trim() === '' ? 'Write a reply first.' : null

  return (
    <Card className="flex flex-col gap-[12px]" aria-labelledby="message-title">
      {back}
      <div className="flex flex-col gap-[2px]">
        <h2 id="message-title" className="text-[16px] font-semibold text-sh-text">
          {i.restricted ? 'Restricted chart' : i.title}
        </h2>
        <p className="text-[13px] text-sh-text-2">
          {isPatient(i) ? 'Patient message' : 'Nurse instruction'} · {formatClinicDateTime(i.createdAt)}
        </p>
        {i.patient && !i.restricted && (
          <Link to={`/patient/${i.patient.id}`} className={`inline-flex w-fit items-center text-[14px] font-semibold text-sh-accent-ink underline ${TAP}`}>
            {name ?? 'Patient'}: open the chart
          </Link>
        )}
      </div>

      {i.restricted ? (
        <Alert tone="warn" title="Restricted chart: open the patient's chart with break-glass access to read and answer this message." />
      ) : (
        <ol className="flex flex-col gap-[8px]" aria-label="Conversation">
          {i.body && (
            <li className="rounded-[14px] bg-sh-inner p-[12px]">
              <p className="text-[12px] font-semibold text-sh-text-2">{isPatient(i) ? (name ?? 'Patient') : (i.createdBy?.displayName ?? 'Ordered')}</p>
              <p className="whitespace-pre-wrap text-[14px] text-sh-text">{i.body}</p>
            </li>
          )}
          {(i.thread ?? [])
            .filter((e) => e.event === 'comment' && e.comment)
            .map((e, n) => (
              <li key={`${e.at}-${n}`} className={`rounded-[14px] p-[12px] ${e.fromPatient ? 'bg-sh-inner' : 'bg-sh-accent-soft'}`}>
                <p className="text-[12px] font-semibold text-sh-text-2">
                  {e.fromPatient ? (name ?? 'Patient') : `${e.by?.displayName ?? 'Staff'} · ${e.toPatient ? 'to the patient' : 'staff note'}`} · {formatClinicDateTime(e.at)}
                </p>
                <p className="whitespace-pre-wrap text-[14px] text-sh-text">{e.comment}</p>
              </li>
            ))}
        </ol>
      )}

      {!i.restricted && isPatient(i) && (
        <div className="flex flex-col gap-[8px]">
          <VoiceField id="staff-reply" label="Reply" mic="flag" rows={3} value={reply} onChange={onReply} maxLength={MAX_REPLY} />
          {touched && replyError && <p className="text-[12px] text-sh-crit-fg">{replyError}</p>}
          <div className="flex flex-wrap items-center gap-[8px]">
            <Pill
              size="lg"
              variant="primary"
              icon={Send}
              className={TAP}
              disabled={busy}
              onClick={() => {
                setTouched(true)
                if (!replyError) onSend(true)
              }}
            >
              {busy ? 'Sending…' : 'Send to patient'}
            </Pill>
            <Pill
              size="lg"
              variant="control"
              className={TAP}
              disabled={busy}
              onClick={() => {
                setTouched(true)
                if (!replyError) onSend(false)
              }}
            >
              Add staff note
            </Pill>
            <Pill size="lg" variant="ghost" icon={Check} className={`ml-auto ${TAP}`} disabled={busy} onClick={() => setConfirmDone(true)}>
              Mark done
            </Pill>
          </div>
          <p className="text-[12.5px] text-sh-text-2">The patient reads only replies sent to them, on the portal. Staff notes stay among staff.</p>
        </div>
      )}

      {!i.restricted && i.itemType === NURSE_INSTRUCTION && i.encounterId && (
        <div>
          <Link to={`/encounter/${i.encounterId}/orders`} className={`inline-flex items-center gap-[6px] rounded-full bg-sh-control px-[16px] py-[8px] text-[14px] font-semibold text-sh-text ${TAP}`}>
            <ClipboardList size={16} aria-hidden /> Open the visit's orders to complete it
          </Link>
        </div>
      )}

      <ConfirmDialog
        open={confirmDone}
        title="Mark this message done?"
        consequence="The patient's conversation closes. They can start a new message on the portal."
        confirmLabel={busy ? 'Saving…' : 'Mark done'}
        confirmDisabled={busy}
        onConfirm={() => {
          setConfirmDone(false)
          onDone()
        }}
        onCancel={() => setConfirmDone(false)}
      />
    </Card>
  )
}

/** The screen: reads the inbox, opens one item, replies and marks done. */
export function StaffMessagesPage() {
  const [list, setList] = useState<ListState>({ kind: 'loading' })
  const [detail, setDetail] = useState<DetailState>({ kind: 'none' })
  const [filter, setFilter] = useState<Filter>('all')
  const [notice, setNotice] = useState<StaffMessagesViewProps['notice']>(null)
  const [busy, setBusy] = useState(false)
  const [reply, setReply] = useState('')
  // One Idempotency-Key per reply typed; a retry of the same text reuses it.
  const sent = useRef<{ body: string; key: string } | null>(null)
  // The message on screen: a late answer for any other one is dropped, so a reply can't go to the
  // wrong patient (Vimal 6526818169).
  const current = useRef<string | null>(null)

  const readList = useCallback(async () => {
    setList({ kind: 'loading' })
    try {
      setList({ kind: 'ok', items: await loadMessages() })
    } catch (err) {
      setList({ kind: 'problem', problem: readProblem(err) })
    }
  }, [])

  const open = useCallback(async (id: string, keepText = false) => {
    current.current = id
    if (!keepText) {
      setDetail({ kind: 'loading', id })
      setReply('')
      sent.current = null
    }
    try {
      const item = await loadMessage(id)
      if (current.current === id) setDetail({ kind: 'ok', item })
    } catch (err) {
      if (current.current === id) setDetail({ kind: 'problem', id, problem: readProblem(err) })
    }
  }, [])

  const close = () => {
    current.current = null
    setDetail({ kind: 'none' })
  }

  useEffect(() => {
    void readList()
  }, [readList])

  const afterGone = (text: string) => {
    setNotice({ tone: 'warn', text })
    close()
    void readList()
  }

  const onSend = async (toPatient: boolean) => {
    if (detail.kind !== 'ok' || busy) return
    const id = detail.item.id
    const body = `${id}:${toPatient}:${reply.trim()}`
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setNotice(null)
    const outcome = await sendReply(id, reply, toPatient, sent.current.key)
    setBusy(false)
    // The user moved on to another message: nothing on the new one changes.
    if (current.current !== id) return
    if (outcome.kind === 'done') {
      setNotice({ tone: 'info', text: toPatient ? 'Reply sent to the patient.' : 'Staff note added.' })
      setReply('')
      sent.current = null
      void open(id, true)
      return
    }
    if (!keepsKey(outcome)) sent.current = null
    if (outcome.kind === 'not-found' || outcome.kind === 'conflict') afterGone(actionProblem(outcome, 'reply'))
    else setNotice({ tone: outcome.kind === 'error' ? 'crit' : 'warn', text: actionProblem(outcome, 'reply') })
  }

  const onDone = async () => {
    if (detail.kind !== 'ok' || busy) return
    const id = detail.item.id
    setBusy(true)
    setNotice(null)
    const outcome = await markDone(id)
    setBusy(false)
    if (current.current !== id) {
      if (outcome.kind === 'done') void readList()
      return
    }
    if (outcome.kind === 'done') {
      setNotice({ tone: 'info', text: 'Message marked done.' })
      close()
      void readList()
      return
    }
    if (outcome.kind === 'not-found' || outcome.kind === 'conflict') afterGone(actionProblem(outcome, 'done'))
    else setNotice({ tone: outcome.kind === 'error' ? 'crit' : 'warn', text: actionProblem(outcome, 'done') })
  }

  return (
    <StaffMessagesView
      list={list}
      detail={detail}
      filter={filter}
      notice={notice}
      busy={busy}
      reply={reply}
      onFilter={setFilter}
      onRetry={() => void readList()}
      onOpen={(id) => void open(id)}
      onBack={close}
      onReply={setReply}
      onSend={(toPatient) => void onSend(toPatient)}
      onDone={() => void onDone()}
    />
  )
}
