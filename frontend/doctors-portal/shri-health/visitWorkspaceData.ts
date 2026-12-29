// SHRI_HEALTH data layer: the clinician visit workspace on its live endpoints (W17, #635; contract
// #639, backend #651). One read of the whole visit (getVisitWorkspace), and the visit's actions:
// Start consultation (startConsultation), Wrap up (wrapUpEncounter, which answers with the wrap-up
// checklist) and Sign & finish (signAndFinishEncounter). Defaults Minalini posted on #635
// (7729050206): Sign & finish sends no follow-up until follow-ups:book is granted; a telehealth
// visit that isn't checked in shows Start consultation as unavailable until #644 merges. Generated
// client only; nothing is sent from here that the screen didn't ask for.
import { ApiError, etagOf, newIdempotencyKey } from '../../src/api/client'
import {
  createAfterVisitSummary,
  getAfterVisitSummaryDownloadUrl,
  getNote,
  getVisitWorkspace,
  signAndFinishEncounter,
  startConsultation,
  wrapUpEncounter,
} from '../../src/api/generated/endpoints/encounters/encounters'
import type { FollowUpBooking, SignAndFinishResult, VisitWorkspace, WrapUpChecklist } from '../../src/api/generated/model'

import { read, reload } from './resource'

const keyOf = (encounterId: string) => `visit-workspace:${encounterId}`

/** The whole visit, read once through Suspense; an action reads it again. */
export function useVisitWorkspace(encounterId: string): VisitWorkspace {
  return read(keyOf(encounterId), () => load(encounterId))
}
const load = async (encounterId: string) => (await getVisitWorkspace(encounterId)).data as VisitWorkspace

/** Why Start consultation can't be pressed here, or undefined. A telehealth visit with no
 *  checked-in appointment starts with startVideoVisit, which isn't on main yet (#644). */
export function unavailableReason(ws: VisitWorkspace): string | undefined {
  if (ws.visitState === 'waiting' && ws.telehealth && !ws.appointment)
    return 'This video visit can’t be started here yet: the patient hasn’t checked in.'
  return undefined
}

/** The outcome of an action, with the words to show when it didn't go through. */
export type ActionResult<T = undefined> = { ok: true; value: T } | { ok: false; message: string }

/** Plain words for a failed action: 403 the role may not, 409 or 412 the visit moved on. */
export function failureMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return 'Your role can’t do this for this visit.'
    if (error.status === 409 || error.status === 412) return 'This visit changed on another screen. It has been read again; try once more.'
  }
  return 'That didn’t go through. Try again.'
}

async function attempt<T>(encounterId: string, run: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, value: await run() }
  } catch (error) {
    return { ok: false, message: failureMessage(error) }
  } finally {
    // Read the visit again either way: after a change, or when it moved on (409, 412), the bar
    // shows where it really is. The page keeps showing the visit meanwhile, so it never blinks or jumps.
    await reload(keyOf(encounterId), () => load(encounterId))
  }
}

/** Start consultation: "with provider" for MD and APP (the server checks the role). */
export function startVisit(encounterId: string): Promise<ActionResult> {
  return attempt(encounterId, async () => {
    await startConsultation(encounterId, {}, { 'Idempotency-Key': newIdempotencyKey() })
    return undefined
  })
}

/** Wrap up: answers with the checklist; its blocking items' messages stop Sign & finish. */
export function wrapUpVisit(encounterId: string): Promise<ActionResult<{ blockers: string[]; checklist: WrapUpChecklist }>> {
  return attempt(encounterId, async () => {
    const checklist = (await wrapUpEncounter(encounterId)).data as WrapUpChecklist
    return { checklist, blockers: checklist.items.filter((i) => i.blocking).map((i) => i.message) }
  })
}

/** Sign & finish: signs the draft note (If-Match is the note's own version, as signNote's) and
 *  closes the visit. No follow-up is sent until follow-ups:book is granted (default on #635). */
/** Sign & finish; a follow-up time chosen on the page (Stage 2) is booked in the same call. */
export function signAndFinishVisit(encounterId: string, noteId: string | undefined, followUp?: FollowUpBooking): Promise<ActionResult<SignAndFinishResult>> {
  if (!noteId) return Promise.resolve({ ok: false, message: 'There is no draft note to sign for this visit yet.' })
  return attempt(encounterId, async () => {
    const etag = etagOf(await getNote(noteId))
    const res = await signAndFinishEncounter(encounterId, { noteId, ...(followUp ? { followUp } : {}) }, { 'If-Match': etag ?? '', 'Idempotency-Key': newIdempotencyKey() })
    return res.data as SignAndFinishResult
  })
}

/** Makes the after-visit summary from the note just signed (D98), for the patient and for check-out. */
export async function makeAfterVisitSummary(encounterId: string): Promise<ActionResult> {
  try {
    await createAfterVisitSummary(encounterId, undefined, { 'Idempotency-Key': newIdempotencyKey() })
    return { ok: true, value: undefined }
  } catch (e) {
    // A role that may not make one is left alone; check-out works without it.
    if (e instanceof ApiError && e.status === 403) return { ok: true, value: undefined }
    return { ok: false, message: 'The visit is signed, but its after-visit summary could not be made. Check-out still works.' }
  }
}

/** The one-time link to the latest after-visit summary (D105). */
export async function afterVisitSummaryLink(encounterId: string): Promise<ActionResult<string>> {
  try {
    const res = await getAfterVisitSummaryDownloadUrl(encounterId)
    if (res.status === 200) return { ok: true, value: res.data.url }
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return { ok: false, message: 'The after-visit summary isn’t ready yet. Try again in a moment.' }
    if (e instanceof ApiError && e.status === 403) return { ok: false, message: 'Your role can’t open the after-visit summary.' }
  }
  return { ok: false, message: 'The after-visit summary could not be opened. Try again.' }
}
