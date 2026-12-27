import { useCallback, useEffect, useState } from 'react'

/*
 * The connection-quality dot on the patient's video call (#635 Stage 4; Vimal 7887030636, 7938559955).
 * It reads what the browser knows (online or not, and the Network Information API where the browser
 * has it) and the call's own failure events. Without a measurement it says "Connected", never "Good".
 */

export type ConnectionQuality = 'good' | 'fair' | 'poor' | 'offline' | 'unknown'

/** The part of the Network Information API used here (Chrome and Edge; Safari and Firefox have none). */
export interface NetworkInfo {
  effectiveType?: string
  rtt?: number
  downlink?: number
}

export const QUALITY_LABEL: Record<ConnectionQuality, string> = {
  good: 'Good',
  fair: 'Fair',
  poor: 'Poor',
  offline: 'Offline',
  unknown: 'Connected',
}

/** What the patient can do about it; empty when nothing is needed. */
export const QUALITY_HINT: Record<ConnectionQuality, string> = {
  good: '',
  fair: '',
  poor: 'The video may freeze. Move closer to your Wi-Fi router, or turn off your camera to keep the sound.',
  offline: 'Your device is offline. The visit continues when the connection is back.',
  unknown: '',
}

/** How long a failure the call reported keeps the dot at Poor. */
export const FAILURE_HOLD_MS = 30_000

export function qualityOf(online: boolean, net: NetworkInfo | undefined, failedRecently: boolean): ConnectionQuality {
  if (!online) return 'offline'
  if (failedRecently) return 'poor'
  if (!net || (net.effectiveType === undefined && net.rtt === undefined && net.downlink === undefined)) return 'unknown'
  const { effectiveType: type, rtt, downlink } = net
  if (type === 'slow-2g' || type === '2g' || (rtt ?? 0) > 600 || (downlink !== undefined && downlink < 0.5)) return 'poor'
  if (type === '3g' || (rtt ?? 0) > 300 || (downlink !== undefined && downlink < 1.5)) return 'fair'
  return 'good'
}

type NetworkConnection = NetworkInfo & EventTarget
const connectionOf = (): NetworkConnection | undefined => (navigator as Navigator & { connection?: NetworkConnection }).connection

/** The live quality, and `reportFailure` for the call's own failure events. */
export function useConnectionQuality(): { quality: ConnectionQuality; reportFailure: () => void } {
  const [signals, setSignals] = useState(readSignals)
  const [failedAt, setFailedAt] = useState<number | null>(null)

  useEffect(() => {
    const update = () => setSignals(readSignals())
    const conn = connectionOf()
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    conn?.addEventListener('change', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
      conn?.removeEventListener('change', update)
    }
  }, [])

  useEffect(() => {
    if (failedAt === null) return
    const t = setTimeout(() => setFailedAt(null), FAILURE_HOLD_MS)
    return () => clearTimeout(t)
  }, [failedAt])

  const reportFailure = useCallback(() => setFailedAt(Date.now()), [])
  return { quality: qualityOf(signals.online, signals.net, failedAt !== null), reportFailure }
}

function readSignals(): { online: boolean; net: NetworkInfo | undefined } {
  const conn = connectionOf()
  return { online: navigator.onLine, net: conn ? pick(conn) : undefined }
}

function pick(c: NetworkInfo): NetworkInfo {
  return {
    ...(c.effectiveType !== undefined ? { effectiveType: c.effectiveType } : {}),
    ...(c.rtt !== undefined ? { rtt: c.rtt } : {}),
    ...(c.downlink !== undefined ? { downlink: c.downlink } : {}),
  }
}
