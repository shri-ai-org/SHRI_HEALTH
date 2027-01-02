import { ChevronRight, Inbox, PenLine, Reply } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import type { PortalMessage, PortalMessageThread, PortalMessageThreadSummary } from '../../../api/generated/model'
import { Alert, Badge, Button, Field, TextInput } from '../../../design-system'
import { cn } from '../../../design-system/lib/cn'
import { usePortalApi } from '../api/portalApi'
import { toProblem, useResource } from '../api/useResource'
import { FailureAlert } from '../FailureAlert'
import { failureText, fieldIssues, focusField, RequestKey, type FieldMap } from '../failures'
import { useClinicTimeZone } from '../clinicZone'
import { portalRedesignOn } from '../features'
import { ActionBar, FormSection } from '../redesign/formKit'
import { Link, useRouter } from '../router'
import { AsyncPanel, ErrorSummary, PageHeader } from '../ui'

/**
 * Messages with the practice on the real API (VITE_FEATURE_PORTAL_MESSAGES): threads
 * instead of the old sample folders. A thread is a `patient-message` inbox item; staff replies sent
 * to the patient appear in it. A closed thread takes no replies: the patient starts a new message.
 */

const SUBJECT_MAX = 200
const BODY_MAX = 4000
const textareaClass = 'w-full rounded-lg border border-border bg-surface-1 px-3.5 py-2.5 text-sm text-ink aria-invalid:border-critical-fg'

/** When a message was sent, in the clinic's zone (D40), 12-hour time. */
function when(instant: string, tz: string | null): string {
  return new Intl.DateTimeFormat('en-US', { timeZone: tz ?? 'UTC', month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }).format(new Date(instant))
}

function StatusBadge({ status }: { status: PortalMessageThreadSummary['status'] }) {
  return status === 'open' ? <Badge tone="primary">Open</Badge> : <Badge tone="neutral">Closed</Badge>
}

function lastFrom(t: PortalMessageThreadSummary): string {
  if (t.lastMessageFrom === 'clinic') return 'Your care team replied'
  if (t.lastMessageFrom === 'patient') return 'You wrote last'
  return ''
}

const NewMessageButton = () => {
  const { navigate } = useRouter()
  return (
    <Button icon={<PenLine aria-hidden="true" size={16} />} onClick={() => navigate('/messages/compose')}>
      New message
    </Button>
  )
}

