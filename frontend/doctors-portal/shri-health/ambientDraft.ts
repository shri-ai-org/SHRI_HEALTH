/**
 * Draft with AI on the consultation page (#635 Stage 2; Vimal 7884123226 point 5, 7884905916
 * point 3): nothing is recorded until the clinician taps "Patient agreed to recording", which is
 * saved with the time and user (createRecordingConsent; California is an all-party-consent
 * state). While it listens, the page shows a red "Recording" chip.
 */
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { createRecordingConsent } from '../../src/api/generated/endpoints/ai/ai'
import type { RecordingConsent } from '../../src/api/generated/model'

export type AmbientPhase = 'off' | 'asking-consent' | 'listening' | 'paused' | 'stopped'
export type AmbientEvent = 'open' | 'consented' | 'cancel' | 'pause' | 'resume' | 'stop'

/** The next phase; an event that doesn't apply leaves the phase as it is. */
export function ambientNext(phase: AmbientPhase, event: AmbientEvent): AmbientPhase {
  switch (`${phase}:${event}`) {
    case 'off:open':
    case 'stopped:open':
      return 'asking-consent'
    case 'asking-consent:consented':
      return 'listening'
    case 'asking-consent:cancel':
      return 'off'
    case 'listening:pause':
      return 'paused'
    case 'paused:resume':
      return 'listening'
    case 'listening:stop':
    case 'paused:stop':
      return 'stopped'
    default:
      return phase
  }
}

/**
 * What Draft with AI can hear, said before and while it listens: this device's microphone only.
 * On a video visit the patient's side of the call is not captured (Vimal's live test, 28 Dec).
 */
export const hearsNotice = (telehealth: boolean) =>
  telehealth
    ? 'Draft with AI hears only you, through this device’s microphone. It doesn’t capture the patient’s side of the call, so repeat aloud what matters.'
    : 'Draft with AI listens through this device’s microphone.'

/** The red "Recording" chip shows only while audio is being captured. */
export const isRecording = (phase: AmbientPhase) => phase === 'listening'

export type ConsentResult = { ok: true; consent: RecordingConsent } | { ok: false; message: string }

/** Save the patient's agreement; one key per tap, so a retry of the same tap never saves twice. */
export async function recordConsent(encounterId: string, key: string = newIdempotencyKey()): Promise<ConsentResult> {
  try {
    const res = await createRecordingConsent({ encounterId, patientAgreed: true }, { 'Idempotency-Key': key })
    if (res.status !== 201) return { ok: false, message: 'That didn’t go through. Try again.' }
    return { ok: true, consent: res.data as RecordingConsent }
  } catch (error) {
    if (error instanceof ApiError && error.status === 403) return { ok: false, message: 'Only a physician (MD) or an advanced practice provider (APP) can record with AI.' }
    if (error instanceof ApiError && error.status === 409) return { ok: false, message: 'This visit isn’t in consultation, so nothing can be recorded.' }
    return { ok: false, message: 'That didn’t go through. Nothing was recorded. Try again.' }
  }
}
