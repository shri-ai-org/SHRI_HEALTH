import type { ConnectionQuality } from './connectionQuality'

/*
 * The automatic audio-only fallback on the patient's video call (#635 Stage 4; Vimal 7938559955).
 * When the connection stays Poor, the patient's own camera goes off so the sound keeps going. It is
 * never turned back on by itself: the patient does that with one tap. If they turn it on while the
 * connection is still Poor, that is their choice, and it is not switched off again until the
 * connection has recovered and dropped once more. Offline is left alone: nothing would get through.
 */

/** How long the connection must stay Poor before the camera goes off, so a blip changes nothing. */
export const POOR_GRACE_MS = 5_000

export interface FallbackState {
  /** The patient's camera, as the call last reported it. */
  cameraOn: boolean
  /** The camera is off because of the fallback, not by the patient's hand. */
  autoOff: boolean
  /** The patient turned the camera back on during this Poor spell. */
  declined: boolean
}

export const FALLBACK_START: FallbackState = { cameraOn: true, autoOff: false, declined: false }

export function shouldSwitchOff(s: FallbackState, quality: ConnectionQuality): boolean {
  return quality === 'poor' && s.cameraOn && !s.autoOff && !s.declined
}

/** The fallback turned the camera off. */
export function switchedOff(s: FallbackState): FallbackState {
  return { ...s, cameraOn: false, autoOff: true }
}

/** The call reported the camera on or off (the patient's tap, the call's own button, or the fallback). */
export function cameraChanged(s: FallbackState, on: boolean, quality: ConnectionQuality): FallbackState {
  if (!on) return { ...s, cameraOn: false }
  return { cameraOn: true, autoOff: false, declined: s.declined || (s.autoOff && quality === 'poor') }
}

/** A connection that is no longer Poor or Offline ends the spell, so a later one may switch again. */
export function qualityChanged(s: FallbackState, quality: ConnectionQuality): FallbackState {
  return quality === 'poor' || quality === 'offline' || !s.declined ? s : { ...s, declined: false }
}
