/**
 * S-09-03 · Orders with the API (shri-health/labOrders.ts), behind VITE_FEATURE_LAB_ORDERS. The
 * route's `:id` is the visit's ID; the list is that visit's lab orders, drafts included, newest
 * first. Open orders first; cancelled ones stay visible, folded, with their reason. A restricted
 * chart says "Restricted chart"; a role without `orders:read` sees no orders at all. Never sample
 * data, and nothing is shown from a failed call.
 */
import { ClipboardList, Lock, Plus, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { formatClinicDateTime } from '../../../shri-health/format'
import {
  PRIORITY_LABELS,
  TRACKING_LABELS,
  loadVisitOrders,
  orderRights,
  problemText,
  type OrderRights,
  type OrderView,
  type VisitOrders,
} from '../../../shri-health/labOrders'
import { ScreenFrame } from '../app/ScreenFrame'
import { cn } from '../lib/cn'
import type { Tone } from '../mocks/types'
import { Disclosure } from '../ui/Disclosure'
import { EmptyState } from '../ui/EmptyState'
import { Card, Pill, PillTag } from '../ui/primitives'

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
export function RealOrdersPage({ loadOrders = loadVisitOrders, rights = orderRights() }: { loadOrders?: (encounterId: string) => Promise<VisitOrders>; rights?: OrderRights }) {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const [state, setState] = useState<VisitOrders | null>(null)

  const load = useCallback(async () => {
    setState(null)
    setState(await loadOrders(id))
  }, [id, loadOrders])
  useEffect(() => {
    void load()
  }, [load])

  const basket = `/encounter/${id}/orders/new`
  const frame = (sub: string, body: ReactNode, withNew = false) => (
    <ScreenFrame
      screenId="S-09-03"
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
          <Pill variant="control" size="md" icon={RotateCw} onClick={() => void load()}>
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
        </span>
        <span className="flex flex-wrap gap-x-[8px] text-[12px] text-sh-text-3">
          {o.orderedAt && <span>{formatClinicDateTime(o.orderedAt)}</span>}
          {o.orderedBy && <span>{o.orderedBy}</span>}
          {o.performerName && <span>{o.performerName}</span>}
        </span>
        {o.reason && <span className="block text-[12px] text-sh-text-2">Reason: {o.reason}</span>}
        {o.cancelReason && <span className="block text-[12px] text-sh-text-2">Cancelled: {o.cancelReason}</span>}
      </span>
    </li>
  )

  return frame(
    sub,
    <>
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
      {cancelled.length > 0 && (
        <Disclosure label="cancelled" count={cancelled.length}>
          <Card className="p-[8px]">
            <ul aria-label="Cancelled orders on this visit" className="flex flex-col">
              {cancelled.map(row)}
            </ul>
          </Card>
        </Disclosure>
      )}
    </>,
    true,
  )
}
