// SHRI_HEALTH data layer: a visit's lab orders (#486's API; Thulasi's backend, Minalini's screens).
// Orders belong to a visit: createOrder requires `encounterId`, so the screens stay under
// /encounter/:id/orders. Generated client only; no sample data.
//   loadVisitOrders  ⇐ getEncounter(encounterId) for the patient, then listOrders(patientId, encounterId)
//   readOrder        ⇐ getOrder(orderId): the order and its ETag, the If-Match of the next change
//   searchLabTests   ⇐ listOrderableTests({ q, category: laboratory }): the lab compendium
//   draftOrder       ⇒ createOrder(body, Idempotency-Key): a draft on the visit; 409 duplicate-order
//                      is sent again with `duplicateOverrideReason` when the clinician gives one
//   signOrder        ⇒ signAndSendOrder(orderId, If-Match = the version read, Idempotency-Key)
//   cancelSignedOrder ⇒ cancelOrder(orderId, { reason }, If-Match, Idempotency-Key): signed orders
//                      only
//   removeDraftOrder ⇒ markOrderEnteredInError(orderId, { reason }, If-Match, Idempotency-Key): drafts only
import { ApiError, etagOf } from '../../src/api/client'
import { getEncounter } from '../../src/api/generated/endpoints/encounters/encounters'
import { cancelOrder, createOrder, getOrder, listOrderableTests, listOrders, markOrderEnteredInError, signAndSendOrder } from '../../src/api/generated/endpoints/orders/orders'
import type { Order, OrderCreate, OrderList, OrderableTest, OrderableTestList } from '../../src/api/generated/model'
import { patientByAnyId } from './kit'
import { hasPermission } from './opd'

/** The screens are off unless the build sets VITE_FEATURE_LAB_ORDERS=on. */
export function labOrdersOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_LAB_ORDERS === 'on'
}

/** The visit screen's "Orders" link: only with the flag on and a role that may read orders. */
export function showOrdersLink(on: boolean = labOrdersOn(), may: (permission: string) => boolean = hasPermission): boolean {
  return on && may('orders:read')
}

/** What the signed-in role may do; actions it can't use are hidden. MD and APP: all; RN: draft; MA: read. */
export interface OrderRights {
  draft: boolean
  sign: boolean
  cancel: boolean
}
export function orderRights(may: (permission: string) => boolean = hasPermission): OrderRights {
  return { draft: may('orders:create'), sign: may('orders:sign-and-send'), cancel: may('orders:cancel') }
}

/** Why a call didn't go through, one case per answer the contract defines. */
export type OrderProblem =
  | { kind: 'restricted' } // 403 break-glass-required
  | { kind: 'forbidden' } // 403 permission-denied, csrf-check-failed
  | { kind: 'not-found' } // 404
  | { kind: 'duplicate' } // 409 duplicate-order
  | { kind: 'merged' } // 409 patient-merged
  | { kind: 'not-a-draft'; currentState?: string } // 409 invalid-state-transition
  | { kind: 'in-progress' } // 409 idempotency-request-in-progress
  | { kind: 'stale' } // 412 precondition-failed, 428 precondition-required
  | { kind: 'visit-closed' } // 422 business-rule-violation
  | { kind: 'invalid' } // 400, 422 validation-failed, idempotency-key-reused
  | { kind: 'session-expired' } // 401
  | { kind: 'rate-limited' } // 429
  | { kind: 'unavailable' } // 503: no lab connection, or a service down
  | { kind: 'offline' }
  | { kind: 'error' }

