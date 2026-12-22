/**
 * The consultation page's Prescriptions and Orders cards (#635 Stage 2 part 2, the approved stopgap,
 * Vimal 7938559955): each lists the visit's drafts and opens the existing screen to add, change or
 * sign them. Behind VITE_FEATURE_INLINE_DRAFTS (off by default) the Prescriptions card edits the drafts in
 * place (Vimal's Stage 2 cut, Tue 29): add a drug, set the dose and directions, accept or reject the AI's
 * suggestions; signing, the pharmacy and safety alerts stay on the Prescriptions screen, one click away.
 */
import { ExternalLink, FlaskConical, Lock, Pill as PillIcon, RotateCcw, type LucideIcon } from 'lucide-react'
import { Component, Suspense, useEffect, useId, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { Order, Prescription } from '../../../../src/api/generated/model'
import { cardId, type VisitCard } from '../../../shri-health/beforeSigning'
import { useClinical } from '../../../shri-health/clinical'
import { useFormulary } from '../../../shri-health/formulary'
import { signedInUser } from '../../../shri-health/opd'
import { conceptText } from '../../../shri-health/overview'
import { forget } from '../../../shri-health/resource'
import { ordersKey, prescriptionsKey, readDraftOrders, readDraftPrescriptions, type Drafts } from '../../../shri-health/visitDrafts'
import { inlineDraftsOn } from '../../../shri-health/visitSuggestions'
import { newLine, ROUTE_FREQUENCIES } from '../logic/rx'
import { Icon, Pill } from '../ui/primitives'
import { SuggestionChips } from './SuggestionChips'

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

const field = 'min-h-[36px] rounded-[10px] bg-sh-control px-[10px] text-[13px] text-sh-text max-[1023px]:min-h-[44px]'

/** The visit's prescriptions from the clinical store the Prescriptions screen uses, edited in place. */
function InlinePrescriptions({ encounterId }: { encounterId: string }) {
  const navigate = useNavigate()
  const uid = useId()
  const rx = useClinical((s) => s.rx)
  useClinical((s) => s.prescriptions[encounterId])
  const server = useClinical((s) => s.rxServer)
  const addRxLine = useClinical((s) => s.addRxLine)
  const editRxLine = useClinical((s) => s.editRxLine)
  const [search, setSearch] = useState('')
  const matches = useFormulary(search).slice(0, 5)
  const rec = rx(encounterId)
  const mayPrescribe = signedInUser()?.roles.some((r) => r === 'MD' || r === 'APP') ?? false
  const editable = mayPrescribe && rec.status === 'draft'
  const lines = (rec.added ?? []).filter((l) => !rec.removedLines.includes(l.id))
  const alerts = lines.reduce((n, l) => n + (server[l.id]?.alerts?.filter((a) => !a.override).length ?? 0), 0)
  const add = (drug: string) => {
    if (addRxLine(encounterId, newLine(drug))) setSearch('')
  }
  return (
    <>
      {editable && <SuggestionChips encounterId={encounterId} kind="prescription" onAccepted={() => forget(`rx:${encounterId}`)} />}
      {lines.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">No prescriptions for this visit yet.</p>
      ) : (
        <ul className="flex flex-col">
          {lines.map((l) => {
            const edit = rec.edits?.[l.id] ?? {}
            const dose = edit.dose ?? (l.dose === '—' ? '' : l.dose)
            const how = edit.routeFrequency ?? `${l.route} · ${l.frequency}`
            const pending = l.id.startsWith('pending:')
            return (
              <li key={l.id} className="flex flex-col gap-[6px] border-t border-sh-line py-[8px] text-[13px] first:border-t-0">
                <span className="font-semibold">{l.drug}{pending && <span className="ml-[6px] font-normal text-sh-text-2">Saving…</span>}</span>
                {editable && !pending ? (
                  <div className="flex gap-[8px]">
                    <input aria-label={`Dose for ${l.drug}`} placeholder="Dose, e.g. 500 mg" value={dose} className={`${field} w-[40%] min-w-0 max-w-[180px]`}
                      onChange={(e) => editRxLine(encounterId, l.id, { dose: e.target.value })} />
                    <select aria-label={`Route and frequency for ${l.drug}`} value={ROUTE_FREQUENCIES.includes(how) ? how : ''} className={`${field} min-w-0 flex-1 sm:max-w-[240px]`}
                      onChange={(e) => editRxLine(encounterId, l.id, { routeFrequency: e.target.value })}>
                      <option value="" disabled>Route and frequency</option>
                      {ROUTE_FREQUENCIES.map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                  </div>
                ) : (
                  !pending && <span className="text-sh-text-2">{[dose, how].filter(Boolean).join(' · ')}</span>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {alerts > 0 && <p role="status" className="mt-[8px] rounded-[12px] bg-sh-warn-bg px-[10px] py-[6px] text-[12px] text-sh-warn-fg">{alerts === 1 ? '1 safety alert' : `${alerts} safety alerts`} to review on the Prescriptions screen.</p>}
      {editable && (
        <div className="mt-[10px]">
          <label htmlFor={`${uid}-drug`} className="mb-[4px] block text-[12px] font-semibold text-sh-text-2">Add a drug</label>
          <input id={`${uid}-drug`} type="search" autoComplete="off" placeholder="Type 2 or more letters" value={search} className={`${field} w-full max-w-[440px]`}
            aria-controls={matches.length > 0 ? `${uid}-matches` : undefined} onChange={(e) => setSearch(e.target.value)} />
          {matches.length > 0 && (
            <ul id={`${uid}-matches`} aria-label="Matching drugs" className="mt-[6px] flex max-w-[440px] flex-col gap-[4px]">
              {matches.map((m) => (
                <li key={m.drug}>
                  <button type="button" className="w-full rounded-[10px] px-[10px] py-[6px] text-left text-[13px] text-sh-text hover:bg-sh-hover-strong max-[1023px]:min-h-[44px]" onClick={() => add(m.drug)}>{m.drug}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!mayPrescribe && <p className="mt-[8px] inline-flex items-center gap-[6px] text-[12px] text-sh-text-2"><Icon icon={Lock} size={12} />Only an MD or APP can change prescriptions.</p>}
      <Pill variant="control" size="sm" icon={ExternalLink} className="mt-[10px] max-[1023px]:min-h-[44px]" onClick={() => navigate(`/encounter/${encounterId}/rx`)}>
        {editable ? 'Sign, pharmacy and alerts' : 'Open prescriptions'}
      </Pill>
    </>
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
  const rxKey = inlineDraftsOn() ? `rx:${encounterId}` : prescriptionsKey(encounterId)
  useForgetOnUnmount(rxKey)
  return (
    <Frame card="prescriptions" icon={PillIcon} title="Prescriptions">
      <ReadFailed cacheKey={rxKey} what="Prescriptions">
        <Suspense fallback={loading('prescriptions')}>{inlineDraftsOn() ? <InlinePrescriptions encounterId={encounterId} /> : <Prescriptions encounterId={encounterId} />}</Suspense>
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
