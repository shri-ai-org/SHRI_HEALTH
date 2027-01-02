/**
 * The patient portal's own loader for the clinic's Jitsi server (D134; #635 Stage 4). The script
 * comes from the server `joinMyVideoVisit` names, never the public meet.jit.si. The portal keeps
 * its own copy so it never imports the doctors' portal.
 */

/** The part of JitsiMeetExternalAPI the portal uses. */
export interface PortalJitsiApi {
  addListener(event: string, fn: (payload?: unknown) => void): void
  executeCommand(command: string, ...args: unknown[]): void
  isVideoMuted(): Promise<boolean>
  dispose(): void
}
type PortalJitsiCtor = new (domain: string, options: Record<string, unknown>) => PortalJitsiApi

declare global {
  interface Window {
    JitsiMeetExternalAPI?: PortalJitsiCtor
  }
}

let loading: Promise<PortalJitsiCtor> | null = null

/** Jitsi's own script, from the visit's video server, once per page. A page that already has it (a test's stand-in) uses that. */
export function loadPortalJitsi(domain: string): Promise<PortalJitsiCtor> {
  if (window.JitsiMeetExternalAPI) return Promise.resolve(window.JitsiMeetExternalAPI)
  if (!loading) {
    loading = new Promise<PortalJitsiCtor>((resolve, reject) => {
      const s = document.createElement('script')
      s.src = `https://${domain}/external_api.js`
      s.async = true
      s.onload = () => {
        if (window.JitsiMeetExternalAPI) return resolve(window.JitsiMeetExternalAPI)
        loading = null // so "Try again" loads it again
        reject(new Error('The video service did not load.'))
      }
      s.onerror = () => {
        loading = null
        s.remove()
        reject(new Error('The video service could not be reached.'))
      }
      document.head.appendChild(s)
    })
  }
  return loading
}

/**
 * Room options for the patient: Jitsi's pre-join screen is on, so the patient sees their camera,
 * picks a microphone and speaker and tests audio before entering (Vimal 7938559955: the camera and
 * mic check for Thu 24). The patient is shown only as "Patient" (portal.yaml joinMyVideoVisit).
 */
export function patientRoomOptions(roomName: string, jwt: string, parentNode: HTMLElement): Record<string, unknown> {
  return {
    roomName,
    jwt,
    parentNode,
    width: '100%',
    height: '100%',
    userInfo: { displayName: 'Patient' },
    configOverwrite: {
      prejoinConfig: { enabled: true },
      prejoinPageEnabled: true,
      disableDeepLinking: true,
      readOnlyName: true,
      disableInviteFunctions: true,
      startWithAudioMuted: false,
      startWithVideoMuted: false,
    },
    interfaceConfigOverwrite: { SHOW_JITSI_WATERMARK: false, SHOW_WATERMARK_FOR_GUESTS: false, MOBILE_APP_PROMO: false },
  }
}
