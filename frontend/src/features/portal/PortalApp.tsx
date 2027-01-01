import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { API_BASE, onUnauthenticated, setCsrfSessionPath, setCsrfToken } from '../../api/client'
import type { PortalSession } from '../../api/generated/model'
import { useActivityKeepAlive } from '../../api/activityKeepAlive'
import { IdleTimeoutWarning, Spinner } from '../../design-system'
import { PortalApiContext, type PortalApi } from './api/portalApi'
import { demoSignInOn, pathEnabled, PORTAL_REDESIGN_CLASS, PORTAL_THEME_CLASSES, portalDesignOn, portalMessagesOn, portalRedesignOn, REAL_API } from './features'
import { connected, PASSWORD_HELP_PATHS, PASSWORD_HELP_STATUS_PATH, passwordHelpOn } from './passwordHelp'
import { PasswordHelpRequestPage, PasswordHelpStatusPage } from './pages/auth/PasswordHelpPages'
import { PasswordHelpPreviewBar, previewHandlers } from './pages/auth/PasswordHelpPreview'
import './portal.css'
import './portalTheme.css'
import './redesign/redesign.css'
import { PortalShell } from './PortalShell'
import { matchPath, PortalRouter, useRouter } from './router'
import { SessionContext, type SessionApi } from './session'
import { DemographicsPage, ESignaturePage } from './pages/AccountPages'
import { AppointmentsPage, UpcomingAppointmentPage, VideoConsultPage, VisitSummaryPage } from './pages/appointments/AppointmentPages'
import { VideoVisitPage } from './pages/appointments/VideoVisitPage'
import { SchedulePage } from './pages/appointments/SchedulePage'
import { SetUpAccountPage } from './pages/auth/SetUpAccountPage'
import { SignInPage, type SignedOutReason } from './pages/auth/SignInPage'
import { BillingPage } from './pages/BillingPage'
import { HomePage } from './pages/HomePage'
import { ComposePage, MessagesPage } from './pages/MessagePages'
import { MessageThreadPage, MessageThreadsPage, NewMessagePage } from './pages/MessageThreadPages'
import { NotFoundPage } from './pages/NotFoundPage'
import { CreditsPage } from './pages/CreditsPage'
import { PatientEducationPage, PrescriptionsPage, RefillConfirmationPage } from './pages/PrescriptionPages'
import { PatientDocumentsPage, ReportsPage } from './pages/records/DocumentsAndReportsPages'
import { DocumentTemplatePage, DocumentTemplatesPage } from './pages/records/DocumentTemplatePages'
import { HealthTrendsPage } from './pages/records/HealthTrendsPage'
import {
  AllergiesPage,
  AllergyDetailPage,
  HealthIssueDetailPage,
  HealthIssuesPage,
  ImmunizationDetailPage,
  ImmunizationsPage,
  TestResultDetailPage,
  TestResultsPage,
} from './pages/records/RecordPages'

type Route = { pattern: string; render: (p: Record<string, string>) => ReactNode }

/** The old sample folders (Inbox, Sent, Trash), shown only without the real API. */
const MESSAGE_FOLDER_ROUTES: Route[] = [
  { pattern: '/messages', render: () => <MessagesPage folder="inbox" /> },
  { pattern: '/messages/inbox', render: () => <MessagesPage folder="inbox" /> },
  { pattern: '/messages/sent', render: () => <MessagesPage folder="sent" /> },
  { pattern: '/messages/trash', render: () => <MessagesPage folder="trash" /> },
  { pattern: '/messages/compose', render: () => <ComposePage /> },
]

/** With the messages switch: threads on the real API. `/messages/inbox` stays as the menu's address. */
const MESSAGE_THREAD_ROUTES: Route[] = [
  { pattern: '/messages', render: () => <MessageThreadsPage /> },
  { pattern: '/messages/inbox', render: () => <MessageThreadsPage /> },
  { pattern: '/messages/compose', render: () => <NewMessagePage /> },
  { pattern: '/messages/:threadId', render: (p) => <MessageThreadPage threadId={p.threadId ?? ''} /> },
]

