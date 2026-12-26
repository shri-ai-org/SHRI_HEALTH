// SHRI_HEALTH data layer: the clinician's side of a video visit (D134; #635 Stage 4). Start (or
// pick up) the visit's video visit with startVideoVisit, which also checks the patient in and
// starts the consultation; then join its room with joinVideoVisit, whose answer (host, random room,
// 2-minute token) goes straight to the video client and nowhere else: never stored, logged or put in
// one of our URLs. Ending is endVideoVisit with the visit's ETag. Generated client only.
import { ApiError, etagOf, newIdempotencyKey } from '../../src/api/client'
import {
  endVideoVisit,
  getVideoVisit,
  joinVideoVisit,
  startVideoVisit,
} from '../../src/api/generated/endpoints/scheduling/scheduling'
import { recordConsent } from '../../src/api/generated/endpoints/patients/patients'
import type { VideoVisit, VideoVisitJoin } from '../../src/api/generated/model'

/** A started video visit, with the version that ending it needs (If-Match). */
export interface StartedVideoVisit {
  visit: VideoVisit
  version: string | null
}

/** The outcome of a video-visit step, with the words to show when it didn't go through. */
export type VideoResult<T> = { ok: true; value: T } | { ok: false; reason: VideoRefusal; message: string }

/** Why a step didn't go through, for the panel to choose what it offers next. */
export type VideoRefusal = 'consent-required' | 'not-allowed' | 'ended' | 'unavailable' | 'busy' | 'failed'

/** Plain words for a refused step. The consent case names what to do: record the consent first. */
export function videoRefusal(error: unknown): { reason: VideoRefusal; message: string } {
  if (error instanceof ApiError) {
    const code = error.problem.code
    if (error.status === 409 && code === 'consent-required')
      return { reason: 'consent-required', message: 'Record the patient’s telehealth consent before the video visit starts.' }
    if (error.status === 403 && code === 'break-glass-required')
      return { reason: 'not-allowed', message: 'This chart is restricted: open it with a reason first.' }
    if (error.status === 403) return { reason: 'not-allowed', message: 'Your role can’t start or join video visits.' }
    if (error.status === 404 || error.status === 409)
      return { reason: 'ended', message: 'This video visit has ended, or the appointment isn’t a video visit.' }
    if (error.status === 503) return { reason: 'unavailable', message: 'Video visits aren’t set up on this server yet.' }
    if (error.status === 429) return { reason: 'busy', message: 'Too many tries in a short time. Wait a moment, then try again.' }
    if (error.networkError) return { reason: 'failed', message: 'The server can’t be reached. Check the connection, then try again.' }
  }
  return { reason: 'failed', message: 'That didn’t go through. Try again.' }
}

async function attempt<T>(run: () => Promise<T>): Promise<VideoResult<T>> {
  try {
    return { ok: true, value: await run() }
  } catch (error) {
    return { ok: false, ...videoRefusal(error) }
  }
}

/**
 * The patient agrees aloud to care by video: the clinician records it (recordConsent, kind
 * `telehealth`, verbal, now), so a start refused with `consent-required` can go ahead.
 */
export function recordTelehealthConsent(patientId: string, now: Date = new Date()): Promise<VideoResult<void>> {
  return attempt(async () => {
    await recordConsent(
      patientId,
      { kind: 'telehealth', decision: 'permit', signatureMethod: 'verbal', signedAt: now.toISOString() },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
  })
}

/** Start the appointment's video visit, or pick up the one already started (the API answers both). */
export function startVideo(appointmentId: string): Promise<VideoResult<StartedVideoVisit>> {
  return attempt(async () => {
    const response = await startVideoVisit(appointmentId, { 'Idempotency-Key': newIdempotencyKey() })
    return { visit: response.data as VideoVisit, version: etagOf(response) }
  })
}

/** A fresh join answer for the room: valid for 2 minutes, so asked for right before joining. */
export function joinVideo(videoVisitId: string): Promise<VideoResult<VideoVisitJoin>> {
  return attempt(async () => (await joinVideoVisit(videoVisitId)).data as VideoVisitJoin)
}

/** Start (or pick up) and join in one step: what "Start video visit" does. */
export async function startAndJoin(
  appointmentId: string,
): Promise<VideoResult<{ started: StartedVideoVisit; join: VideoVisitJoin }>> {
  const started = await startVideo(appointmentId)
  if (!started.ok) return started
  const join = await joinVideo(started.value.visit.id)
  if (!join.ok) return join
  return { ok: true, value: { started: started.value, join: join.value } }
}

/** End the video visit for everyone, with the version it was started at. The patient joining moves
 *  the version on, so a 412 reads the visit again (getVideoVisit) and tries once more. */
export async function endVideo(appointmentId: string, started: StartedVideoVisit): Promise<VideoResult<VideoVisit>> {
  const end = (version: string) =>
    attempt(async () =>
      (await endVideoVisit(started.visit.id, { 'If-Match': version, 'Idempotency-Key': newIdempotencyKey() })).data as VideoVisit,
    )
  try {
    if (started.version) {
      const first = await endVideoVisit(started.visit.id, { 'If-Match': started.version, 'Idempotency-Key': newIdempotencyKey() })
      return { ok: true, value: first.data as VideoVisit }
    }
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 412) return { ok: false, ...videoRefusal(error) }
  }
  const current = await attempt(async () => etagOf(await getVideoVisit(appointmentId)))
  if (!current.ok) return current
  if (!current.value) return { ok: false, reason: 'failed', message: 'That didn’t go through. Try again.' }
  return end(current.value)
}

/** The join answer as the video client takes it: never anything else from it. */
export function roomOf(join: VideoVisitJoin): { domain: string; room: string; jwt: string } {
  return { domain: join.domain, room: join.roomName, jwt: join.token }
}
