/**
 * The consultation page's Prescriptions and Orders cards (#635 Stage 2 part 2, the approved stopgap,
 * Vimal 7938559955): each lists the visit's drafts and opens the existing screen to add, change or
 * sign them. The inline editor replaces the buttons on Tue 29.
 */
import { ExternalLink, FlaskConical, Lock, Pill as PillIcon, RotateCcw, type LucideIcon } from 'lucide-react'
import { Component, Suspense, useEffect, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { Order, Prescription } from '../../../../src/api/generated/model'
import { cardId, type VisitCard } from '../../../shri-health/beforeSigning'
import { conceptText } from '../../../shri-health/overview'
import { forget } from '../../../shri-health/resource'
import { ordersKey, prescriptionsKey, readDraftOrders, readDraftPrescriptions, type Drafts } from '../../../shri-health/visitDrafts'
import { Icon, Pill } from '../ui/primitives'

function Frame({ card, icon, title, children }: { card: VisitCard; icon: LucideIcon; title: string; children: ReactNode }) {
  const titleId = `${card}-title`
  return (
    <section id={cardId(card)} tabIndex={-1} aria-labelledby={titleId} className="rounded-[20px] bg-sh-card p-[16px] text-sh-text outline-none">
      <div className="mb-[10px] flex items-center gap-[10px]">
        <span className="grid size-[30px] place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={icon} size={16} /></span>
        <h2 id={titleId} className="text-[14px] font-semibold">{title}</h2>
      </div>
      {children}
    </section>
  )
}

function List<T>({ drafts, none, line, openLabel, onOpen }: { drafts: Drafts<T>; none: string; line: (x: T) => string; openLabel: string; onOpen: () => void }) {
  if (drafts.denied) return <p className="inline-flex items-center gap-[6px] text-[13px] text-sh-text-2"><Icon icon={Lock} size={14} />Not available for your role.</p>
  return (
    <>
      {drafts.items.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">{none}</p>
      ) : (
        <ul className="flex flex-col">
          {drafts.items.map((x, i) => <li key={i} className="border-t border-sh-line py-[6px] text-[13px] first:border-t-0">{line(x)}</li>)}
        </ul>
      )}
      <Pill variant="control" size="sm" icon={ExternalLink} className="mt-[10px] max-[1023px]:min-h-[44px]" onClick={onOpen}>{openLabel}</Pill>
    </>
  )
}

function Prescriptions({ encounterId }: { encounterId: string }) {
  const navigate = useNavigate()
  return (
    <List<Prescription> drafts={readDraftPrescriptions(encounterId)} none="No draft prescriptions for this visit."
      line={(p) => [conceptText(p.medication), p.dosageText].filter(Boolean).join(' · ')}
      openLabel="Open prescriptions" onOpen={() => navigate(`/encounter/${encounterId}/rx`)} />
  )
}

function Orders({ patientId, encounterId }: { patientId: string; encounterId: string }) {
  const navigate = useNavigate()
  return (
    <List<Order> drafts={readDraftOrders(patientId, encounterId)} none="No draft orders for this visit."
      line={(o) => o.display}
      openLabel="Open orders" onOpen={() => navigate(`/encounter/${encounterId}/orders`)} />
  )
}

/** A failed read says so in the card, with Try again, instead of taking down the page. */
class ReadFailed extends Component<{ cacheKey: string; what: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <p role="alert" className="text-[13px] text-sh-warn-fg">
        {this.props.what} could not be loaded.{' '}
        <button type="button" className="inline-flex items-center gap-[4px] font-semibold underline max-[1023px]:min-h-[44px]" onClick={() => { forget(this.props.cacheKey); this.setState({ failed: false }) }}>
          <Icon icon={RotateCcw} size={12} />Try again
        </button>
      </p>
    )
  }
}

const loading = (what: string) => <p className="text-[13px] text-sh-text-2">Reading the {what}…</p>

// The Prescriptions and Orders screens change these lists, so a card read again every time it mounts.
function useForgetOnUnmount(cacheKey: string) {
  useEffect(() => () => forget(cacheKey), [cacheKey])
}

export function PrescriptionsCard({ encounterId }: { encounterId: string }) {
  useForgetOnUnmount(prescriptionsKey(encounterId))
  return (
    <Frame card="prescriptions" icon={PillIcon} title="Prescriptions">
      <ReadFailed cacheKey={prescriptionsKey(encounterId)} what="Prescriptions">
        <Suspense fallback={loading('prescriptions')}><Prescriptions encounterId={encounterId} /></Suspense>
      </ReadFailed>
    </Frame>
  )
}

export function OrdersCard({ patientId, encounterId }: { patientId: string; encounterId: string }) {
  useForgetOnUnmount(ordersKey(encounterId))
  return (
    <Frame card="orders" icon={FlaskConical} title="Orders">
      <ReadFailed cacheKey={ordersKey(encounterId)} what="Orders">
        <Suspense fallback={loading('orders')}><Orders patientId={patientId} encounterId={encounterId} /></Suspense>
      </ReadFailed>
    </Frame>
  )
}