/** The old portal's screens, at readable URLs that carry only opaque IDs (D13). */
const ROUTES: Route[] = [
  { pattern: '/', render: () => <HomePage /> },
  { pattern: '/test-results', render: () => <TestResultsPage /> },
  { pattern: '/test-results/:resultId', render: (p) => <TestResultDetailPage resultId={p.resultId ?? ''} /> },
  { pattern: '/health-issues', render: () => <HealthIssuesPage /> },
  { pattern: '/health-issues/:issueId', render: (p) => <HealthIssueDetailPage issueId={p.issueId ?? ''} /> },
  { pattern: '/health-trends', render: () => <HealthTrendsPage /> },
  { pattern: '/allergies', render: () => <AllergiesPage /> },
  { pattern: '/allergies/:allergyId', render: (p) => <AllergyDetailPage allergyId={p.allergyId ?? ''} /> },
  { pattern: '/immunizations', render: () => <ImmunizationsPage /> },
  { pattern: '/immunizations/:immunizationId', render: (p) => <ImmunizationDetailPage immunizationId={p.immunizationId ?? ''} /> },
  { pattern: '/patient-documents', render: () => <PatientDocumentsPage /> },
  { pattern: '/reports', render: () => <ReportsPage /> },
  { pattern: '/document-templates', render: () => <DocumentTemplatesPage /> },
  { pattern: '/document-templates/:templateId', render: (p) => <DocumentTemplatePage templateId={p.templateId ?? ''} /> },
  { pattern: '/appointments', render: () => <AppointmentsPage /> },
  { pattern: '/appointments/schedule', render: () => <SchedulePage /> },
  { pattern: '/appointments/:appointmentId', render: (p) => <UpcomingAppointmentPage appointmentId={p.appointmentId ?? ''} /> },
  { pattern: '/appointments/:appointmentId/reschedule', render: (p) => <SchedulePage rescheduleId={p.appointmentId ?? ''} /> },
  { pattern: '/visit-summaries/:visitSummaryId', render: (p) => <VisitSummaryPage visitSummaryId={p.visitSummaryId ?? ''} /> },
  ...(portalMessagesOn() ? MESSAGE_THREAD_ROUTES : MESSAGE_FOLDER_ROUTES),
  { pattern: '/prescriptions', render: () => <PrescriptionsPage /> },
  { pattern: '/prescriptions/requests/:refillRequestId', render: (p) => <RefillConfirmationPage refillRequestId={p.refillRequestId ?? ''} /> },
  { pattern: '/billing', render: () => <BillingPage /> },
  { pattern: '/video-consult', render: () => <VideoConsultPage /> },
  { pattern: '/video-visit/:appointmentId', render: (p) => <VideoVisitPage appointmentId={p.appointmentId ?? ''} /> },
  { pattern: '/patient-education', render: () => <PatientEducationPage /> },
  { pattern: '/demographics', render: () => <DemographicsPage /> },
  { pattern: '/e-signature', render: () => <ESignaturePage /> },
  { pattern: '/credits', render: () => <CreditsPage /> },
]

const SIGNED_OUT_PATHS = ['/sign-in', '/set-up-account', '/invite']

/** The idle warning shows 60 seconds before the server's idle expiry (`idleExpiresAt`; D129), as for staff. */
const IDLE_WARN_BEFORE_MS = 60_000

// Nobody signed in: the portal goes straight to the patient realm's sign-in form, as the staff
// apps do (#304, same rule). A guard against a redirect loop: the tab counts its trips to the form
// in sessionStorage (a count and a time only, no patient data). A browser back here still signed
// out twice in a row, each within a minute, stops being redirected and sees one line, "Sign-in
// didn't complete. Try again.", whose link starts the sign-in again. Normally nobody sees it.
// Without sessionStorage the portal just keeps redirecting: the realm always shows its form
// (prompt=login), so each trip stops there. The portal's own Sign in page never shows for this.
const SIGN_IN_TRIES_KEY = 'shri.portal.signInTries'
/** A return later than this after the last trip starts a new count. */
const SIGN_IN_TRY_WINDOW_MS = 60_000
/** Back still signed out after this many trips in a row: stop redirecting. */
const SIGN_IN_MAX_TRIES = 2

/** This page load's answer, once asked, and whether it has left already: React's development
 *  double render and double effect must not count or send the browser twice. */
let autoSignInDecision: boolean | undefined
let autoSignInLeft = false

/** For tests: forget this page load's answer, as a new page load would. */
export function resetAutoSignInForTests(): void {
  autoSignInDecision = undefined
  autoSignInLeft = false
}

function forgetAutoSignIn(): void {
  try {
    window.sessionStorage.removeItem(SIGN_IN_TRIES_KEY)
  } catch {
    // nothing to forget
  }
}

