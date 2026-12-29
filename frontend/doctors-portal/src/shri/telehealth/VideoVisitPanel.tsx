/**
 * The video visit, in the visit page (D134; #635 Stage 4): one card the Stage 2 visit page mounts
 * beside the overview and the visit's cards.
 *
 *   Start video visit   startVideoVisit (checks the patient in and starts the consultation, or
 *                       picks up a visit already started), then joinVideoVisit, then the room;
 *   In the call         who it's with and for how long, or "Waiting for … to join"; End video visit;
 *   Left the room       Rejoin (a fresh 2-minute token) or End video visit;
 *   Refused             the reason in words; a missing telehealth consent offers "<Name> agrees:
 *                       record and start" (recordConsent, verbal), then starts again.
 *
 * The join answer goes to the video client only: never stored, logged or put in one of our URLs.
 */

import { AlertTriangle, CheckCircle2, Loader, PhoneOff, Video } from 'lucide-react'
import { useEffect, useState } from 'react'

import type { VideoVisit, VideoVisitJoin } from '../../../../src/api/generated/model'
import {
  endVideo,
  joinVideo,
  recordTelehealthConsent,
  roomOf,
  startAndJoin,
  type StartedVideoVisit,
  type VideoRefusal,
} from '../../../shri-health/videoVisit'
import { Card, Icon, Pill, StatusPill } from '../ui/primitives'

import { JitsiRoom } from './JitsiRoom'
import { holdLiveCall } from './liveCall'

type PanelState =
  | { kind: 'idle' }
  | { kind: 'busy'; word: string; started?: StartedVideoVisit }
  | { kind: 'refused'; reason: VideoRefusal; message: string; started?: StartedVideoVisit }
  | { kind: 'in-call'; started: StartedVideoVisit; join: VideoVisitJoin }
  | { kind: 'left'; started: StartedVideoVisit }
  | { kind: 'ended'; visit: VideoVisit }

const clock = (s: number) =>
  (s >= 3600 ? `${Math.floor(s / 3600)}:` : '') + `${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`

