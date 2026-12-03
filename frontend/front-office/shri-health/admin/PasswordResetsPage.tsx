// SHRI_HEALTH: Administration > Password resets (#85): the administrator approves or declines the
// pending "Forgot password?" requests from staff and patients. Approve asks for confirmation first;
// decline takes a reason from the contract's fixed list. The tab needs password-resets:read; Approve
// and Decline need password-resets:approve. Front office styling only. The view draws from its props
// and never calls the API; the page wires it to the generated client (#459), or to synthetic
// requests on the development preview only.
import { KeyRound } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { Alert } from '../../src/components/ui/Alert'
import { Badge } from '../../src/components/ui/Badge'
import { Button } from '../../src/components/ui/Button'
import { Card, CardBody, CardHeader } from '../../src/components/ui/Card'
import { Modal } from '../../src/components/ui/Modal'
import { ResponsiveTable, type Column } from '../../src/components/ui/ResponsiveTable'
import { SelectField } from '../../src/pages/register/fields'
import type { PasswordResetDeclineReason } from '../../../src/api/generated/model'
import { when } from './format'
import { APPROVE_PERMISSION, connected, DECLINE_REASONS, decisionProblem, devPreviewOn, type DecisionOutcome, type ListOutcome, type PasswordResetHandlers, type ResetRequestRow } from './passwordResets'
import { useAdminAccess } from './access'
import { previewResetHandlers } from './passwordResetsPreview'

export type ListState = { kind: 'loading' } | ListOutcome

/** A message above the list after a decision: what happened, in the tone it deserves. */
export interface Notice {
  tone: 'stable' | 'warning' | 'critical'
  text: string
}

/** The open dialog: confirming an approval, or declining with a reason. */
export type Dialog = { kind: 'approve'; row: ResetRequestRow } | { kind: 'decline'; row: ResetRequestRow } | null

export interface PasswordResetsViewProps {
  list: ListState
  notice: Notice | null
  dialog: Dialog
  busy: boolean
  /** A 422 on the decline reason, shown on the field. */
  reasonError: string | null
  /** password-resets:approve: without it the list is read-only (no Approve or Decline). */
  mayDecide: boolean
  onRetry: () => void
  onAsk: (dialog: Exclude<Dialog, null>) => void
  onCancel: () => void
  onApprove: (row: ResetRequestRow) => void
  onDecline: (row: ResetRequestRow, reasonCode: PasswordResetDeclineReason) => void
}

function columns(onAsk: PasswordResetsViewProps['onAsk'], mayDecide: boolean): Column<ResetRequestRow>[] {
  const all: Column<ResetRequestRow>[] = [
    { key: 'name', header: 'Name', mobile: 'title', cell: (r) => <span className="font-medium text-ink">{r.displayName}</span> },
    { key: 'realm', header: 'Signs in to', mobile: 'subtitle', cell: (r) => <Badge tone={r.realm === 'staff' ? 'info' : 'teal'}>{r.realm === 'staff' ? 'Staff' : 'Patient portal'}</Badge> },
    { key: 'asked', header: 'Asked with', cell: (r) => `${ASKED[r.askedWith.kind]}: ${r.askedWith.display}` },
    { key: 'requested', header: 'Requested', cell: (r) => <span className="tabular-nums">{when(r.requestedAt)}</span> },
    { key: 'expires', header: 'Expires', cell: (r) => <span className="tabular-nums">{when(r.expiresAt)}</span> },
    {
      key: 'actions',
      header: <span className="sr-only">Actions</span>,
      mobile: 'actions',
      cell: (r) => (
        <span className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => onAsk({ kind: 'approve', row: r })} aria-label={`Approve the reset for ${r.displayName}`}>
            Approve
          </Button>
          <Button size="sm" variant="outline" onClick={() => onAsk({ kind: 'decline', row: r })} aria-label={`Decline the reset for ${r.displayName}`}>
            Decline
          </Button>
        </span>
      ),
    },
  ]
  return mayDecide ? all : all.filter((c) => c.key !== 'actions')
}

const ASKED: Record<ResetRequestRow['askedWith']['kind'], string> = { username: 'Username', email: 'Email', mobile: 'Mobile' }