/** True, and the trip counted, when the portal may go to sign in on its own now. */
function mayAutoSignIn(): boolean {
  try {
    const [count = 0, at = 0] = (window.sessionStorage.getItem(SIGN_IN_TRIES_KEY) ?? '').split(':').map(Number)
    const tries = at > 0 && Date.now() - at < SIGN_IN_TRY_WINDOW_MS ? count : 0
    if (tries >= SIGN_IN_MAX_TRIES) return false
    window.sessionStorage.setItem(SIGN_IN_TRIES_KEY, `${tries + 1}:${Date.now()}`)
    return true
  } catch {
    return true // no storage: keep redirecting; the realm's form stops each trip (prompt=login)
  }
}

function AutoSignIn({ api }: { api: PortalApi }) {
  autoSignInDecision ??= mayAutoSignIn()
  const leaving = autoSignInDecision
  useEffect(() => {
    if (leaving && !autoSignInLeft) {
      autoSignInLeft = true
      api.startSignIn()
    }
  }, [leaving, api])
  if (!leaving) {
    return (
      <main className="mx-auto mt-24 max-w-md px-4 text-center">
        <p className="text-ink">
          Sign-in didn’t complete.{' '}
          <a
            href={`${API_BASE}/portal/auth/login`}
            onClick={(e) => {
              e.preventDefault()
              // A sign-in the patient asked for: a new count of one trip.
              try {
                window.sessionStorage.setItem(SIGN_IN_TRIES_KEY, `1:${Date.now()}`)
              } catch {
                // no storage: nothing to count
              }
              api.startSignIn()
            }}
            className="font-semibold text-primary-700 underline underline-offset-2"
          >
            Try again
          </a>
          .
        </p>
      </main>
    )
  }
  return (
    <div className="flex min-h-dvh items-center justify-center">
      <Spinner label="Taking you to sign in" />
    </div>
  )
}

/** The two password-help pages. With the real API they call it (requestPortalPasswordHelp,
 *  getPortalPasswordHelpStatus; #459); development mock builds get a preview strip to show every state. */
function PasswordHelpRoute({ path }: { path: string }) {
  const [handlers] = useState(() => (REAL_API ? connected : previewHandlers()))
  return (
    <>
      {path === PASSWORD_HELP_STATUS_PATH ? <PasswordHelpStatusPage handlers={handlers} /> : <PasswordHelpRequestPage handlers={handlers} />}
      {REAL_API ? null : <PasswordHelpPreviewBar />}
    </>
  )
}

/**
 * Puts the Stage 5 theme on <html> while the portal is mounted (flag on), and takes it off after.
 * The redesign (its own flag) replaces it: then only the redesign's class goes on.
 */
function usePortalTheme(on: boolean = portalDesignOn(), redesign: boolean = portalRedesignOn()): void {
  useEffect(() => {
    const classes: readonly string[] = redesign ? [PORTAL_REDESIGN_CLASS] : on ? PORTAL_THEME_CLASSES : []
    if (classes.length === 0) return
    const root = document.documentElement
    root.classList.add(...classes)
    return () => root.classList.remove(...classes)
  }, [on, redesign])
}

export function PortalApp({ api }: { api: PortalApi }) {
  usePortalTheme()
  return (
    <PortalApiContext.Provider value={api}>
      <PortalRouter>
        <Gate api={api} />
      </PortalRouter>
    </PortalApiContext.Provider>
  )
}

type GateState =
  | { kind: 'checking' }
  | { kind: 'leaving' }
  | { kind: 'signed-out'; reason?: SignedOutReason }
  | { kind: 'signed-in'; session: PortalSession }