export function VideoVisitPanel({
  appointmentId,
  patientId,
  patientFirstName,
  clinicianName,
  onStarted,
  onEnded,
  className,
}: {
  /** The telehealth appointment. */
  appointmentId: string
  /** The patient, for recording a verbal telehealth consent when the start asks for one. */
  patientId?: string
  /** Said while waiting: "Waiting for Maria to join". */
  patientFirstName: string
  /** The name the clinician joins the room with. */
  clinicianName: string
  /** The visit started (or was picked up): the page reads the visit again (checked in, in consultation). */
  onStarted?: (visit: VideoVisit) => void
  /** The video visit ended for everyone. */
  onEnded?: (visit: VideoVisit) => void
  className?: string
}) {
  const [state, setState] = useState<PanelState>({ kind: 'idle' })
  const [others, setOthers] = useState(0)
  // Leaving this page would hang up on the patient, so nothing may while the call is live (LiveCallGuard).
  const live = state.kind === 'in-call'
  useEffect(() => (live ? holdLiveCall() : undefined), [live])

  async function start() {
    setState({ kind: 'busy', word: 'Starting the video visit…' })
    const result = await startAndJoin(appointmentId)
    if (!result.ok) return setState({ kind: 'refused', reason: result.reason, message: result.message })
    setState({ kind: 'in-call', started: result.value.started, join: result.value.join })
    onStarted?.(result.value.started.visit)
  }

  async function consentAndStart(id: string) {
    setState({ kind: 'busy', word: 'Recording the consent…' })
    const recorded = await recordTelehealthConsent(id)
    if (!recorded.ok) return setState({ kind: 'refused', reason: recorded.reason, message: recorded.message })
    await start()
  }

  async function rejoin(started: StartedVideoVisit) {
    setState({ kind: 'busy', word: 'Joining…', started })
    const join = await joinVideo(started.visit.id)
    if (!join.ok) return setState({ kind: 'refused', reason: join.reason, message: join.message, started })
    setState({ kind: 'in-call', started, join: join.value })
  }

  async function end(started: StartedVideoVisit) {
    setState({ kind: 'busy', word: 'Ending the video visit…', started })
    const ended = await endVideo(appointmentId, started)
    if (!ended.ok) return setState({ kind: 'refused', reason: ended.reason, message: ended.message, started })
    setState({ kind: 'ended', visit: ended.value })
    onEnded?.(ended.value)
  }

  return (
    <Card
      title="Video visit"
      className={className}
      right={<PanelStatus state={state} others={others} />}
      data-video-visit-panel={state.kind}
    >
      {state.kind === 'idle' && (
        <div className="flex flex-col items-start gap-[10px]">
          <p className="text-[14px] text-sh-text-2">Starting checks the patient in and starts the consultation.</p>
          <Pill variant="primary" icon={Video} className="max-[1023px]:min-h-[44px]" onClick={() => void start()}>
            Start video visit
          </Pill>
        </div>
      )}

      {state.kind === 'busy' && (
        <p className="flex items-center gap-[8px] text-[14px] text-sh-text-2" role="status">
          <Icon icon={Loader} size={16} className="animate-spin" /> {state.word}
        </p>
      )}

      {state.kind === 'refused' && (
        <div className="flex flex-col items-start gap-[10px]" role="alert">
          <p className="flex items-start gap-[8px] text-[14px] text-sh-text">
            <Icon icon={AlertTriangle} size={16} className="mt-[2px] shrink-0 text-sh-warn-fg" /> {state.message}
          </p>
          {state.reason === 'consent-required' && patientId && (
            <>
              <p className="text-[14px] text-sh-text-2">Ask {patientFirstName}: “Do you agree to receive care by video today?”</p>
              <Pill variant="primary" icon={CheckCircle2} className="max-[1023px]:min-h-[44px]" onClick={() => void consentAndStart(patientId)}>
                {patientFirstName} agrees: record and start
              </Pill>
            </>
          )}
          {state.reason !== 'not-allowed' && state.reason !== 'unavailable' && (
            <Pill
              variant="control"
              className="max-[1023px]:min-h-[44px]"
              onClick={() => void (state.started && state.reason !== 'ended' ? rejoin(state.started) : start())}
            >
              Try again
            </Pill>
          )}
        </div>
      )}

      {state.kind === 'in-call' && (
        <div className="flex flex-col gap-[10px]">
          <JitsiRoom
            {...roomOf(state.join)}
            displayName={clinicianName}
            waitingFor={`Waiting for ${patientFirstName} to join`}
            onOthers={setOthers}
            onLeft={() => setState({ kind: 'left', started: state.started })}
            className="aspect-video w-full"
          />
          <div className="flex justify-end">
            <EndButton onEnd={() => void end(state.started)} />
          </div>
        </div>
      )}

      {state.kind === 'left' && (
        <div className="flex flex-col items-start gap-[10px]">
          <p className="text-[14px] text-sh-text-2">You left the call. The video visit is still open for {patientFirstName}.</p>
          <div className="flex gap-[8px]">
            <Pill variant="primary" icon={Video} onClick={() => void rejoin(state.started)}>
              Rejoin
            </Pill>
            <EndButton onEnd={() => void end(state.started)} />
          </div>
        </div>
      )}

      {state.kind === 'ended' && <p className="text-[14px] text-sh-text-2">The video visit has ended. Finish the visit as usual.</p>}
    </Card>
  )
}

/** Ending is for everyone, so it asks once before it goes. */
function EndButton({ onEnd }: { onEnd: () => void }) {
  const [asking, setAsking] = useState(false)
  if (!asking)
    return (
      <Pill variant="outline" icon={PhoneOff} onClick={() => setAsking(true)}>
        End video visit
      </Pill>
    )
  return (
    <span className="flex items-center gap-[8px]">
      <span className="text-[14px] text-sh-text">End it for everyone?</span>
      <Pill variant="crit" icon={PhoneOff} onClick={onEnd}>
        End
      </Pill>
      <Pill variant="ghost" onClick={() => setAsking(false)}>
        Keep the call
      </Pill>
    </span>
  )
}

/** The card's corner: how long the call has run once the patient is in, else who it waits for. */
function PanelStatus({ state, others }: { state: PanelState; others: number }) {
  const [seconds, setSeconds] = useState(0)
  const live = state.kind === 'in-call' && others > 0
  useEffect(() => {
    if (!live) return
    const t = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(t)
  }, [live])
  if (state.kind === 'in-call')
    return live ? (
      <StatusPill icon={Video} word={`In call ${clock(seconds)}`} tone="norm" />
    ) : (
      <StatusPill icon={Loader} word="Waiting" tone="pend" />
    )
  if (state.kind === 'ended') return <StatusPill icon={CheckCircle2} word="Ended" tone="neu" />
  return null
}
