/**
 * The consultation page's Prescriptions and Orders cards (#635 Stage 2 part 2, the approved stopgap,
 * Vimal 7938559955): each lists the visit's drafts and opens the existing screen to add, change or
 * sign them. Behind VITE_FEATURE_INLINE_DRAFTS (off by default) the Prescriptions card does all of it in
 * place, signing included, and never leaves the visit (InlineRx.tsx; Vimal's live test, 28 Dec).
 * The Orders card does the same for lab orders: search a test, pick the priority, add a draft, accept
 * or reject the AI's order suggestions; signing and sending stay on the Orders screen.
 */
import { ExternalLink, FlaskConical, ListPlus, Lock, Pill as PillIcon, RotateCcw, type LucideIcon } from 'lucide-react'
import { Component, Suspense, useEffect, useId, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import { newIdempotencyKey } from '../../../../src/api/client'
import type { Order, Prescription } from '../../../../src/api/generated/model'
import { cardId, type VisitCard } from '../../../shri-health/beforeSigning'
import { draftOrder, orderRights, PRIORITY_LABELS, problemText, searchLabTests, type LabTest } from '../../../shri-health/labOrders'
import { orderSetsOn } from '../../../shri-health/orderSets'
import { conceptText } from '../../../shri-health/overview'
import { forget } from '../../../shri-health/resource'
import { ordersKey, prescriptionsKey, readDraftOrders, readDraftPrescriptions, type Drafts } from '../../../shri-health/visitDrafts'
import { inlineDraftsOn } from '../../../shri-health/visitSuggestions'
import { Icon, Pill } from '../ui/primitives'
import { InlinePrescriptions } from './InlineRx'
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

function Orders({ patientId, encounterId, readOnly }: { patientId: string; encounterId: string; readOnly: boolean }) {
  const navigate = useNavigate()
  const drafts = readDraftOrders(patientId, encounterId)
  return (
    <>
      <List<Order> drafts={drafts} none="No draft orders for this visit."
        line={(o) => o.display}
        openLabel="Open orders" onOpen={() => navigate(`/encounter/${encounterId}/orders`)} />
      {!drafts.denied && <MoreOrders encounterId={encounterId} readOnly={readOnly} />}
    </>
  )
}

/** Order sets and the search across imaging and referrals live on New order (#635 W2); the card
 *  opens it in one click (Vimal's audit, #85 8017699378). With order sets off, New order is the lab
 *  search the card already has, so nothing is added. */
function MoreOrders({ encounterId, readOnly }: { encounterId: string; readOnly: boolean }) {
  const navigate = useNavigate()
  if (readOnly || !orderSetsOn() || !orderRights().draft) return null
  return (
    <div className="mt-[8px]">
      <Pill variant="control" size="sm" icon={ListPlus} className="max-[1023px]:min-h-[44px]" onClick={() => navigate(`/encounter/${encounterId}/orders/new`)}>
        Order sets, imaging and referrals
      </Pill>
    </div>
  )
}

const PRIORITIES = Object.keys(PRIORITY_LABELS) as Order['priority'][]

/** Lab tests matching the search, after typing pauses; a failed search says so. */
function useLabTests(q: string): { tests: LabTest[]; problem?: string } {
  const [found, setFound] = useState<{ tests: LabTest[]; problem?: string }>({ tests: [] })
  const query = q.trim()
  useEffect(() => {
    if (query.length < 2) {
      setFound({ tests: [] })
      return
    }
    let current = true
    const t = window.setTimeout(() => {
      void searchLabTests(query).then((r) => {
        if (current) setFound(r.kind === 'ok' ? { tests: r.tests.slice(0, 5) } : { tests: [], problem: problemText(r.problem) })
      })
    }, 300)
    return () => {
      current = false
      window.clearTimeout(t)
    }
  }, [query])
  return found
}

/** The visit's draft orders, with a lab-test search to add one in place. */
function InlineOrders({ patientId, encounterId, readOnly }: { patientId: string; encounterId: string; readOnly: boolean }) {
  const navigate = useNavigate()
  const uid = useId()
  const [, setTick] = useState(0)
  const [search, setSearch] = useState('')
  const [priority, setPriority] = useState<Order['priority']>('routine')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [key, setKey] = useState(newIdempotencyKey)
  const { tests, problem: searchProblem } = useLabTests(search)
  const rights = orderRights()
  const mayDraft = rights.draft && !readOnly
  // The Orders screen changes the drafts too: read them again whenever the card comes back.
  useEffect(() => () => forget(ordersKey(encounterId)), [encounterId])
  const drafts = readDraftOrders(patientId, encounterId)
  const reread = () => {
    forget(ordersKey(encounterId))
    setTick((t) => t + 1)
  }
  const add = async (test: LabTest) => {
    setBusy(true)
    setProblem('')
    const r = await draftOrder({ patientId, encounterId, testId: test.id, priority }, key)
    setBusy(false)
    setKey(newIdempotencyKey())
    if (r.kind === 'done') {
      setSearch('')
      reread()
    } else {
      setProblem(r.problem.kind === 'duplicate' ? `${problemText(r.problem)} To order it anyway, give a reason on the Orders screen.` : problemText(r.problem))
    }
  }
  if (drafts.denied) return <p className="inline-flex items-center gap-[6px] text-[13px] text-sh-text-2"><Icon icon={Lock} size={14} />Not available for your role.</p>
  return (
    <>
      {mayDraft && <SuggestionChips encounterId={encounterId} kind="order" onAccepted={reread} />}
      {drafts.items.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">No draft orders for this visit yet.</p>
      ) : (
        <ul className="flex flex-col">
          {drafts.items.map((o) => (
            <li key={o.id} className="flex flex-wrap items-baseline justify-between gap-[8px] border-t border-sh-line py-[8px] text-[13px] first:border-t-0">
              <span className="font-semibold">{o.display}</span>
              <span className="text-[12px] text-sh-text-2">{PRIORITY_LABELS[o.priority]} · draft</span>
            </li>
          ))}
        </ul>
      )}
      {mayDraft && (
        <div className="mt-[10px]">
          <label htmlFor={`${uid}-test`} className="mb-[4px] block text-[12px] font-semibold text-sh-text-2">Add a lab test</label>
          <div className="flex max-w-[440px] gap-[8px]">
            <input id={`${uid}-test`} type="search" autoComplete="off" placeholder="Type 2 or more letters" value={search} className={`${field} min-w-0 flex-1`}
              aria-controls={tests.length > 0 ? `${uid}-tests` : undefined} onChange={(e) => setSearch(e.target.value)} />
            <select aria-label="Priority" value={priority} className={`${field} w-[112px]`} onChange={(e) => setPriority(e.target.value as Order['priority'])}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABELS[p]}</option>)}
            </select>
          </div>
          {tests.length > 0 && (
            <ul id={`${uid}-tests`} aria-label="Matching lab tests" className="mt-[6px] flex max-w-[440px] flex-col gap-[4px]">
              {tests.map((t) => (
                <li key={t.id}>
                  <button type="button" disabled={busy} className="w-full rounded-[10px] px-[10px] py-[6px] text-left text-[13px] text-sh-text hover:bg-sh-hover-strong disabled:opacity-60 max-[1023px]:min-h-[44px]" onClick={() => void add(t)}>
                    {t.name}<span className="ml-[6px] text-[12px] text-sh-text-2">{[t.providerName, t.requiresFasting ? 'fasting' : ''].filter(Boolean).join(' · ')}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {(problem || searchProblem) && <p role="alert" className="mt-[6px] text-[12px] text-sh-warn-fg">{problem || searchProblem}</p>}
        </div>
      )}
      <Pill variant="control" size="sm" icon={ExternalLink} className="mt-[10px] max-[1023px]:min-h-[44px]" onClick={() => navigate(`/encounter/${encounterId}/orders`)}>
        {mayDraft ? 'Sign and send orders' : 'Open orders'}
      </Pill>
      <MoreOrders encounterId={encounterId} readOnly={readOnly} />
    </>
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

/** `readOnly`: the visit is signed, so the card only lists (no adding, no AI chips). */
export function PrescriptionsCard({ encounterId, readOnly = false, onChanged }: { encounterId: string; readOnly?: boolean; onChanged?: () => void }) {
  const rxKey = inlineDraftsOn() ? `rx:${encounterId}` : prescriptionsKey(encounterId)
  useForgetOnUnmount(rxKey)
  return (
    <Frame card="prescriptions" icon={PillIcon} title="Prescriptions">
      <ReadFailed cacheKey={rxKey} what="Prescriptions">
        <Suspense fallback={loading('prescriptions')}>{inlineDraftsOn() ? <InlinePrescriptions encounterId={encounterId} readOnly={readOnly} onChanged={onChanged} /> : <Prescriptions encounterId={encounterId} />}</Suspense>
      </ReadFailed>
    </Frame>
  )
}

export function OrdersCard({ patientId, encounterId, readOnly = false }: { patientId: string; encounterId: string; readOnly?: boolean }) {
  useForgetOnUnmount(ordersKey(encounterId))
  return (
    <Frame card="orders" icon={FlaskConical} title="Orders">
      <ReadFailed cacheKey={ordersKey(encounterId)} what="Orders">
        <Suspense fallback={loading('orders')}>{inlineDraftsOn() ? <InlineOrders patientId={patientId} encounterId={encounterId} readOnly={readOnly} /> : <Orders patientId={patientId} encounterId={encounterId} readOnly={readOnly} />}</Suspense>
      </ReadFailed>
    </Frame>
  )
}
