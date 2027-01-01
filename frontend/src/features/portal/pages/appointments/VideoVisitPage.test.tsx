import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../api/client'
import type { PortalAppointment, VideoVisitJoin } from '../../../../api/generated/model'
import { axeViolations } from '../../../../test/axe'
import { PortalApiContext, type PortalApi } from '../../api/portalApi'
import { PortalRouter } from '../../router'
import { JoinVideo } from './AppointmentPages'
import { VideoVisitPage } from './VideoVisitPage'

// Synthetic data only (D12).
const APPT_ID = '00000000-0000-4000-8000-0000000000a1'
const START = new Date('2026-12-24T18:00:00Z')

function appointment(over: Partial<PortalAppointment> = {}): PortalAppointment {
  return {
    id: APPT_ID,
    startAt: START.toISOString(),
    endAt: new Date(START.getTime() + 20 * 60_000).toISOString(),
    timeZone: 'America/Los_Angeles',
    status: 'booked',
    telehealth: true,
    provider: { id: 'p1', displayName: 'Dr. Avery Test' },
    appointmentType: { id: 't1', name: 'Video follow-up' },
    facility: { id: 'f1', name: 'Test Clinic' },
    ...over,
  } as PortalAppointment
}

const JOIN: VideoVisitJoin = { domain: 'video.example.invalid', roomName: 'room-synthetic', token: 'synthetic-jwt', expiresAt: '2026-12-24T18:02:00Z', role: 'participant' }

function waitingError() {
  return new ApiError({ type: 'about:blank', title: 'Not started', status: 409, code: 'invalid-state-transition' } as never)
}

function setup(api: Partial<PortalApi>) {
  return render(
    <PortalApiContext.Provider value={api as PortalApi}>
      <PortalRouter>
        <VideoVisitPage appointmentId={APPT_ID} />
      </PortalRouter>
    </PortalApiContext.Provider>,
  )
}

