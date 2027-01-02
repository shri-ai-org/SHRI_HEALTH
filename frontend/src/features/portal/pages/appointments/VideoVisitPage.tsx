import { Clock, LogOut, Video } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import type { PortalAppointment, VideoVisitJoin } from '../../../../api/generated/model'
import { Alert, Button, formatTime } from '../../../../design-system'
import { cn } from '../../../../design-system/lib/cn'
import { usePortalApi } from '../../api/portalApi'
import { useResource } from '../../api/useResource'
import { Link } from '../../router'
import { AsyncPanel, Card, formatLongDay, PageHeader } from '../../ui'
import { cameraChanged, FALLBACK_START, POOR_GRACE_MS, qualityChanged, shouldSwitchOff, switchedOff } from '../../audioOnly'
import { QUALITY_HINT, QUALITY_LABEL, useConnectionQuality, type ConnectionQuality } from '../../connectionQuality'
import { useVideoJoin } from '../../useVideoJoin'
import { isJoinableVideoVisit, joinClosed, REFUSAL_TEXT, videoJoinWindow } from '../../videoVisit'
import { loadPortalJitsi, patientRoomOptions, type PortalJitsiApi } from '../../videoRoom'

/*
 * The patient's video visit (#635 Stage 4; Vimal 7887030636, 7938559955): Join opens this page from
 * 10 minutes before the start; it waits for the clinician (asking every 10 s), then shows the call
 * inside the portal, starting with Jitsi's pre-join screen as the camera and mic check. Behind
 * VITE_FEATURE_PATIENT_VIDEO (off). The join token stays in memory, never in a URL.
 */
export function VideoVisitPage({ appointmentId }: { appointmentId: string }) {
  const api = usePortalApi()
  const appt = useResource(() => api.getAppointment(appointmentId), [appointmentId])
  return (
    <>
      <PageHeader title="Video visit" description="For a medical emergency, call 911." back={{ to: `/appointments/${appointmentId}`, label: 'Visit details' }} />
      <AsyncPanel resource={appt} label="this video visit">
        {(a) => <VideoVisit appointment={a} />}
      </AsyncPanel>
    </>
  )
}

function VideoVisit({ appointment: a }: { appointment: PortalAppointment }) {
  const api = usePortalApi()
  const [now, setNow] = useState(() => new Date())
  const win = videoJoinWindow(a, now)
  // `now` only moves before the window opens, so a call in progress is never cut off mid-call.
  const usable = isJoinableVideoVisit(a, now)
  // Before the window opens, look again each 30 s so Join appears on time without a reload.
  useEffect(() => {
    if (win.open || !usable) return
    const t = setInterval(() => setNow(new Date()), 30_000)
    return () => clearInterval(t)
  }, [win.open, usable])
  const [left, setLeft] = useState(false)
  const { state, retry } = useVideoJoin(a.id, (id) => api.joinMyVideoVisit(id), usable && win.open && !left)
  const when = `${formatLongDay(a.startAt, a.timeZone)} at ${formatTime(a.startAt, a.timeZone)}`

  if (a.telehealth && joinClosed(a, now))
    return <Alert tone="info" title="This video visit has ended.">Joining closes 60 minutes after the visit's end time. If you still need to talk with your care team, call the clinic or book a new visit.</Alert>
  if (!usable) return <Alert tone="info" title="This appointment is not an upcoming video visit." />
  if (left)
    return (
      <div className="max-w-3xl">
      <Card>
        <p className="text-base font-semibold text-ink">You left the video visit.</p>
        <p className="mt-1 text-sm text-ink-muted">If you left by mistake, you can join again while the visit is open.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button icon={<Video aria-hidden="true" size={16} />} onClick={() => { setLeft(false); retry() }}>
            Join again
          </Button>
          <Link to="/" className="inline-flex min-h-11 items-center rounded-lg border border-border bg-surface-1 px-4 text-sm font-semibold text-ink hover:bg-surface-2">
            Back to home
          </Link>
        </div>
      </Card>
      </div>
    )
  if (!win.open)
    return (
      <Waiting icon={<Clock aria-hidden="true" size={22} />} title={`Your video visit with ${a.provider.displayName} is ${when}.`}>
        You can join from {formatTime(win.opensAt.toISOString(), a.timeZone)}, 10 minutes before the start. This page opens the visit for you then.
      </Waiting>
    )
  if (state.phase === 'joined') return <CallFrame join={state.join} onLeave={() => setLeft(true)} onRetry={retry} />
  if (state.phase === 'stopped')
    return (
      <Alert tone={state.refusal.kind === 'not-found' ? 'warning' : 'critical'} title={REFUSAL_TEXT[state.refusal.kind]}>
        {state.refusal.kind === 'failed' ? (
          <Button variant="outline" className="mt-3" onClick={retry}>
            Try again
          </Button>
        ) : state.refusal.kind === 'not-found' ? (
          <Link to="/appointments" className="inline-flex min-h-11 items-center font-semibold underline underline-offset-2">
            See your appointments
          </Link>
        ) : null}
      </Alert>
    )
  return (
    <Waiting icon={<Video aria-hidden="true" size={22} className="motion-safe:animate-pulse" />} title="Waiting room" live>
      {state.phase === 'waiting' ? REFUSAL_TEXT[state.refusal.kind] : 'Connecting to your visit…'} Your visit with {a.provider.displayName} is {when}. Keep this page open; the visit opens here when your doctor joins.
    </Waiting>
  )
}

