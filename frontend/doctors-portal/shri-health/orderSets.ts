/**
 * Order sets and one search across everything orderable (#635 W2, D135), behind
 * VITE_FEATURE_ORDER_SETS on the visit's New order screen. A set opens with its default items
 * ticked; the clinician unticks what isn't wanted and changes a priority if needed. Applying creates
 * the ticked items as draft orders of one batch, all or none, and the batch is signed and sent once.
 * Medications are never in a set (D97, D110). Generated client only; never sample data.
 */
import { ApiError, etagOf } from '../../src/api/client'
import { applyOrderSet, getOrderSet, listOrderSets, searchOrderables, signAndSendOrderBatch } from '../../src/api/generated/endpoints/orders/orders'
import type { Order, OrderBatch, OrderSet, OrderSetApply, OrderSetItem, OrderSetList, Orderable, OrderableList } from '../../src/api/generated/model'
import { orderProblem, toView, type OrderProblem, type OrderView } from './labOrders'

/** Off unless the build sets VITE_FEATURE_ORDER_SETS=on (it also needs VITE_FEATURE_LAB_ORDERS). */
export function orderSetsOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_ORDER_SETS === 'on'
}

export const KIND_LABELS: Record<Orderable['kind'], string> = {
  laboratory: 'Lab test',
  imaging: 'Imaging',
  referral: 'Referral',
  'nurse-communication': 'Nurse instruction',
  'order-set': 'Order set',
}

export interface SetSummary {
  id: string
  name: string
  description?: string
  itemCount: number
}

export type SetList = { kind: 'ok'; sets: SetSummary[] } | { kind: 'problem'; problem: OrderProblem }

/** The practice's active sets, first page (a practice has a handful). */
export async function listSets(): Promise<SetList> {
  try {
    const res = await listOrderSets({ limit: 50 })
    const items = (res.data as OrderSetList).items.filter((s) => s.active)
    return {
      kind: 'ok',
      sets: items.map((s) => ({ id: s.id, name: s.name, itemCount: s.itemCount, ...(s.description ? { description: s.description } : {}) })),
    }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type SetRead = { kind: 'ok'; set: OrderSet } | { kind: 'problem'; problem: OrderProblem }

export async function readSet(orderSetId: string): Promise<SetRead> {
  try {
    const res = await getOrderSet(orderSetId)
    return { kind: 'ok', set: res.data as OrderSet }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** One item as the clinician leaves it: ticked or not, and its priority. */
export interface Pick {
  on: boolean
  priority: Order['priority']
}

/** The set as it opens: the default items ticked, each at its default priority. */
export function defaultPicks(set: OrderSet): Record<string, Pick> {
  return Object.fromEntries(set.items.map((i) => [i.id, { on: i.selectedByDefault, priority: i.defaultPriority }]))
}

export function tickedItems(set: OrderSet, picks: Record<string, Pick>): OrderSetItem[] {
  return set.items.filter((i) => picks[i.id]?.on)
}

/**
 * The request body: only ticked items; a priority only when it differs from the item's default;
 * an override reason only for an item the server named as a repeat of the last 7 days.
 */
export function applyBody(patientId: string, encounterId: string, set: OrderSet, picks: Record<string, Pick>, overrides: Record<string, string> = {}): OrderSetApply {
  return {
    patientId,
    encounterId,
    items: tickedItems(set, picks).map((i) => {
      const priority = picks[i.id]!.priority
      const override = overrides[i.id]?.trim()
      return {
        itemId: i.id,
        ...(priority !== i.defaultPriority ? { priority } : {}),
        ...(override ? { duplicateOverrideReason: override } : {}),
      }
    }),
  }
}

/** The items a 409 `duplicate-order` names (`errors[].pointer` is `/items/{i}/itemId`). */
export function duplicateItemIds(err: unknown, body: OrderSetApply): string[] {
  if (!(err instanceof ApiError) || err.code !== 'duplicate-order') return []
  const ids: string[] = []
  for (const e of err.problem.errors ?? []) {
    const m = /^\/items\/(\d+)\//.exec(e.pointer ?? '')
    const item = m ? body.items[Number(m[1])] : undefined
    if (item) ids.push(item.itemId)
  }
  return ids
}

export interface BatchView {
  id: string
  status: OrderBatch['status']
  orders: OrderView[]
}

export type BatchOutcome =
  | { kind: 'done'; batch: BatchView; etag: string }
  | { kind: 'duplicate'; itemIds: string[] }
  | { kind: 'problem'; problem: OrderProblem }

function toBatch(b: OrderBatch): BatchView {
  return { id: b.id, status: b.status, orders: b.orders.map(toView) }
}

/** Creates the ticked items as one batch of drafts. One Idempotency-Key per body; the same on a retry. */
export async function applySet(orderSetId: string, body: OrderSetApply, idempotencyKey: string): Promise<BatchOutcome> {
  try {
    const res = await applyOrderSet(orderSetId, body, { 'Idempotency-Key': idempotencyKey })
    const etag = etagOf(res)
    if (!etag) return { kind: 'problem', problem: { kind: 'error' } }
    return { kind: 'done', batch: toBatch(res.data as OrderBatch), etag }
  } catch (err) {
    const ids = duplicateItemIds(err, body)
    if (ids.length > 0) return { kind: 'duplicate', itemIds: ids }
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** Signs and sends the whole batch at exactly the version applied (If-Match). */
export async function signBatch(batchId: string, etag: string, idempotencyKey: string): Promise<BatchOutcome> {
  try {
    const res = await signAndSendOrderBatch(batchId, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', batch: toBatch(res.data as OrderBatch), etag: etagOf(res) ?? etag }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export type Found = { kind: 'ok'; items: Orderable[] } | { kind: 'problem'; problem: OrderProblem }

/** One search across lab and imaging tests, referrals, nurse instructions and order sets (first page). */
export async function searchAll(q: string): Promise<Found> {
  try {
    const res = await searchOrderables({ q, limit: 25 })
    return { kind: 'ok', items: (res.data as OrderableList).items }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}
