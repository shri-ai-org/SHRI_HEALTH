/**
 * S-09-03 · Orders with the API (shri-health/labOrders.ts), behind VITE_FEATURE_LAB_ORDERS. The
 * route's `:id` is the visit's ID; the list is that visit's lab orders, drafts included, newest
 * first. Open orders first; cancelled ones stay visible, folded, with their reason. A restricted
 * chart says "Restricted chart"; a role without `orders:read` sees no orders at all. Never sample
 * data, and nothing is shown from a failed call. With VITE_FEATURE_NURSE_COMMUNICATION the visit's
 * nurse instructions show below the orders (NurseInstructionsCard, #635 W3).
 */
import { ClipboardList, Info, Lock, Plus, RotateCw, Send, Sparkles, XCircle } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { formatClinicDateTime } from '../../../shri-health/format'
import {
  PRIORITY_LABELS,
  TRACKING_LABELS,
  cancelReasonText,
  cancelSignedOrder,
  cancellable,
  loadVisitOrders,
  readOrder,
  signOrder,
  suggestedDraftIds,
  warmPatient,
  orderRights,
  problemText,
  type ChangeOutcome,
  type OrderProblem,
  type OrderRead,
  type OrderRights,
  type OrderView,
  type VisitOrders,
} from '../../../shri-health/labOrders'
import { patientByAnyId } from '../../../shri-health/kit'
import { nurseCommOn } from '../../../shri-health/nurseCommunications'
import { ScreenFrame } from '../app/ScreenFrame'
import { cn } from '../lib/cn'
import { CANCEL_REASONS } from '../logic/orders'
import type { Tone } from '../mocks/types'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Disclosure } from '../ui/Disclosure'
import { EmptyState } from '../ui/EmptyState'
import { Select } from '../ui/forms'
import { Card, Icon, Pill, PillTag } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import { NurseInstructionsCard } from './NurseInstructionsCard'

const TRACKING_TONES: Record<OrderView['tracking'], Tone> = {
  draft: 'pend',
  ordered: 'neu',
  sent: 'neu',
  received: 'neu',
  resulted: 'norm',
  cancelled: 'neu',
  error: 'crit',
}

/** The data layer and the role's rights are passed in by tests; the app uses the real ones. */
export interface OrdersData {
  loadOrders: (encounterId: string) => Promise<VisitOrders>
  read: (orderId: string) => Promise<OrderRead>
  sign: (orderId: string, etag: string, idempotencyKey: string) => Promise<ChangeOutcome>
  cancel: (orderId: string, etag: string, reason: string, idempotencyKey: string) => Promise<ChangeOutcome>
}
const REAL: OrdersData = { loadOrders: loadVisitOrders, read: readOrder, sign: signOrder, cancel: cancelSignedOrder }
const MAX_REASON = 500

/** A change the clinician is confirming: the order as read, its version and the request's key. */
interface Pending {
  order: OrderView
  etag: string
  key: string
}

