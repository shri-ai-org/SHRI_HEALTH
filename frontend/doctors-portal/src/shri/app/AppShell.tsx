/**
 * The app surface, edge to edge. It fills the viewport on every device — no
 * page padding, no bezel, no outer radius — and the page backdrop paints the
 * canvas behind it (see `html.shri-active` in tokens.css). Its padding (§3.4:
 * 22 / 26, 16 at the sides on a phone) folds in the safe-area insets, so
 * nothing lands under a notch or the home indicator.
 *
 * `overflow-x: clip`, not `hidden`: nothing can push the page sideways, and it
 * makes no scroll container, so the rail's `sticky` still sticks. Drawers,
 * modals, the toast, the tab bar and the assistant bubble are `fixed` to the
 * viewport. The content row caps at 1920px on ultrawide screens; the surface
 * behind it still runs the full width.
 */

import { AnimatePresence } from 'framer-motion'
import { useCallback, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { useAdmissionService } from '@/api/admissions'

import { selectScrim, useShri } from '../state/store'
import { Scrim } from '../ui/Scrim'

import { CodeBeacon } from '../telehealth/CodeBeacon'
import { freshStart } from '../telehealth/freshStart'
import { useLeader } from '../telehealth/leader'
import { useRoomWatch } from '../telehealth/roomWatch'
import { RxCourier } from '../telehealth/RxCourier'
import { useWaitingAlerts } from '../telehealth/waitingAlerts'
import { WaitingBar } from '../telehealth/WaitingBar'
import { AI_ASSISTANT_ON, assistantOfferedAt } from '../logic/assistant'
import { roomForBubble } from '../logic/bubbleRoom'
import { useAiActive } from '../state/ai'

import { AppBar } from './AppBar'
import { AssistantBubble } from './AssistantBubble'
import { AssistantDrawer } from './AssistantDrawer'
import { NavRail, NavTabBar } from './NavRail'
import { OverlayHost } from './OverlayHost'
import { RouteBoundary } from './RouteBoundary'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

export function AppShell() {
  // The front office, simulated: allocates the bed and completes each admission as its step falls due (`@/api/admissions`).
  useAdmissionService()
  const railOpen = useShri((s) => s.railOpen)
  const scrimOn = useShri(selectScrim)
  const closeTop = useShri((s) => s.closeTop)
  // The video visits start fresh on every load of the doctor's portal: all Waiting, a new demonstration code.
  useState(freshStart)
  const { pathname } = useLocation()
  const aiOn = useAiActive()
  const navigate = useNavigate()
  // A patient waiting in a video call: asked of the hospital's Jitsi, announced with a chime and a notice on this computer.
  // One tab per browser asks the Jitsi server and says the demo code; every tab shows the alert.
  const leader = useLeader()
  useRoomWatch(leader)
  useWaitingAlerts(
    useCallback((visitId: string) => navigate(`/tele/session/${visitId}`, { state: { join: true } }), [navigate]),
    leader,
  )

  return (
    <div className="min-h-dvh w-full overflow-x-clip bg-sh-surface pb-(--shell-pb) pl-[max(26px,var(--sa-l))] pr-[max(26px,var(--sa-r))] pt-(--shell-pt) max-sm:pb-[calc(var(--tabbar-h)_+_16px_+_var(--sa-b))] max-sm:pl-[max(16px,var(--sa-l))] max-sm:pr-[max(16px,var(--sa-r))]">
      <div className="mx-auto w-full max-w-[1920px]">
        <AppBar />

        <div
          className="mt-[18px] grid gap-[20px] max-sm:block"
          style={{ gridTemplateColumns: `${railOpen ? 220 : 76}px minmax(0, 1fr)` }}
        >
          <NavRail />
          {/* Room at the foot for the fixed assistant bubble (62px, 30px up; above the tab bar on a phone),
              so the page's last line scrolls clear of it. Only where the bubble shows. Desktop: 30 + 62 − 22 (shell) + 8 gap = 78;
              phone: the shell already clears the tab bar, so 62 + 8 = 70 (live test 28 Dec: 54 left the last 8 px under it). */}
          <main className={roomForBubble(AI_ASSISTANT_ON, aiOn, assistantOfferedAt(pathname)) ? 'min-w-0 pb-[78px] max-sm:pb-[70px]' : 'min-w-0'}>
            <RouteBoundary resetKey={pathname}>
              <Outlet />
            </RouteBoundary>
          </main>
        </div>
      </div>

      <NavTabBar />

      {/* One scrim for every scrim-backed overlay; clicking it closes the top one. */}
      <AnimatePresence>
        {scrimOn && <Scrim key="scrim" onClick={closeTop} className="z-40" />}
      </AnimatePresence>

      {/* A patient waiting in a video call: a floating alert over every screen until the doctor joins. */}
      {/* SHRI_HEALTH: the three below are the sample telehealth demo (sample calls, and video rooms on an outside
          Jitsi server joined on every page); with the API there is no telehealth yet, so none of them runs. */}
      {REAL_API ? null : <WaitingBar />}
      {/* A signed tele-prescription on its way to the patient's portal page, through the visit's video room. */}
      {REAL_API ? null : <RxCourier />}
      {/* This load's demonstration code, said where patient demo pages on any device can hear it. */}
      {leader && !REAL_API && <CodeBeacon />}
      <OverlayHost />
      {/* The assistant bubble and drawer, behind the AI_ASSISTANT_ON flag (logic/assistant.ts). */}
      {AI_ASSISTANT_ON && <AssistantDrawer />}
      {AI_ASSISTANT_ON && <AssistantBubble />}
    </div>
  )
}
