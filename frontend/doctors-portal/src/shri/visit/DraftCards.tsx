/**
 * The visit page's Prescriptions and Orders cards: adding, changing, signing and sending all happen in
 * place (InlineRx.tsx, InlineOrders.tsx). Neither opens another screen (Vimal, 29 Dec).
 */
import { FlaskConical, Pill as PillIcon, RotateCcw, type LucideIcon } from 'lucide-react'
import { Component, Suspense, useEffect, type ReactNode } from 'react'

import { cardId, type VisitCard } from '../../../shri-health/beforeSigning'
import { forget } from '../../../shri-health/resource'
import { Icon } from '../ui/primitives'
import { InlineOrders } from './InlineOrders'
import { InlinePrescriptions } from './InlineRx'
import { SECTION } from './sections'

function Frame({ card, icon, title, children }: { card: VisitCard; icon: LucideIcon; title: string; children: ReactNode }) {
  const titleId = `${card}-title`
  return (
    <section id={cardId(card)} tabIndex={-1} aria-labelledby={titleId} className={`h-full min-w-0 rounded-[20px] bg-sh-card p-[16px] text-sh-text ${SECTION}`}>
      <div className="mb-[10px] flex items-center gap-[10px]">
        <span className="grid size-[30px] place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={icon} size={16} /></span>
        <h2 id={titleId} className="text-[14px] font-semibold">{title}</h2>
      </div>
      {children}
    </section>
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

/** `readOnly`: the visit is signed, so the card only lists (no adding, no AI chips). */
export function PrescriptionsCard({ encounterId, readOnly = false, onChanged }: { encounterId: string; readOnly?: boolean; onChanged?: () => void }) {
  const cacheKey = `rx:${encounterId}`
  // The Prescriptions screen changes this list too, so the card reads it again every time it mounts.
  useEffect(() => () => forget(cacheKey), [cacheKey])
  return (
    <Frame card="prescriptions" icon={PillIcon} title="Prescriptions">
      <ReadFailed cacheKey={cacheKey} what="Prescriptions">
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the prescriptions…</p>}>
          <InlinePrescriptions encounterId={encounterId} readOnly={readOnly} onChanged={onChanged} />
        </Suspense>
      </ReadFailed>
    </Frame>
  )
}

export function OrdersCard({ patientId, encounterId, readOnly = false, onChanged }: { patientId: string; encounterId: string; readOnly?: boolean; onChanged?: () => void }) {
  return (
    <Frame card="orders" icon={FlaskConical} title="Orders">
      <InlineOrders patientId={patientId} encounterId={encounterId} readOnly={readOnly} onChanged={onChanged} />
    </Frame>
  )
}