describe('VideoVisitPage', () => {
  const made: Array<{ domain: string; options: Record<string, unknown> }> = []
  const listeners = new Map<string, (payload?: unknown) => void>()
  const commands: string[] = []
  let videoMuted = false
  beforeEach(() => {
    made.length = 0
    listeners.clear()
    commands.length = 0
    videoMuted = false
    window.JitsiMeetExternalAPI = class {
      constructor(domain: string, options: Record<string, unknown>) {
        made.push({ domain, options })
      }
      addListener(event: string, fn: (payload?: unknown) => void) {
        listeners.set(event, fn)
      }
      executeCommand(command: string) {
        commands.push(command)
        if (command === 'toggleVideo') videoMuted = !videoMuted
      }
      isVideoMuted() {
        return Promise.resolve(videoMuted)
      }
      dispose() {}
    }
  })
  afterEach(() => {
    vi.useRealTimers()
    delete window.JitsiMeetExternalAPI
  })

  it('before the window, says when Join opens and asks nothing', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 60 * 60_000) })
    const join = vi.fn()
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: join })
    expect(await screen.findByText(/You can join from 9:50 AM/)).toBeInTheDocument()
    expect(join).not.toHaveBeenCalled()
    expect(await axeViolations()).toEqual([])
  })

  it('waits for the doctor, then opens the call with the pre-join check and the patient shown as Patient', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true, now: new Date(START.getTime() - 5 * 60_000) })
    const join = vi.fn<(id: string) => Promise<VideoVisitJoin>>().mockRejectedValueOnce(waitingError()).mockResolvedValueOnce(JOIN)
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: join })
    expect(await screen.findByText(/Your doctor will join shortly/)).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(join).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('region', { name: 'Video visit' })).toBeInTheDocument()
    expect(made).toHaveLength(1)
    expect(made[0]?.domain).toBe('video.example.invalid')
    expect(made[0]?.options).toMatchObject({ roomName: 'room-synthetic', jwt: 'synthetic-jwt', userInfo: { displayName: 'Patient' }, configOverwrite: { prejoinConfig: { enabled: true } } })
    expect(window.location.href).not.toContain('synthetic-jwt')
  })

  it('shows the connection-quality dot in words, and Poor with a hint when the call reports a failure', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    const status = await screen.findByText(/^Connection:/)
    expect(status).toHaveTextContent('Connection: Connected')
    expect(status).toHaveAttribute('role', 'status')
    await waitFor(() => expect(listeners.has('peerConnectionFailure')).toBe(true))
    act(() => listeners.get('peerConnectionFailure')?.())
    expect(screen.getByText(/^Connection:/)).toHaveTextContent('Connection: Poor')
    expect(screen.getByText(/turn off your camera to keep the sound/)).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })

  it('turns the camera off after 5 seconds of Poor, says so, and turns it back on only when the patient taps', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true, now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    await waitFor(() => expect(listeners.has('videoConferenceJoined')).toBe(true))
    act(() => listeners.get('videoConferenceJoined')?.())
    act(() => listeners.get('peerConnectionFailure')?.())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4_000)
    })
    expect(commands).toEqual([])
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_500)
    })
    expect(commands).toEqual(['toggleVideo'])
    act(() => listeners.get('videoMuteStatusChanged')?.({ muted: true }))
    expect(screen.getByText('Your camera is off to keep the sound clear.')).toBeInTheDocument()
    expect(screen.getByText('The connection is weak. Your doctor can still hear you.')).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
    await act(async () => {
      screen.getByRole('button', { name: 'Turn camera on' }).click()
    })
    expect(commands).toEqual(['toggleVideo', 'toggleVideo'])
    act(() => listeners.get('videoMuteStatusChanged')?.({ muted: false }))
    expect(screen.queryByText('Your camera is off to keep the sound clear.')).toBeNull()
    // Still Poor: the patient's choice stands.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000)
    })
    expect(commands).toHaveLength(2)
  })

  it('says the camera is still off once the connection recovers', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true, now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    await waitFor(() => expect(listeners.has('videoConferenceJoined')).toBe(true))
    act(() => listeners.get('videoConferenceJoined')?.())
    act(() => listeners.get('peerConnectionFailure')?.())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_500)
    })
    act(() => listeners.get('videoMuteStatusChanged')?.({ muted: true }))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(31_000)
    })
    expect(screen.getByText('Your camera is still off. Turn it on when you’re ready.')).toBeInTheDocument()
    expect(commands).toEqual(['toggleVideo'])
  })

  it('never touches the camera before the patient is in the room, or a camera already off', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true, now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    await waitFor(() => expect(listeners.has('peerConnectionFailure')).toBe(true))
    act(() => listeners.get('peerConnectionFailure')?.())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000)
    })
    expect(commands).toEqual([])
    videoMuted = true
    act(() => listeners.get('videoConferenceJoined')?.())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000)
    })
    expect(commands).toEqual([])
    expect(screen.queryByText('Your camera is off to keep the sound clear.')).toBeNull()
  })

  it('Leave ends the call on this device and offers Join again', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    await userEvent.click(await screen.findByRole('button', { name: 'Leave visit' }))
    expect(screen.getByText('You left the video visit.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Join again' })).toBeInTheDocument()
  })

  it('the call fills the screen with Leave in its bottom bar; the page behind stops scrolling until Leave', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 5 * 60_000) })
    setup({ getAppointment: async () => appointment(), joinMyVideoVisit: async () => JOIN })
    const leave = await screen.findByRole('button', { name: 'Leave visit' })
    const call = screen.getByRole('region', { name: 'Video visit' })
    expect(call.className).toMatch(/fixed inset-0/)
    expect(call).toContainElement(leave)
    await waitFor(() => expect(document.activeElement).toBe(call))
    expect(document.body.style.overflow).toBe('hidden')
    await userEvent.click(leave)
    expect(document.body.style.overflow).toBe('')
  })

  it('an in-person or canceled appointment gets no call', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 5 * 60_000) })
    const join = vi.fn()
    setup({ getAppointment: async () => appointment({ telehealth: false }), joinMyVideoVisit: join })
    expect(await screen.findByText('This appointment is not an upcoming video visit.')).toBeInTheDocument()
    expect(join).not.toHaveBeenCalled()
  })
  it('Join closes 60 minutes after the end time, even when checked in (Vimal 8109903697)', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() + 4 * 60 * 60_000) })
    const join = vi.fn()
    setup({ getAppointment: async () => appointment({ status: 'checked-in' }), joinMyVideoVisit: join })
    expect(await screen.findByText('This video visit has ended.')).toBeInTheDocument()
    expect(join).not.toHaveBeenCalled()
  })
  // Vimal 8022688179: "Start consultation" checks the patient in, so the portal sees checked-in.
  it.each([
    ['an hour before the start', -60],
    ['after the end time', 60],
  ])('a checked-in video visit joins at once, %s', async (_when, offsetMin) => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() + offsetMin * 60_000) })
    const join = vi.fn(async () => { throw waitingError() })
    setup({ getAppointment: async () => appointment({ status: 'checked-in' }), joinMyVideoVisit: join })
    await waitFor(() => expect(join).toHaveBeenCalledWith(APPT_ID))
    expect(screen.queryByText('This appointment is not an upcoming video visit.')).not.toBeInTheDocument()
  })

  it('a checked-in in-person appointment gets no call', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 5 * 60_000) })
    const join = vi.fn()
    setup({ getAppointment: async () => appointment({ status: 'checked-in', telehealth: false }), joinMyVideoVisit: join })
    expect(await screen.findByText('This appointment is not an upcoming video visit.')).toBeInTheDocument()
    expect(join).not.toHaveBeenCalled()
  })

  it('the visit details show Join video visit at once for a checked-in video visit', () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(START.getTime() - 60 * 60_000) })
    render(
      <PortalRouter>
        <JoinVideo appointment={appointment({ status: 'checked-in' })} />
      </PortalRouter>,
    )
    expect(screen.getByRole('button', { name: 'Join video visit' })).toBeInTheDocument()
  })
})