/** The patient's threads, most recent activity first; one tap opens a thread. */
export function MessageThreadsPage() {
  const api = usePortalApi()
  const tz = useClinicTimeZone()
  const list = useResource(() => api.listMessageThreads(), [])
  return (
    <>
      <PageHeader title="Messages" description="Ask your care team a question. Their replies appear here." back={{ to: '/', label: 'Home' }} actions={<NewMessageButton />} />
      <AsyncPanel resource={list} label="your messages">
        {(threads) =>
          threads.length ? (
            <ul aria-label="Your messages" className="divide-y divide-border-soft overflow-hidden rounded-2xl border border-(--accent-line) bg-surface-1 shadow-card">
              {threads.map((t) => (
                <li key={t.id}>
                  <Link to={`/messages/${t.id}`} className="flex min-h-11 items-center gap-3 px-4 py-3 hover:bg-surface-2 sm:px-5">
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2">
                        {/* The redesign: a conversation where the care team wrote last reads in bold, with a dot. */}
                        {portalRedesignOn() ? (
                          t.status === 'open' && t.lastMessageFrom === 'clinic' ? (
                            <span className="flex items-center gap-2 font-semibold break-words text-(--rd-ink)">
                              <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-(--rd-violet-dot)" />
                              {t.subject}
                              <span className="sr-only">, reply waiting</span>
                            </span>
                          ) : (
                            <span className="font-normal break-words text-(--rd-ink)">{t.subject}</span>
                          )
                        ) : (
                          <span className="font-semibold break-words text-(--accent-text)">{t.subject}</span>
                        )}
                        <StatusBadge status={t.status} />
                      </span>
                      <span className="mt-0.5 block text-sm text-ink-muted">
                        {[lastFrom(t), when(t.lastMessageAt, tz)].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <ChevronRight aria-hidden="true" size={18} className="shrink-0 text-ink-subtle" />
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <div className="flex flex-col items-center gap-3 rounded-2xl border border-(--accent-line) bg-surface-1 px-6 py-10 text-center shadow-card">
              <span className="flex size-12 items-center justify-center rounded-full bg-(--accent-soft) text-(--accent-text)">
                <Inbox aria-hidden="true" size={22} />
              </span>
              <p className="font-semibold text-ink">No messages yet</p>
              <p className="max-w-sm text-sm text-ink-muted">Start one with New message, and your care team's replies will appear here.</p>
            </div>
          )
        }
      </AsyncPanel>
    </>
  )
}

function Bubble({ m, tz }: { m: PortalMessage; tz: string | null }) {
  const mine = m.author === 'patient'
  return (
    <li className={cn('flex', mine ? 'justify-end' : 'justify-start')}>
      <div className={cn('max-w-[min(36rem,100%)] rounded-2xl px-4 py-3', mine ? 'bg-(--accent-soft)' : 'border border-border-soft bg-surface-2')}>
        <p className="text-xs font-semibold text-ink-muted">
          {mine ? 'You' : (m.authorName ?? 'Your care team')}
          <span className="font-normal"> · {when(m.sentAt, tz)}</span>
        </p>
        <p className="mt-1 text-sm leading-relaxed break-words whitespace-pre-line text-ink">{m.body}</p>
      </div>
    </li>
  )
}

/** One thread, oldest message first, with the reply box while it is open. */
export function MessageThreadPage({ threadId }: { threadId: string }) {
  const api = usePortalApi()
  const tz = useClinicTimeZone()
  const thread = useResource(() => api.getMessageThread(threadId), [threadId])
  return (
    <>
      <PageHeader title={thread.status === 'ready' ? thread.data.subject : 'Message'} back={{ to: '/messages', label: 'Messages' }} />
      <AsyncPanel resource={thread} label="this message">
        {(t) => (
          <div className="max-w-3xl space-y-4">
            <ol aria-label="Messages in this conversation" className="space-y-3">
              {t.messages.map((m) => (
                <Bubble key={m.id} m={m} tz={tz} />
              ))}
            </ol>
            {t.status === 'open' ? (
              <ReplyForm thread={t} onReplied={(next) => thread.status === 'ready' && thread.setData(() => next)} onClosed={thread.reload} />
            ) : (
              <Alert tone="info" title="This conversation is closed">
                To ask something else, start a new message.
                <div className="mt-3">
                  <NewMessageButton />
                </div>
              </Alert>
            )}
          </div>
        )}
      </AsyncPanel>
    </>
  )
}

function ReplyForm({ thread, onReplied, onClosed }: { thread: PortalMessageThread; onReplied: (t: PortalMessageThread) => void; onClosed: () => void }) {
  const api = usePortalApi()
  const [key] = useState(() => new RequestKey())
  const [body, setBody] = useState('')
  const [error, setError] = useState<string | undefined>()
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function send(e: FormEvent) {
    e.preventDefault()
    if (!body.trim()) {
      setError('Write your reply')
      return
    }
    setError(undefined)
    setFailure(null)
    setBusy(true)
    try {
      const next = await api.replyToMessageThread(thread.id, body.trim(), key.for(body.trim()))
      key.settle()
      setBody('')
      onReplied(next)
    } catch (err) {
      const p = toProblem(err)
      key.settle(p)
      const [field] = fieldIssues(p, { '/body': { fieldId: 'msg-reply', message: { 'too-long': `Shorten your reply to ${BODY_MAX} characters or fewer` } } })
      if (p.code === 'invalid-state-transition') onClosed()
      else if (field) {
        setError(field.message)
        focusField(field.fieldId)
      } else setFailure(failureText(p))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form noValidate onSubmit={send} className="space-y-3 rounded-2xl border border-(--accent-line) bg-surface-1 p-4 shadow-card sm:p-5">
      {failure ? <FailureAlert title="Reply not sent">{failure} Your reply is still here.</FailureAlert> : null}
      {(() => {
        const field = (
          <Field id="msg-reply" label="Reply" hint={`${body.length} of ${BODY_MAX} characters`} required error={error}>
            {(p) => <textarea {...p} rows={4} maxLength={BODY_MAX} value={body} onChange={(e) => setBody(e.target.value)} className={textareaClass} />}
          </Field>
        )
        const sendButton = (
          <Button type="submit" loading={busy} className="w-full sm:w-auto">
            Send reply
          </Button>
        )
        // The redesign's form kit: a titled section and the action bar; same field and button.
        return portalRedesignOn() ? (
          <>
            <FormSection icon={Reply} tone="blue" title="Your reply">
              {field}
            </FormSection>
            <ActionBar>{sendButton}</ActionBar>
          </>
        ) : (
          <>
            {field}
            <div className="flex justify-end">{sendButton}</div>
          </>
        )
      })()}
    </form>
  )
}

const NEW_MESSAGE_FIELDS: FieldMap = {
  '/subject': { fieldId: 'nm-subject', message: { 'too-short': 'Write a subject of at least 3 characters', 'too-long': `Shorten the subject to ${SUBJECT_MAX} characters or fewer` } },
  '/body': { fieldId: 'nm-body', message: { 'too-long': `Shorten your message to ${BODY_MAX} characters or fewer` } },
}

/** Starts a thread with the practice: a subject and the message; it opens the new thread. */
export function NewMessagePage() {
  const api = usePortalApi()
  const { navigate } = useRouter()
  const [key] = useState(() => new RequestKey())
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [errors, setErrors] = useState<Array<{ fieldId: string; message: string }>>([])
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const err = (id: string) => errors.find((e) => e.fieldId === id)?.message

  async function send(e: FormEvent) {
    e.preventDefault()
    const found: typeof errors = []
    if (subject.trim().length < 3) found.push({ fieldId: 'nm-subject', message: 'Write a subject of at least 3 characters' })
    if (!body.trim()) found.push({ fieldId: 'nm-body', message: 'Write your message' })
    setErrors(found)
    if (found.length) return
    setBusy(true)
    setFailure(null)
    const message = { subject: subject.trim(), body: body.trim() }
    try {
      const thread = await api.createMessage(message, key.for(message))
      navigate(`/messages/${thread.id}`)
    } catch (error) {
      const p = toProblem(error)
      key.settle(p)
      const named = fieldIssues(p, NEW_MESSAGE_FIELDS)
      setErrors(named)
      if (named[0]) focusField(named[0].fieldId)
      else setFailure(failureText(p))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="New message" back={{ to: '/messages', label: 'Messages' }} />
      <div className="max-w-2xl space-y-4">
        <Alert tone="warning" title="Not for emergencies">For a medical emergency, call 911. For urgent symptoms, call the clinic.</Alert>
        <form noValidate onSubmit={send} className="space-y-4 rounded-2xl border border-(--accent-line) bg-surface-1 p-4 shadow-card sm:p-5">
          <ErrorSummary errors={errors} />
          {failure ? <FailureAlert title="Message not sent">{failure} Your message is still here.</FailureAlert> : null}
          {(() => {
            const fields = (
              <>
                <Field id="nm-subject" label="Subject" required error={err('nm-subject')}>
                  {(p) => <TextInput {...p} maxLength={SUBJECT_MAX} value={subject} onChange={(e) => setSubject(e.target.value)} />}
                </Field>
                <Field id="nm-body" label="Message" hint={`${body.length} of ${BODY_MAX} characters`} required error={err('nm-body')}>
                  {(p) => <textarea {...p} rows={8} maxLength={BODY_MAX} value={body} onChange={(e) => setBody(e.target.value)} className={textareaClass} />}
                </Field>
              </>
            )
            const actions = (
              <>
                <Button variant="outline" onClick={() => navigate('/messages')}>
                  Cancel
                </Button>
                <Button type="submit" size="lg" loading={busy}>
                  Send
                </Button>
              </>
            )
            // The redesign's form kit: a titled section and the action bar; same fields and words.
            return portalRedesignOn() ? (
              <>
                <FormSection icon={PenLine} tone="blue" title="Your message">
                  {fields}
                </FormSection>
                <ActionBar>{actions}</ActionBar>
              </>
            ) : (
              <>
                {fields}
                <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">{actions}</div>
              </>
            )
          })()}
        </form>
      </div>
    </>
  )
}
