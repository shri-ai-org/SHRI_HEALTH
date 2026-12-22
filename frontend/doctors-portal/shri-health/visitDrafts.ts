/**
 * The visit's draft prescriptions and orders for the consultation page's cards (#635 Stage 2 part 2;
 * Vimal 7938559955: cards that list the visit's drafts with buttons to the existing screens, until
 * the inline editor lands on Tue 29). Generated client only; a 403 becomes `denied`.
 */
import { ApiError } from '../../src/api/client'
import { listEncounterPrescriptions } from '../../src/api/generated/endpoints/medications/medications'
import { listOrders } from '../../src/api/generated/endpoints/orders/orders'
import type { Order, Prescription } from '../../src/api/generated/model'
import { read } from './resource'

export type Drafts<T> = { denied: true } | { denied: false; items: T[] }

async function drafts<T extends { status: string }>(load: () => Promise<{ status: number; data: unknown }>): Promise<Drafts<T>> {
  try {
    const res = await load()
    if (res.status !== 200) throw new Error('The drafts could not be read')
    return { denied: false, items: ((res.data as { items: T[] }).items ?? []).filter((x) => x.status === 'draft') }
  } catch (e) {
    if (e instanceof ApiError && e.status === 403) return { denied: true }
    throw e
  }
}

export const prescriptionsKey = (encounterId: string) => `visit-rx-drafts:${encounterId}`
export const ordersKey = (encounterId: string) => `visit-order-drafts:${encounterId}`

export function readDraftPrescriptions(encounterId: string): Drafts<Prescription> {
  return read(prescriptionsKey(encounterId), () => drafts<Prescription>(() => listEncounterPrescriptions(encounterId, { limit: 100 })))
}

export function readDraftOrders(patientId: string, encounterId: string): Drafts<Order> {
  return read(ordersKey(encounterId), () => drafts<Order>(() => listOrders({ patientId, encounterId, limit: 100 })))
}
