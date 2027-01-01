/**
 * Shri Health — the whole app, at the root. Every routed screen in the
 * registry (`src/atlas/registry.ts`) keeps the address, `:id` and query the
 * old build used, so its deep links still open. Two screens moved to a
 * shorter address: My Day is `/`, the record overview is `/patient/:id`; their
 * old addresses make one `replace` hop.
 *
 * There is no sign-in: the portal opens straight on the doctor's dashboard,
 * My Day. An old `/login` link (with or without `?next=`) makes one hop to
 * where it was going. Each screen still checks the persona's capability
 * against its own `permission` — a screen the persona cannot use shows the
 * refusal, whatever the reason.
 */

import { MotionConfig } from 'framer-motion'
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'

import { ROUTED_SCREENS, isBare, screen, type ScreenSpec } from '@/atlas/registry'
import { useSession } from '@/store/session'

import { CreditsPage } from './app/CreditsPage'
import { AppShell } from './app/AppShell'
import { PatientDemoPage } from './telehealth/PatientDemoPage'
import { landingFor, mayOpen } from './app/landing'
import { NightPrompt } from './app/NightPrompt'
import { canonical } from './app/paths'
import { RouteBoundary } from './app/RouteBoundary'
import { Toast } from './app/Toast'
import { useShriKeys } from './lib/useShriKeys'
import { MyDayPage } from './myday/MyDayPage'
import { RecordPage } from './record/RecordPage'
import { Denied } from './screens/Denied'
import { NotFound } from './screens/NotFound'
import { OWN_STATES, SCREEN_COMPONENTS } from './screens/registry'
import { WorkInProgressPage } from './app/WorkInProgressPage'
import { NoteToVisitPage, PatientEntry } from './visit/VisitEntry'
import { VisitWorkspacePage } from './visit/VisitWorkspacePage'
import { consultationPageOn, visitWorkspaceOn } from '../../shri-health/visitWorkspace'
import { WORK_IN_PROGRESS_ROUTES } from './logic/workInProgress'
import { forceState, useForcedState } from './state/ai'
import { useShri } from './state/store'
import { ErrorFrame } from './ui/states'
import { labOrdersOn } from '../../shri-health/labOrders'
import { referralsApiOn } from '../../shri-health/referrals'
import { refillRequestsOn } from '../../shri-health/refills'
import { mediaTabOn } from '../../shri-health/media'
import { staffMessagesOn } from '../../shri-health/staffMessages'

/** Development only: the Copilot preview (dev/CopilotPreview.tsx), with VITE_COPILOT_PREVIEW=on; a production build drops it. */
const CopilotPreview = import.meta.env.DEV && import.meta.env.VITE_COPILOT_PREVIEW === 'on' ? lazy(() => import('./dev/CopilotPreview')) : null
/** Development only: the history-search preview (dev/HistorySearchPreview.tsx), with VITE_HISTORY_SEARCH_PREVIEW=on; a production build drops it. */
const HistorySearchPreview = import.meta.env.DEV && import.meta.env.VITE_HISTORY_SEARCH_PREVIEW === 'on' ? lazy(() => import('./dev/HistorySearchPreview')) : null

/** Screens whose old address now makes one hop to a new one. */
const MOVED = new Set(['S-06-01', 'S-06-11'])
/**
 * SHRI_HEALTH: with the API, screens with no service behind them yet are not routed at all, so
 * no address opens sample data (they answer "not found"): inpatients (S-08), orders and results
 * (S-09, Thulasi's), discharge (S-13), imaging (S-15), pharmacy (S-16), stroke (S-18), video
 * visits (S-27) and the stroke assistant, and in the clinic screens co-sign, reports, results,
 * cohorts, session templates, blocks and referrals. The rail already leaves them out (NavRail).
 */