export function PasswordResetsView(props: PasswordResetsViewProps) {
  const { list, notice, dialog, busy, reasonError, mayDecide, onRetry, onAsk, onCancel, onApprove, onDecline } = props
  const [reason, setReason] = useState('')
  const noticeRef = useRef<HTMLDivElement>(null)
  // After a decision the notice takes focus, so keyboard and screen-reader users land on the result.
  // The dialog keeps the page inert until its closing animation ends (and the button that opened it
  // may be gone with its row), so focus moves once the dialog has left, within about a second.
  useEffect(() => {
    if (!notice || dialog) return
    let frame = 0
    let tries = 0
    const focusWhenClosed = () => {
      if (document.querySelector('[role="dialog"]') && tries++ < 60) {
        frame = requestAnimationFrame(focusWhenClosed)
        return
      }
      noticeRef.current?.focus()
    }
    focusWhenClosed()
    return () => cancelAnimationFrame(frame)
  }, [notice, dialog])
  // A new decline starts with no reason chosen.
  useEffect(() => {
    if (dialog?.kind === 'decline') setReason('')
  }, [dialog])

  let body
  if (list.kind === 'loading') {
    body = (
      <p role="status" className="text-sm text-ink-muted">
        Reading the requests…
      </p>
    )
  } else if (list.kind === 'forbidden') {
    body = <Alert tone="warning" title="Your account can't see password reset requests." />
  } else if (list.kind === 'rate-limited' || list.kind === 'error') {
    body = (
      <div className="space-y-3">
        <Alert tone={list.kind === 'error' ? 'critical' : 'warning'} title={list.kind === 'error' ? "Couldn't read the requests." : 'Too many reads. Wait a few minutes, then try again.'} />
        <Button variant="outline" onClick={onRetry}>
          Try again
        </Button>
      </div>
    )
  } else if (list.items.length === 0) {
    body = <p className="text-sm text-ink-muted">No requests are waiting.</p>
  } else {
    body = <ResponsiveTable rows={list.items} columns={columns(onAsk, mayDecide)} rowKey={(r) => r.id} caption="Password reset requests waiting for a decision" />
  }

  return (
    <Card>
      <CardHeader icon={KeyRound} title="Password resets" subtitle="Requests from staff and patients who forgot their password. Approving one has the sign-in service email them a link to set a new password; requests expire after 24 hours." />
      <CardBody className="space-y-4">
        <div ref={noticeRef} tabIndex={-1} aria-live="polite" className="outline-none">
          {notice ? <Alert tone={notice.tone} title={notice.text} /> : null}
        </div>
        {body}
      </CardBody>

      <Modal
        open={dialog?.kind === 'approve'}
        onClose={busy ? undefined : onCancel}
        title="Approve this password reset?"
        description={dialog?.kind === 'approve' ? `${dialog.row.displayName} will get an email from the sign-in service with a link to set a new password. Check who is asking before you approve.` : undefined}
        footer={
          <>
            <Button variant="outline" onClick={onCancel} disabled={busy}>
              Cancel
            </Button>
            <Button loading={busy} onClick={() => dialog?.kind === 'approve' && onApprove(dialog.row)}>
              Approve
            </Button>
          </>
        }
      />

      <Modal
        open={dialog?.kind === 'decline'}
        onClose={busy ? undefined : onCancel}
        title="Decline this password reset?"
        description={dialog?.kind === 'decline' ? `${dialog.row.displayName} will see that the request was declined. Choose why; the reason is recorded with the decision.` : undefined}
        footer={
          <>
            <Button variant="outline" onClick={onCancel} disabled={busy}>
              Cancel
            </Button>
            <Button variant="danger" loading={busy} disabled={!reason} onClick={() => dialog?.kind === 'decline' && reason && onDecline(dialog.row, reason as PasswordResetDeclineReason)}>
              Decline
            </Button>
          </>
        }
      >
        <SelectField id="password-reset-reason" name="reason" label="Reason" required value={reason} onChange={setReason} placeholder="Choose a reason" options={DECLINE_REASONS} error={reasonError ?? undefined} />
      </Modal>
    </Card>
  )
}

/** The page: reads the list and makes decisions through `handlers`. */
export function PasswordResetsPanel({ handlers, mayDecide }: { handlers: PasswordResetHandlers; mayDecide: boolean }) {
  const [list, setList] = useState<ListState>({ kind: 'loading' })
  const [notice, setNotice] = useState<Notice | null>(null)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [busy, setBusy] = useState(false)
  const [reasonError, setReasonError] = useState<string | null>(null)

  const load = useCallback(() => handlers.list().then(setList, () => setList({ kind: 'error' })), [handlers])
  useEffect(() => {
    void load()
  }, [load])

  function retry() {
    setList({ kind: 'loading' })
    void load()
  }

  function settle(row: ResetRequestRow, outcome: DecisionOutcome, done: string) {
    setBusy(false)
    if (outcome.kind === 'invalid') {
      setReasonError(decisionProblem(outcome).text)
      return
    }
    setDialog(null)
    if (outcome.kind === 'done') {
      setList((current) => (current.kind === 'ok' ? { kind: 'ok', items: current.items.filter((r) => r.id !== row.id) } : current))
      setNotice({ tone: 'stable', text: done })
      return
    }
    const problem = decisionProblem(outcome)
    setNotice({ tone: outcome.kind === 'error' ? 'critical' : 'warning', text: problem.text })
    if (problem.reload) void load()
  }

  function decide(row: ResetRequestRow, run: () => Promise<DecisionOutcome>, done: string) {
    setBusy(true)
    setReasonError(null)
    run().then(
      (outcome) => settle(row, outcome, done),
      () => settle(row, { kind: 'error' }, done),
    )
  }

  return (
    <PasswordResetsView
      list={list}
      notice={notice}
      dialog={dialog}
      busy={busy}
      reasonError={reasonError}
      mayDecide={mayDecide}
      onRetry={retry}
      onAsk={(d) => {
        setReasonError(null)
        setDialog(d)
      }}
      onCancel={() => setDialog(null)}
      onApprove={(row) => decide(row, () => handlers.approve(row), `Approved. ${row.displayName} will get an email with a link to set a new password.`)}
      onDecline={(row, reasonCode) => decide(row, () => handlers.decline(row, reasonCode), `Declined. ${row.displayName} will see that the request was declined.`)}
    />
  )
}

/** The admin area's section on the API (#459); the development preview uses synthetic requests. */
export function PasswordResetsPage() {
  const { permissions } = useAdminAccess()
  // Approve and Decline need password-resets:approve; the list alone needs password-resets:read (the tab's gate).
  const mayDecide = (permissions?.has(APPROVE_PERMISSION) ?? false) || (import.meta.env.DEV && devPreviewOn())
  // `import.meta.env.DEV` is false in every production build, so the preview and its synthetic
  // requests are left out of the bundle.
  const [handlers] = useState<PasswordResetHandlers>(() => (import.meta.env.DEV && devPreviewOn() ? previewResetHandlers() : connected))
  return <PasswordResetsPanel handlers={handlers} mayDecide={mayDecide} />
}