function Waiting({ icon, title, live, children }: { icon: ReactNode; title: string; live?: boolean; children: ReactNode }) {
  return (
    <div className="max-w-3xl">
    <Card>
      <div className="flex items-start gap-4">
        <span aria-hidden="true" className="flex size-12 shrink-0 items-center justify-center rounded-full bg-primary-50 text-primary-700">
          {icon}
        </span>
        <div>
          <h2 className="text-lg font-semibold text-ink">{title}</h2>
          <p className="mt-1 text-sm text-ink-muted" {...(live ? { role: 'status', 'aria-live': 'polite' } : {})}>
            {children}
          </p>
        </div>
      </div>
      <p className="mt-4 border-t border-border-soft pt-3 text-sm text-ink-muted">You will need a camera, a microphone and a good internet connection. Before you enter, you can check your camera and microphone.</p>
    </Card>
    </div>
  )
}

/** The call, inside the portal. Jitsi's pre-join screen comes first; Leave ends it on this device. */
function CallFrame({ join, onLeave, onRetry }: { join: VideoVisitJoin; onLeave: () => void; onRetry: () => void }) {
  const host = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState('')
  const leaveRef = useRef(onLeave)
  useEffect(() => {
    leaveRef.current = onLeave
  })
  const { quality, reportFailure } = useConnectionQuality()
  const roomRef = useRef<PortalJitsiApi | null>(null)
  // The camera is only touched once the patient is in the room, never on Jitsi's pre-join screen.
  const [joined, setJoined] = useState(false)
  const [camera, setCamera] = useState(FALLBACK_START)
  const [seenQuality, setSeenQuality] = useState(quality)
  if (seenQuality !== quality) {
    setSeenQuality(quality)
    setCamera((c) => qualityChanged(c, quality))
  }
  const qualityRef = useRef(quality)
  useEffect(() => {
    qualityRef.current = quality
  }, [quality])

  useEffect(() => {
    let live = true
    let room: PortalJitsiApi | null = null
    loadPortalJitsi(join.domain)
      .then((Jitsi) => {
        if (!live || !host.current) return
        room = new Jitsi(join.domain, patientRoomOptions(join.roomName, join.token, host.current))
        roomRef.current = room
        room.addListener('readyToClose', () => leaveRef.current())
        // The call's own trouble signals: the media connection failed, or the device slept.
        room.addListener('peerConnectionFailure', () => reportFailure())
        room.addListener('suspendDetected', () => reportFailure())
        room.addListener('videoConferenceJoined', () => live && setJoined(true))
        room.addListener('videoMuteStatusChanged', (e) => {
          if (live) setCamera((c) => cameraChanged(c, !(e as { muted?: boolean } | undefined)?.muted, qualityRef.current))
        })
      })
      .catch((e: unknown) => live && setFailed(e instanceof Error ? e.message : 'The video service could not be reached.'))
    return () => {
      live = false
      roomRef.current = null
      room?.dispose()
    }
  }, [join.domain, join.roomName, join.token, reportFailure])

  // Audio-only fallback: Poor for POOR_GRACE_MS turns the patient's camera off (asking the call first,
  // so a camera that is already off is never toggled on).
  const switchOff = joined && shouldSwitchOff(camera, quality)
  useEffect(() => {
    if (!switchOff) return
    let live = true
    const t = setTimeout(() => {
      const room = roomRef.current
      void room?.isVideoMuted().then((muted) => {
        if (!live || roomRef.current !== room) return
        if (muted) return setCamera((c) => cameraChanged(c, false, 'poor'))
        room?.executeCommand('toggleVideo')
        setCamera(switchedOff)
      })
    }, POOR_GRACE_MS)
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [switchOff])

  const cameraOn = () => {
    const room = roomRef.current
    void room?.isVideoMuted().then((muted) => {
      if (muted && roomRef.current === room) room?.executeCommand('toggleVideo')
    })
  }

  if (failed)
    return (
      <Alert tone="critical" title={failed}>
        Check your internet connection, then try again. If it keeps happening, call the clinic.
        <div className="mt-3">
          <Button variant="outline" onClick={onRetry}>
            Try again
          </Button>
        </div>
      </Alert>
    )
  return <FullScreen quality={quality} camera={camera} cameraOn={cameraOn} onLeave={onLeave} host={host} />
}

/*
 * The call fills the whole screen on phones and desktops (QA 23 Dec): the room on top, one bar at
 * the bottom with the quality dot and Leave, and the audio-only notice above them, so Leave never
 * moves. Above the portal header and menus (z-40), below dialogs (z-50) so the session warning still
 * shows. The page behind doesn't scroll while the call is open.
 */
function FullScreen({
  quality,
  camera,
  cameraOn,
  onLeave,
  host,
}: {
  quality: ConnectionQuality
  camera: { autoOff: boolean }
  cameraOn: () => void
  onLeave: () => void
  host: RefObject<HTMLDivElement | null>
}) {
  const self = useRef<HTMLElement>(null)
  useEffect(() => {
    const before = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    self.current?.focus()
    return () => {
      document.body.style.overflow = before
    }
  }, [])
  return (
    <section ref={self} tabIndex={-1} aria-label="Video visit" className="fixed inset-0 z-[45] flex flex-col bg-ink outline-none">
      <div ref={host} className="min-h-0 w-full flex-1" />
      <div className="flex flex-col gap-3 border-t border-border-soft bg-surface-1 px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        {camera.autoOff ? (
          <Alert
            tone="warning"
            title="Your camera is off to keep the sound clear."
            actions={
              <Button variant="outline" icon={<Video aria-hidden="true" size={16} />} onClick={cameraOn}>
                Turn camera on
              </Button>
            }
          >
            {quality === 'poor'
              ? 'The connection is weak. Your doctor can still hear you.'
              : 'Your camera is still off. Turn it on when you’re ready.'}
          </Alert>
        ) : (
          <p role="status" aria-live="polite" className="text-sm text-ink-muted empty:hidden">
            {QUALITY_HINT[quality]}
          </p>
        )}
        <div className="flex items-center justify-between gap-3">
          <QualityDot quality={quality} />
          <Button variant="outline" icon={<LogOut aria-hidden="true" size={16} />} onClick={onLeave}>
            Leave visit
          </Button>
        </div>
      </div>
    </section>
  )
}

const DOT: Record<ConnectionQuality, string> = {
  good: 'bg-success-fg',
  unknown: 'bg-success-fg',
  fair: 'bg-warning-fg',
  poor: 'bg-critical-fg',
  offline: 'bg-critical-fg',
}

/** The connection-quality dot: a colour and the word, announced when it changes. */
function QualityDot({ quality }: { quality: ConnectionQuality }) {
  return (
    <div role="status" aria-live="polite" className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-full border border-border-soft bg-surface-1 px-3 text-sm font-semibold text-ink">
      <span aria-hidden="true" className={cn('size-2.5 rounded-full', DOT[quality])} />
      Connection: {QUALITY_LABEL[quality]}
    </div>
  )
}