export function orderProblem(err: unknown): OrderProblem {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  if (err.networkError) return { kind: 'offline' }
  switch (err.status) {
    case 401:
      return { kind: 'session-expired' }
    case 403:
      return err.code === 'break-glass-required' ? { kind: 'restricted' } : { kind: 'forbidden' }
    case 404:
      return { kind: 'not-found' }
    case 409: {
      if (err.code === 'duplicate-order') return { kind: 'duplicate' }
      if (err.code === 'patient-merged') return { kind: 'merged' }
      if (err.code === 'idempotency-request-in-progress') return { kind: 'in-progress' }
      const state = (err.problem as { currentState?: unknown }).currentState
      return typeof state === 'string' ? { kind: 'not-a-draft', currentState: state } : { kind: 'not-a-draft' }
    }
    case 412:
    case 428:
      return { kind: 'stale' }
    case 400:
      return { kind: 'invalid' }
    case 422:
      return err.code === 'business-rule-violation' ? { kind: 'visit-closed' } : { kind: 'invalid' }
    case 429:
      return { kind: 'rate-limited' }
    case 503:
      return { kind: 'unavailable' }
    default:
      return { kind: 'error' }
  }
}

/** The words the screens show for each problem. */
export function problemText(p: OrderProblem): string {
  switch (p.kind) {
    case 'restricted':
      return "Restricted chart: open the patient's chart with break-glass access to see its orders."
    case 'forbidden':
      return "Your role can't do this."
    case 'not-found':
      return 'This visit or order was not found.'
    case 'duplicate':
      return 'The same test was ordered for this patient in the last 7 days.'
    case 'merged':
      return "This patient's record was merged into another one. Open the patient again from the search."
    case 'not-a-draft':
      return 'This order has already changed status, so this action no longer applies. The list was read again.'
    case 'in-progress':
      return 'The same request is still being processed. Wait a moment and try again.'
    case 'stale':
      return 'Someone changed this order since you opened it. Reload it to see the current version, then try again.'
    case 'visit-closed':
      return 'This visit is closed, so orders can no longer be added to it.'
    case 'invalid':
      return 'Some details are missing or not valid. Check them and try again.'
    case 'session-expired':
      return 'Your session ended. Sign in again to continue.'
    case 'rate-limited':
      return 'Too many requests. Wait a minute and try again.'
    case 'unavailable':
      return "The lab connection isn't available right now, so nothing was sent. Nothing changed; try again later."
    case 'offline':
      return "Couldn't reach the server. Check your connection and try again."
    case 'error':
      return 'Something went wrong. Try again.'
  }
}

/** One order as the screens show it. */
export interface OrderView {
  id: string
  display: string
  category: Order['category']
  priority: Order['priority']
  status: Order['status']
  tracking: Order['trackingStatus']
  orderedAt?: string
  orderedBy?: string
  performerName?: string
  reason?: string
  cancelReason?: string
  resultId?: string
}

export function toView(o: Order): OrderView {
  return {
    id: o.id,
    display: o.display,
    category: o.category,
    priority: o.priority,
    status: o.status,
    tracking: o.trackingStatus,
    ...(o.orderedAt ? { orderedAt: o.orderedAt } : {}),
    ...(o.orderedBy ? { orderedBy: o.orderedBy.displayName } : {}),
    ...(o.performerName ? { performerName: o.performerName } : {}),
    ...(o.reason ? { reason: o.reason } : {}),
    ...(o.cancelReason ? { cancelReason: o.cancelReason } : {}),
    ...(o.resultId ? { resultId: o.resultId } : {}),
  }
}

/** The status chip's words for each tracking status. */
export const TRACKING_LABELS: Record<Order['trackingStatus'], string> = {
  draft: 'Draft, not signed',
  ordered: 'Signed',
  sent: 'Sent to the lab',
  received: 'Received by the lab',
  resulted: 'Resulted',
  cancelled: 'Cancelled',
  error: 'Not delivered to the lab',
}

/** Words for the priority; routine needs no chip. */
export const PRIORITY_LABELS: Record<Order['priority'], string> = {
  routine: 'Routine',
  urgent: 'Urgent',
  asap: 'ASAP',
  stat: 'STAT',
}

export type VisitOrders = { kind: 'ok'; patientId: string; orders: OrderView[] } | ({ kind: 'problem' } & { problem: OrderProblem })