const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__
/** A visit's lab orders (S-09-03) and a new lab order (S-09-01), with VITE_FEATURE_LAB_ORDERS=on; their addresses leave the work-in-progress list. */
const LAB_ORDER_SCREENS = REAL_API && labOrdersOn() ? ['S-09-01', 'S-09-03'] : []
/** Sent referrals (S-05-06, #606), with VITE_FEATURE_REFERRALS_API=on; its address leaves the work-in-progress list. */
const REFERRAL_SCREENS = REAL_API && referralsApiOn() ? ['S-05-06'] : []
const NO_SERVICE_PREFIXES = ['S-08-', 'S-09-', 'S-13-', 'S-15-', 'S-16-', 'S-18-', 'S-27-']
const NO_SERVICE = new Set(['S-28-09', 'S-06-09', 'S-05-04', 'S-05-05', 'S-05-06', 'S-05-10'])
/** Screens under a hidden prefix that the API serves: the study viewer, for a report's illustrative images (#386). */
const WITH_SERVICE = new Set(['S-15-04', ...LAB_ORDER_SCREENS, ...REFERRAL_SCREENS])
/** False for a screen that would show sample data with the API. */
function routedWithApi(id: string): boolean {
  if (WITH_SERVICE.has(id)) return true
  return !NO_SERVICE.has(id) && !NO_SERVICE_PREFIXES.some((p) => id.startsWith(p))
}
/** Refill requests (S-06-21), Messages (S-06-23) and the record's Media tab (S-06-22, #635 W11): only with the API
 *  and their flags on (VITE_FEATURE_REFILL_REQUESTS, VITE_FEATURE_STAFF_MESSAGES, VITE_FEATURE_MEDIA_TAB); never sample data. */
const FLAGGED_OFF = new Set([
  ...(REAL_API && refillRequestsOn() ? [] : ['S-06-21']),
  ...(REAL_API && staffMessagesOn() ? [] : ['S-06-23']),
  ...(REAL_API && mediaTabOn() ? [] : ['S-06-22']),
])
const ROUTED = (REAL_API ? ROUTED_SCREENS.filter((s) => routedWithApi(s.id)) : ROUTED_SCREENS).filter((s) => !FLAGGED_OFF.has(s.id))
/** The command wall draws no shell (`isBare`). Sign-in is bare too, and the one public route. */
const BARE = ROUTED.filter((s) => isBare(s) && s.permission !== 'public')
const SHELLED = ROUTED.filter((s) => !isBare(s) && !MOVED.has(s.id))
const MY_DAY = screen('S-06-01')
const RECORD = screen('S-06-11')

/**
 * The screen or its refusal — decided on every request.
 * A forced DENIED replaces the drawn screen whole: it shows no patient data
 * anywhere, not even the banner (`src/shell/Screen.tsx:182-190`). A forced
 * ERROR does too, unless the screen draws the old frame's states itself.
 */
function Screen({ spec, element }: { spec: ScreenSpec; element?: ReactNode }) {
  const persona = useSession((s) => s.persona)
  const forced = useForcedState()
  const Drawn = SCREEN_COMPONENTS[spec.id]
  const drawn = element !== undefined || Drawn !== undefined
  if (!mayOpen(persona, spec.permission)) return <Denied capability={spec.permission} screenId={drawn ? spec.id : undefined} />
  // Every routed screen is drawn now; a registry entry without a component would be a build defect, not a screen in transit.
  if (!drawn) return <NotFound />
  if (forced === 'DENIED') return <Denied capability={spec.permission} screenId={spec.id} />
  if (forced === 'ERROR' && !OWN_STATES.has(spec.id)) {
    return (
      <div className="mx-auto w-full max-w-[640px] py-[40px]" data-screen-id={spec.id}>
        <ErrorFrame />
      </div>
    )
  }
  return (
    <>
      <NightPrompt spec={spec} />
      {element ?? (Drawn && <Drawn />)}
    </>
  )
}

/** My Day, or — for a persona without it (P-13, P-38) — one hop to where they land. */
function Home() {
  const persona = useSession((s) => s.persona)
  const { search, hash } = useLocation()
  if (!mayOpen(persona, MY_DAY.permission)) {
    const to = landingFor(persona)
    if (to !== '/') return <Navigate replace to={`${to}${search}${hash}`} />
  }
  return <Screen spec={MY_DAY} element={<MyDayPage />} />
}

