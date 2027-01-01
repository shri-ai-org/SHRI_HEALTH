/**
 * Nurse communications (#635 W3, D135), behind VITE_FEATURE_NURSE_COMMUNICATION on the visit's
 * Orders screen. An MD or APP writes a patient-linked instruction for the RN or MA, STAT if urgent;
 * it is signed on create and lands in the assignee's inbox. RN and MA mark it done (the time and
 * the user are recorded); the ordering clinician may withdraw it with a reason. Nothing is deleted
 * (D14). Generated client only; the instruction is never logged.
 */
import { etagOf } from '../../src/api/client'
import {
  cancelNurseCommunication,
  completeNurseCommunication,
  createNurseCommunication,
  getNurseCommunication,
  listPatientNurseCommunications,
} from '../../src/api/generated/endpoints/orders/orders'
import type { NurseCommunication, NurseCommunicationAssigneeInput, NurseCommunicationList } from '../../src/api/generated/model'
import { orderProblem, type OrderProblem } from './labOrders'
import { hasPermission } from './opd'

/** Off unless the build sets VITE_FEATURE_NURSE_COMMUNICATION=on. */
export function nurseCommOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_NURSE_COMMUNICATION === 'on'
}

/** MD and APP write; RN and MA mark done; withdrawing is `orders:cancel`, as for any order. */
export interface NurseCommRights {
  write: boolean
  complete: boolean
  cancel: boolean
}
export function nurseCommRights(may: (permission: string) => boolean = hasPermission): NurseCommRights {
  return { write: may('nurse-communications:create'), complete: may('nurse-communications:complete'), cancel: may('orders:cancel') }
}

export type NurseRole = 'RN' | 'MA'
export const NURSE_ROLES: readonly NurseRole[] = ['RN', 'MA']

/**
 * Who gets it: the role by its code. A screen has no role IDs (they differ on every database, and
 * MD and APP may not list roles), so the server resolves the code (#848). One place.
 */
export function assigneeFor(role: NurseRole): NurseCommunicationAssigneeInput {
  return { type: 'role', code: role }
}

export const MIN_TEXT = 3
export const MAX_INSTRUCTION = 1000
export const MAX_REASON = 500

/** Free text of 3 to `max` characters; null when fine. */
export function textProblem(v: string, max: number, empty: string | null): string | null {
  const t = v.trim()
  if (t.length === 0) return empty
  if (t.length < MIN_TEXT) return `At least ${MIN_TEXT} characters.`
  if (t.length > max) return `At most ${max} characters.`
  return null
}

export interface NurseCommView {
  id: string
  instruction: string
  stat: boolean
  forRole?: string
  status: NurseCommunication['status']
  orderedAt: string
  orderedBy: string
  completedAt?: string
  completedBy?: string
  completionNote?: string
  cancelledAt?: string
  cancelledBy?: string
  cancelReason?: string
}

export function toNurseView(n: NurseCommunication): NurseCommView {
  return {
    id: n.id,
    instruction: n.instruction,
    stat: n.priority === 'stat',
    ...(n.assignee.code ? { forRole: n.assignee.code } : {}),
    status: n.status,
    orderedAt: n.orderedAt,
    orderedBy: n.orderedBy.displayName,
    ...(n.completedAt ? { completedAt: n.completedAt } : {}),
    ...(n.completedBy ? { completedBy: n.completedBy.displayName } : {}),
    ...(n.completionNote ? { completionNote: n.completionNote } : {}),
    ...(n.cancelledAt ? { cancelledAt: n.cancelledAt } : {}),
    ...(n.cancelledBy ? { cancelledBy: n.cancelledBy.displayName } : {}),
    ...(n.cancelReason ? { cancelReason: n.cancelReason } : {}),
  }
}

/** Open ones first, STAT before routine, newest first within each; done and withdrawn after. */
export function sortForVisit(list: NurseCommView[]): NurseCommView[] {
  const rank = (n: NurseCommView) => (n.status === 'active' ? (n.stat ? 0 : 1) : 2)
  return [...list].sort((a, b) => rank(a) - rank(b) || b.orderedAt.localeCompare(a.orderedAt))
}

export type VisitNurseComms = { kind: 'ok'; items: NurseCommView[] } | { kind: 'problem'; problem: OrderProblem }

/** The patient's nurse communications on this visit (entered-in-error left out), every page. */
export async function loadVisitNurseComms(patientId: string, encounterId: string): Promise<VisitNurseComms> {
  try {
    const items: NurseCommView[] = []
    let cursor: string | undefined
    for (let page = 0; page < 10; page++) {
      const res = await listPatientNurseCommunications(patientId, { limit: 100, ...(cursor ? { cursor } : {}) })
      const list = res.data as NurseCommunicationList
      items.push(...list.items.filter((n) => n.encounterId === encounterId && n.status !== 'entered-in-error').map(toNurseView))
      if (!list.nextCursor) break
      cursor = list.nextCursor
    }
    return { kind: 'ok', items: sortForVisit(items) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

export interface NurseCommInput {
  patientId: string
  encounterId: string
  instruction: string
  stat: boolean
  role: NurseRole
}

export type NurseCommOutcome = { kind: 'done'; item: NurseCommView } | { kind: 'problem'; problem: OrderProblem }

export async function writeNurseComm(d: NurseCommInput, idempotencyKey: string): Promise<NurseCommOutcome> {
  try {
    const res = await createNurseCommunication(
      { patientId: d.patientId, encounterId: d.encounterId, instruction: d.instruction.trim(), priority: d.stat ? 'stat' : 'routine', assignee: assigneeFor(d.role) },
      { 'Idempotency-Key': idempotencyKey },
    )
    return { kind: 'done', item: toNurseView(res.data as NurseCommunication) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** Reads the current version, then changes exactly it (If-Match). */
async function current(id: string): Promise<{ etag: string; item: NurseCommunication }> {
  const res = await getNurseCommunication(id)
  const etag = etagOf(res)
  if (!etag) throw new Error('No ETag')
  return { etag, item: res.data as NurseCommunication }
}

/** Done, with an optional note; the server records the time and the user. */
export async function completeNurseComm(id: string, note: string, idempotencyKey: string): Promise<NurseCommOutcome> {
  try {
    const { etag } = await current(id)
    const t = note.trim()
    const res = await completeNurseCommunication(id, t ? { note: t } : {}, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', item: toNurseView(res.data as NurseCommunication) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}

/** Withdrawn by the ordering clinician, with a reason (status `revoked`). */
export async function cancelNurseComm(id: string, reason: string, idempotencyKey: string): Promise<NurseCommOutcome> {
  try {
    const { etag } = await current(id)
    const res = await cancelNurseCommunication(id, { reason: reason.trim() }, { 'If-Match': etag, 'Idempotency-Key': idempotencyKey })
    return { kind: 'done', item: toNurseView(res.data as NurseCommunication) }
  } catch (err) {
    return { kind: 'problem', problem: orderProblem(err) }
  }
}