export function RealOrdersPage({
  data = REAL,
  rights = orderRights(),
  nurse = nurseCommOn(),
}: {
  data?: OrdersData
  rights?: OrderRights
  /** Nurse instructions on the visit (#635 W3, VITE_FEATURE_NURSE_COMMUNICATION). */
  nurse?: boolean
}) {
  const { loadOrders } = data
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const [state, setState] = useState<VisitOrders | null>(null)
  const [signing, setSigning] = useState<Pending | null>(null)
  const [dialogText, setDialogText] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [cancelling, setCancelling] = useState<Pending | null>(null)
  const [choice, setChoice] = useState<string>(CANCEL_REASONS[0] ?? '')
  const [note, setNote] = useState('')
  // The key of the cancel request last sent, with the body it was sent for; a retry of the same body reuses it.
  const cancelSent = useRef<{ body: string; key: string } | null>(null)

  const load = useCallback(async () => {
    setState(null)
    const next = await loadOrders(id)
    if (next.kind === 'ok') await warmPatient(next.patientId)
    setState(next)
  }, [id, loadOrders])
  useEffect(() => {
    void load()
  }, [load])

  const basket = `/encounter/${id}/orders/new`
  const frame = (sub: string, body: ReactNode, withNew = false) => (
    <ScreenFrame
      screenId="S-09-03"
      patient={state?.kind === 'ok' ? patientByAnyId(state.patientId) : undefined}
      heading="Orders"
      sub={sub}
      actions={
        withNew &&
        rights.draft && (
          <Pill variant="primary" size="xl" icon={Plus} iconSize={17} onClick={() => navigate(basket)}>
            New order
          </Pill>
        )
      }
    >
      <div className="flex max-w-[896px] flex-col gap-[16px]">{body}</div>
    </ScreenFrame>
  )

  if (state === null) return frame('Loading…', <p className="text-[13px] text-sh-text-2" role="status">Loading orders…</p>)

  if (state.kind === 'problem') {
    const p = state.problem
    if (p.kind === 'restricted')
      return frame(
        '',
        <Card title="Restricted chart">
          <p className="flex items-center gap-[8px] text-[13px] text-sh-text-2">
            <Lock size={14} aria-hidden /> Open the patient's chart with break-glass access to see its orders.
          </p>
        </Card>,
      )
    if (p.kind === 'forbidden') return frame('', <p className="text-[13px] text-sh-text-2">Orders aren't available for your role.</p>)
    return frame(
      '',
      <Card>
        <div role="alert" className="flex flex-wrap items-center gap-[12px] text-[13px] text-sh-text">
          <span className="flex-1">{problemText(p)}</span>
          <Pill variant="control" size="xl" icon={RotateCw} onClick={() => void load()}>
            Try again
          </Pill>
        </div>
      </Card>,
    )
  }

  const open = state.orders.filter((o) => o.tracking !== 'cancelled')
  const cancelled = state.orders.filter((o) => o.tracking === 'cancelled')
  const drafts = open.filter((o) => o.tracking === 'draft').length
  const sub = `${open.length} open${drafts > 0 ? ` · ${drafts} not signed` : ''}${cancelled.length > 0 ? ` · ${cancelled.length} cancelled` : ''}`

  /** Reads the order first: the dialog signs exactly that version. */
  const startSign = async (o: OrderView) => {
    setNotice(null)
    const r = await data.read(o.id)
    if (r.kind === 'problem') {
      setNotice(problemText(r.problem))
      return
    }
    setDialogText(null)
    setSigning({ order: r.order, etag: r.etag, key: crypto.randomUUID() })
  }

  const afterRefusal = async (p: OrderProblem, pending: Pending) => {
    if (p.kind === 'stale') {
      const again = await data.read(pending.order.id)
      if (again.kind === 'ok') {
        setSigning({ order: again.order, etag: again.etag, key: crypto.randomUUID() })
        setDialogText('This draft changed since you opened it. Check it again below, then sign.')
        return
      }
      p = again.problem
    }
    if (p.kind === 'not-a-draft' || p.kind === 'not-found') {
      setSigning(null)
      setNotice(problemText(p))
      void load()
      return
    }
    setDialogText(problemText(p))
  }

  const confirmSign = async () => {
    if (!signing || busy) return
    setBusy(true)
    const out = await data.sign(signing.order.id, signing.etag, signing.key)
    setBusy(false)
    if (out.kind === 'done') {
      setSigning(null)
      setNotice(`Signed and sent: ${out.order.display}.`)
      void load()
      return
    }
    await afterRefusal(out.problem, signing)
  }

  const startCancel = async (o: OrderView) => {
    setNotice(null)
    const r = await data.read(o.id)
    if (r.kind === 'problem') {
      setNotice(problemText(r.problem))
      return
    }
    setDialogText(null)
    setChoice(CANCEL_REASONS[0] ?? '')
    setNote('')
    cancelSent.current = null
    setCancelling({ order: r.order, etag: r.etag, key: '' })
  }

  const reason = cancelReasonText(choice, note)
  const reasonTooLong = reason.length > MAX_REASON

  const confirmCancel = async () => {
    if (!cancelling || busy || reasonTooLong) return
    const body = `${cancelling.etag}\n${reason}`
    if (cancelSent.current?.body !== body) cancelSent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    const out = await data.cancel(cancelling.order.id, cancelling.etag, reason, cancelSent.current.key)
    setBusy(false)
    if (out.kind === 'done') {
      setCancelling(null)
      setNotice(`Cancelled: ${out.order.display}. The lab is told.`)
      void load()
      return
    }
    const p = out.problem
    if (p.kind === 'stale') {
      const again = await data.read(cancelling.order.id)
      if (again.kind === 'ok' && !cancellable(again.order)) {
        setCancelling(null)
        setNotice(problemText({ kind: 'not-a-draft' }))
        void load()
        return
      }
      if (again.kind === 'ok') {
        setCancelling({ order: again.order, etag: again.etag, key: '' })
        setDialogText('This order changed since you opened it. Check it again below, then cancel.')
        return
      }
      setDialogText(problemText(again.problem))
      return
    }
    if (p.kind === 'not-a-draft' || p.kind === 'not-found') {
      setCancelling(null)
      setNotice(problemText(p))
      void load()
      return
    }
    setDialogText(problemText(p))
  }

  // Drafts this tab made from the assistant's suggestions: the doctor reviews them before signing.
  const suggested = suggestedDraftIds()

  const row = (o: OrderView, i: number) => (
    <li key={o.id} className={cn('flex flex-wrap items-center gap-x-[12px] gap-y-[6px] px-[10px] py-[10px]', i > 0 && 'border-t border-sh-line')}>
      <span className="min-w-0 flex-1 basis-[240px]">
        <span className="flex flex-wrap items-center gap-[8px]">
          <span className="text-[15px] font-semibold text-sh-text">{o.display}</span>
          {o.priority !== 'routine' && (
            <PillTag tone={o.priority === 'stat' ? 'crit' : 'warn'} size="xs" className="font-semibold">
              {PRIORITY_LABELS[o.priority]}
            </PillTag>
          )}
          <PillTag tone={TRACKING_TONES[o.tracking]} size="xs">
            {TRACKING_LABELS[o.tracking]}
          </PillTag>
          {o.tracking === 'draft' && suggested.has(o.id) && (
            <PillTag tone="pend" size="xs" icon={Sparkles}>
              Suggested by the assistant
            </PillTag>
          )}
        </span>
        <span className="flex flex-wrap gap-x-[8px] text-[12px] text-sh-text-3">
          {o.orderedAt && <span>{formatClinicDateTime(o.orderedAt)}</span>}
          {o.orderedBy && <span>{o.orderedBy}</span>}
          {o.performerName && <span>{o.performerName}</span>}
        </span>
        {o.reason && <span className="block text-[12px] text-sh-text-2">Reason: {o.reason}</span>}
        {o.cancelReason && <span className="block text-[12px] text-sh-text-2">Cancelled: {o.cancelReason}</span>}
      </span>
      {rights.cancel && cancellable(o) && (
        <Pill variant="control" size="xl" icon={XCircle} aria-label={`Cancel ${o.display}`} onClick={() => void startCancel(o)}>
          Cancel order
        </Pill>
      )}
      {o.tracking === 'draft' && rights.sign && (
        <Pill variant="primary" size="xl" icon={Send} aria-label={`Sign and send ${o.display}`} onClick={() => void startSign(o)}>
          Sign and send
        </Pill>
      )}
    </li>
  )

  return frame(
    sub,
    <>
      {notice && (
        <p role="status" className="text-[13px] text-sh-text">
          {notice}
        </p>
      )}
      <Card className="p-[8px]">
        {open.length === 0 ? (
          <EmptyState
            icon={ClipboardList}
            why="No orders on this visit yet."
            action={
              rights.draft && (
                <Pill variant="primary" size="md" onClick={() => navigate(basket)}>
                  New order
                </Pill>
              )
            }
          />
        ) : (
          <ul aria-label="Orders on this visit" className="flex flex-col">
            {open.map(row)}
          </ul>
        )}
      </Card>
      {nurse && <NurseInstructionsCard patientId={state.patientId} encounterId={id} />}
      {cancelled.length > 0 && (
        <Disclosure label="cancelled" count={cancelled.length}>
          <Card className="p-[8px]">
            <ul aria-label="Cancelled orders on this visit" className="flex flex-col">
              {cancelled.map(row)}
            </ul>
          </Card>
        </Disclosure>
      )}
      <ConfirmDialog
        open={signing !== null}
        title={`Sign and send ${signing?.order.display ?? ''}?`}
        consequence={`The order is signed as shown here and sent to ${signing?.order.performerName ?? 'the lab'}. A signed order can be cancelled, not edited.`}
        confirmLabel={busy ? 'Signing…' : 'Sign and send'}
        confirmDisabled={busy}
        onConfirm={() => void confirmSign()}
        onCancel={() => {
          setSigning(null)
          setDialogText(null)
        }}
      >
        {signing && (
          <div className="flex flex-col gap-[6px] text-[13px] text-sh-text-2">
            <span>Priority: {PRIORITY_LABELS[signing.order.priority]}</span>
            {signing.order.reason && <span>Reason: {signing.order.reason}</span>}
            {dialogText && (
              <p role="alert" className="text-sh-text">
                {dialogText}
              </p>
            )}
          </div>
        )}
      </ConfirmDialog>
      <ConfirmDialog
        open={cancelling !== null}
        title={`Void ${cancelling?.order.display ?? ''}?`}
        consequence="The order is cancelled, not deleted. It stays visible with your reason recorded against it, and the lab is told."
        confirmLabel={busy ? 'Cancelling…' : 'Void this order'}
        confirmDisabled={busy || reasonTooLong}
        tone="destructive"
        onConfirm={() => void confirmCancel()}
        onCancel={() => {
          setCancelling(null)
          setDialogText(null)
        }}
      >
        <div className="flex flex-col gap-[12px]">
          <Select value={choice} onChange={(e) => setChoice(e.target.value)} aria-label="Cancellation reason">
            {CANCEL_REASONS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </Select>
          <VoiceField id="cancel-lab-order-note" label="Anything to add" mic="flag" rows={2} value={note} onChange={setNote} maxLength={MAX_REASON - choice.length - 2} placeholder="Anything to add…" />
          {reasonTooLong && <p className="text-[12px] text-sh-crit-fg">The reason is too long: at most {MAX_REASON} characters.</p>}
          {dialogText && (
            <p role="alert" className="text-[13px] text-sh-text">
              {dialogText}
            </p>
          )}
          <p className="flex items-start gap-[8px] text-[12px] text-sh-text-3">
            <Icon icon={Info} size={13} className="mt-[2px] shrink-0" />A reason is required, and the record keeps both the order and the cancellation.
          </p>
        </div>
      </ConfirmDialog>
    </>,
    true,
  )
}