/** The one hop from an old address to its new one, keeping the query and the hash. */
function Moved() {
  const { pathname, search, hash } = useLocation()
  return <Navigate replace to={`${canonical(pathname)}${search}${hash}`} />
}

/** The old sign-in address: one hop to where it was going (`?next=`), or to My Day. */
function NoSignIn() {
  const { search } = useLocation()
  const next = new URLSearchParams(search).get('next')
  return <Navigate replace to={next && next.startsWith('/') && !next.startsWith('//') ? next : '/'} />
}

export default function ShriApp() {
  const theme = useShri((s) => s.theme)

  // The theme lives on <html data-theme> (§3), so the page backdrop follows it.
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  useShriKeys()

  // A forced state belongs to the screen it was forced on: the old build clears it
  // whenever the screen changes (`src/shell/Screen.tsx:162`), and so does this one.
  const { pathname } = useLocation()
  const shownAt = useRef(pathname)
  useEffect(() => {
    if (shownAt.current === pathname) return
    shownAt.current = pathname
    forceState(null)
  }, [pathname])

  return (
    <MotionConfig reducedMotion="user">
      <div className="shri-root">
        <RouteBoundary resetKey={pathname}>
          <Routes>
            <Route path="/login" element={<NoSignIn />} />
            <Route>
              {BARE.map((s) => (
                <Route key={s.id} path={s.route!} element={<Screen spec={s} />} />
              ))}
              {/* Outside the shell, so the hop paints nothing on the way. */}
              <Route path="/clinician" element={<Moved />} />
              <Route path="/patient/:id/record" element={<Moved />} />
              {/* The patient portal's stand-in, for demonstrations: outside the doctor's shell. */}
              {REAL_API ? null : <Route path="/demo/patient" element={<PatientDemoPage />} />}
              {CopilotPreview ? <Route path="/dev/copilot-preview" element={<Suspense fallback={null}><CopilotPreview /></Suspense>} /> : null}
              {HistorySearchPreview ? <Route path="/dev/history-search-preview" element={<Suspense fallback={null}><HistorySearchPreview /></Suspense>} /> : null}
              <Route element={<AppShell />}>
                <Route index element={<Home />} />
                <Route path="/patient/:id" element={consultationPageOn() ? <PatientEntry record={<Screen spec={RECORD} element={<RecordPage />} />} /> : <Screen spec={RECORD} element={<RecordPage />} />} />
                {/* W17 (#635): the clinician visit workspace, behind VITE_FEATURE_VISIT_WORKSPACE. */}
                {visitWorkspaceOn() ? <Route path="/encounter/:id/workspace" element={<VisitWorkspacePage />} /> : null}
                {/* Stage 2 (#635): before SHELLED, so it wins over the old note screen's route. */}
                {consultationPageOn() ? <Route path="/encounter/:id/note" element={<NoteToVisitPage />} /> : null}
                {SHELLED.map((s) => (
                  <Route key={s.id} path={s.route!} element={<Screen spec={s} />} />
                ))}
                {/* SHRI_HEALTH: orders and referrals come after the demo (Thulasi): with the API their
                    menu items and old addresses open "Work in progress", never Not found or sample data. */}
                {REAL_API ? WORK_IN_PROGRESS_ROUTES.filter(([path]) => !(LAB_ORDER_SCREENS.length > 0 && path.startsWith('/encounter/')) && !(REFERRAL_SCREENS.length > 0 && path.startsWith('/referrals'))).map(([path, feature]) => <Route key={path} path={path} element={<WorkInProgressPage feature={feature} />} />) : null}
                <Route path="/credits" element={<CreditsPage />} />
                <Route path="*" element={<NotFound />} />
              </Route>
            </Route>
          </Routes>
        </RouteBoundary>
        {/* Mounted once, above every route, so a toast shows on the bare screens too. */}
        <Toast />
      </div>
    </MotionConfig>
  )
}