/** The visit's orders, drafts included, newest first (the server's order). Reads every page. */
export async function loadVisitOrders(encounterId: string): Promise<VisitOrders> {
  try {
    const enc = await getEncounter(encounterId)
    if (enc.status !== 200) throw new Error('The visit could not be read')
    return await loadOrdersOf(enc.data.patientId, encounterId)
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** As loadVisitOrders, for a screen that already has the visit's patient. */
export async function loadOrdersOf(patientId: string, encounterId: string): Promise<VisitOrders> {
  try {
    const orders: OrderView[] = []
    let cursor: string | undefined
    for (let page = 0; page < 20; page++) {
      const res = await listOrders({ patientId, encounterId, limit: 100, ...(cursor ? { cursor } : {}) })
      const list = res.data as OrderList
      orders.push(...list.items.map(toView))
      if (!list.nextCursor) break
      cursor = list.nextCursor
    }
    return { kind: 'ok', patientId, orders }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type OrderRead = { kind: 'ok'; order: OrderView; etag: string } | { kind: 'problem'; problem: OrderProblem }

/** One order and its version; the next change sends exactly this version as If-Match. */
export async function readOrder(orderId: string): Promise<OrderRead> {
  try {
    const res = await getOrder(orderId)
    const etag = etagOf(res)
    if (!etag) return { kind: 'problem', problem: { kind: 'error' } }
    return { kind: 'ok', order: toView(res.data as Order), etag }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** One test from the lab compendium. */
export interface LabTest {
  id: string
  name: string
  providerName: string
  specimenType?: string
  requiresFasting: boolean
}

export type TestSearch = { kind: 'ok'; tests: LabTest[] } | { kind: 'problem'; problem: OrderProblem }

/** Lab tests whose name matches `q` (the server's search), first page only. */
export async function searchLabTests(q: string): Promise<TestSearch> {
  try {
    const res = await listOrderableTests({ q, category: 'laboratory', limit: 25 })
    const items = (res.data as OrderableTestList).items
    return {
      kind: 'ok',
      tests: items.map((t: OrderableTest) => ({
        id: t.id,
        name: t.name,
        providerName: t.providerName,
        ...(t.specimenType ? { specimenType: t.specimenType } : {}),
        requiresFasting: t.requiresFasting,
      })),
    }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** What the clinician fills in for a draft. */
export interface DraftInput {
  patientId: string
  encounterId: string
  testId: string
  priority: Order['priority']
  reason?: string
  noteToPerformer?: string
  duplicateOverrideReason?: string
  /** The Copilot answer whose suggested order this draft confirms (D127); MD and APP only. */
  aiChartAnswerId?: string
}

export type DraftOutcome = { kind: 'done'; order: OrderView } | { kind: 'problem'; problem: OrderProblem }

/** The request body: empty free text is left out, never sent as "". */
export function draftBody(d: DraftInput): OrderCreate {
  const text = (v?: string) => (v && v.trim() ? v.trim() : undefined)
  const reason = text(d.reason)
  const note = text(d.noteToPerformer)
  const override = text(d.duplicateOverrideReason)
  return {
    patientId: d.patientId,
    encounterId: d.encounterId,
    testId: d.testId,
    priority: d.priority,
    ...(reason ? { reason } : {}),
    ...(note ? { noteToPerformer: note } : {}),
    ...(override ? { duplicateOverrideReason: override } : {}),
    ...(d.aiChartAnswerId ? { aiChartAnswerId: d.aiChartAnswerId } : {}),
  }
}

/**
 * Starts a draft. `idempotencyKey` is one per body the clinician sends, and the same one on a retry
 * of that body (API_STANDARDS §10); a changed body (an override reason added) needs a new key.
 */
export async function draftOrder(d: DraftInput, idempotencyKey: string): Promise<DraftOutcome> {
  try {
    const res = await createOrder(draftBody(d), { 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', order: toView(res.data as Order) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type VisitRead = { kind: 'ok'; patientId: string; finished?: boolean } | { kind: 'problem'; problem: OrderProblem }

/** The visit's patient, for a new draft on it. */
export async function readVisit(encounterId: string): Promise<VisitRead> {
  try {
    const enc = await getEncounter(encounterId)
    if (enc.status !== 200) throw new Error('The visit could not be read')
    return { kind: 'ok', patientId: enc.data.patientId, finished: enc.data.status === 'finished' }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type ChangeOutcome = { kind: 'done'; order: OrderView } | { kind: 'problem'; problem: OrderProblem }

/**
 * Signs and sends exactly the version read (`etag`, If-Match). A 412 means the draft changed
 * since: the screen reads it again. `idempotencyKey` is the same on a retry of the same version.
 */
export async function signOrder(orderId: string, etag: string, idempotencyKey: string): Promise<ChangeOutcome> {
  try {
    const res = await signAndSendOrder(orderId, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', order: toView(res.data as Order) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** Signed orders the lab hasn't resulted can be cancelled; drafts, results and cancelled ones can't. */
export function cancellable(o: OrderView): boolean {
  return o.status === 'active' && o.tracking !== 'resulted' && o.tracking !== 'cancelled'
}

/** The reason sent: the chosen reason, then the clinician's words if any; at most 500 characters. */
export function cancelReasonText(choice: string, note: string): string {
  const words = note.trim()
  return words ? `${choice}. ${words}` : choice
}

/** Cancels exactly the version read, with the reason; the same key on a retry of the same version and reason. */
export async function cancelSignedOrder(orderId: string, etag: string, reason: string, idempotencyKey: string): Promise<ChangeOutcome> {
  try {
    const res = await cancelOrder(orderId, { reason }, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', order: toView(res.data as Order) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** Removes exactly the draft read: marked entered-in-error with the reason, never deleted (D14). Drafts only. */
export async function removeDraftOrder(orderId: string, etag: string, reason: string, idempotencyKey: string): Promise<ChangeOutcome> {
  try {
    const res = await markOrderEnteredInError(orderId, { reason }, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', order: toView(res.data as Order) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/* ------------------------------------------------ an order the assistant suggested (D127) */

/** The draft a confirmed suggestion makes: routine, the suggestion's words as the reason (3 to 500 characters, else none). */
export function suggestedDraft(s: { patientId: string; encounterId: string; testId: string; text: string; aiChartAnswerId: string }): DraftInput {
  const words = s.text.trim().slice(0, 500)
  return {
    patientId: s.patientId,
    encounterId: s.encounterId,
    testId: s.testId,
    priority: 'routine',
    ...(words.length >= 3 ? { reason: words } : {}),
    aiChartAnswerId: s.aiChartAnswerId,
  }
}

const SUGGESTED_KEY = 'shri.orders.suggested-drafts'
const MAX_SUGGESTED = 100

/**
 * Drafts this tab made from the assistant's suggestions, by order ID only. `Order` doesn't return
 * `aiChartAnswerId`, so the Orders page can mark only these until the contract adds it.
 */
export function suggestedDraftIds(): Set<string> {
  try {
    const parsed: unknown = JSON.parse(sessionStorage.getItem(SUGGESTED_KEY) ?? '[]')
    return new Set(Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === 'string') : [])
  } catch {
    return new Set()
  }
}

export function rememberSuggestedDraft(orderId: string): void {
  try {
    const next = [orderId, ...[...suggestedDraftIds()].filter((id) => id !== orderId)].slice(0, MAX_SUGGESTED)
    sessionStorage.setItem(SUGGESTED_KEY, JSON.stringify(next))
  } catch {
    // Without storage the pill is not shown; the draft itself is on the server.
  }
}

/**
 * Loads the banner's patient before the page shows it. Reading it during render would suspend the
 * page and remount it, which reads the visit and its orders again; a failed read is left to the banner.
 */
export async function warmPatient(patientId: string): Promise<void> {
  try {
    patientByAnyId(patientId)
  } catch (pending) {
    if (pending instanceof Promise) await pending
  }
}