function Gate({ api }: { api: PortalApi }) {
  const { path, navigate } = useRouter()
  const [state, setState] = useState<GateState>({ kind: 'checking' })
  // The status for the 401 listener, set with the state (not in an effect), as in the staff session.
  const signedInRef = useRef(false)

  const signedIn = useCallback((session: PortalSession) => {
    forgetAutoSignIn()
    setCsrfToken(session.csrfToken)
    signedInRef.current = true
    setState({ kind: 'signed-in', session })
  }, [])

  const ended = useCallback(
    (reason?: SignedOutReason) => {
      setCsrfToken(null)
      signedInRef.current = false
      setState(reason ? { kind: 'signed-out', reason } : { kind: 'signed-out' })
      if (reason) navigate('/sign-in', { replace: true })
    },
    [navigate],
  )

  useEffect(() => {
    // The portal's CSRF token comes from its own session (ADR-0013 §5).
    setCsrfSessionPath('/portal/auth/session')
    let live = true
    // Reading the session never counts as activity, so it doesn't extend the idle timer.
    api.getSession().then(
      (session) => live && signedIn(session),
      () => live && ended(),
    )
    return () => {
      live = false
    }
  }, [api, signedIn, ended])

  // Any call answered 401: the server has ended the session.
  useEffect(
    () =>
      onUnauthenticated(() => {
        if (signedInRef.current) ended('ended')
      }),
    [ended],
  )

  const signOut = useCallback(
    (reason: 'signed-out' | 'expired' = 'signed-out') => {
      if (reason === 'signed-out') {
        // The patient chose to sign out: the session ends here and at the patient realm, then the
        // realm's sign-in form opens (it always asks, prompt=login), so someone else can sign in at
        // once. If the call fails, the page says "signed out" and starts nothing, as before.
        signedInRef.current = false
        setState({ kind: 'leaving' })
        api.signOut().then(
          () => {
            setCsrfToken(null)
            api.startSignIn()
          },
          () => ended('signed-out'),
        )
        return
      }
      void api.signOut().catch(() => undefined)
      ended(reason)
    },
    [api, ended],
  )

  const refresh = useCallback(async () => {
    signedIn(await api.refreshSession())
  }, [api, signedIn])

  // The local clock says a limit has passed: end the session only if the server agrees, as the
  // staff session does. A failed read fails closed.
  const expired = useCallback(async () => {
    try {
      const s = await api.getSession()
      const now = Date.now()
      if (Date.parse(s.idleExpiresAt) > now && Date.parse(s.expiresAt) > now) return signedIn(s)
    } catch {
      // Ended on the server, or unreachable: sign out here too.
    }
    signOut('expired')
  }, [api, signedIn, signOut])

  const session = state.kind === 'signed-in' ? state.session : null
  // Activity keeps the session alive, at most one refresh a minute (D129).
  useActivityKeepAlive({ idleExpiresAt: session?.idleExpiresAt ?? null, warnBeforeMs: IDLE_WARN_BEFORE_MS, refresh })
  const sessionApi = useMemo<SessionApi | null>(() => (session ? { session, signOut, refresh } : null), [session, signOut, refresh])

  // "Forgot password?" (#85; demo servers only, VITE_FEATURE_PASSWORD_HELP): public pages that need
  // no session, so they show whether or not someone is signed in.
  if (passwordHelpOn() && PASSWORD_HELP_PATHS.includes(path)) return <PasswordHelpRoute path={path} />

  if (state.kind === 'checking') {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label="Opening your portal" />
      </div>
    )
  }

  if (state.kind === 'leaving') {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label="Signing out" />
      </div>
    )
  }

  if (state.kind === 'signed-out') {
    // Enrolment comes before any sign-in: the realm account doesn't exist until the invitation is
    // used. The emailed link opens `/invite#t=…` (D124); `/set-up-account` is kept for older links.
    if (path === '/invite' || path === '/set-up-account') return <SetUpAccountPage />
    // Sign-in leaves for the realm and comes back through `/portal/auth/callback`, which sets the
    // cookie and returns to the portal. Nobody signed in: straight there (AutoSignIn). Signed out,
    // timed out or ended: the page says why and waits for the patient's click.
    // On a demo server (D121) the page stays, so a new patient can use the demo sign-in.
    if (!state.reason && !demoSignInOn()) return <AutoSignIn api={api} />
    return <SignInPage reason={state.reason} onDemoSignIn={signedIn} />
  }

  if (SIGNED_OUT_PATHS.includes(path)) {
    // Signed in and on a sign-in URL (for example after Back): go home instead.
    queueMicrotask(() => navigate('/', { replace: true }))
    return null
  }

  let page: ReactNode = <NotFoundPage />
  for (const route of ROUTES.filter((r) => pathEnabled(r.pattern))) {
    const params = matchPath(route.pattern, path)
    if (params) {
      page = route.render(params)
      break
    }
  }

  return (
    <SessionContext.Provider value={sessionApi}>
      <PortalShell>
        {/* key: each page starts fresh, so state from one record never shows on another. */}
        <div key={path}>{page}</div>
      </PortalShell>
      <IdleTimeoutWarning
        idleExpiresAt={state.session.idleExpiresAt}
        expiresAt={state.session.expiresAt}
        // The dialog shows its own busy and error state; a failed refresh lets the patient retry.
        onStaySignedIn={refresh}
        warnBeforeMs={IDLE_WARN_BEFORE_MS}
        onSignOut={() => signOut('signed-out')}
        onExpired={() => void expired()}
      />
    </SessionContext.Provider>
  )
}
