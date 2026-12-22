/**
 * The patient's waiting room (#635 Stage 4; Vimal 7887030636 step 4): asks `joinMyVideoVisit`
 * now and then every 10 s (longer after a 429 or offline) until the clinician starts the visit,
 * then hands back the join answer. Stops on consent, sign-out, not found or an unknown failure,
 * and when the page closes. Only one ask is ever in flight.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import type { VideoVisitJoin } from '../../api/generated/model'
import { joinRefusal, nextAskInMs, type JoinRefusal } from './videoVisit'

export type VideoJoinState =
  | { phase: 'asking' }
  | { phase: 'waiting'; refusal: JoinRefusal }
  | { phase: 'joined'; join: VideoVisitJoin }
  | { phase: 'stopped'; refusal: JoinRefusal }

export function useVideoJoin(appointmentId: string, join: (appointmentId: string) => Promise<VideoVisitJoin>, enabled = true): { state: VideoJoinState; retry: () => void } {
  const [state, setState] = useState<VideoJoinState>({ phase: 'asking' })
  const [round, setRound] = useState(0)
  const joinRef = useRef(join)
  useEffect(() => {
    joinRef.current = join
  })

  useEffect(() => {
    if (!enabled) return
    let live = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const ask = async () => {
      try {
        const answer = await joinRef.current(appointmentId)
        if (live) setState({ phase: 'joined', join: answer })
      } catch (error) {
        if (!live) return
        const refusal = joinRefusal(error)
        const wait = nextAskInMs(refusal)
        if (wait === null) return setState({ phase: 'stopped', refusal })
        setState({ phase: 'waiting', refusal })
        timer = setTimeout(() => void ask(), wait)
      }
    }
    void ask()
    return () => {
      live = false
      if (timer) clearTimeout(timer)
    }
  }, [appointmentId, enabled, round])

  const retry = useCallback(() => {
    setState({ phase: 'asking' })
    setRound((r) => r + 1)
  }, [])
  return { state, retry }
}
