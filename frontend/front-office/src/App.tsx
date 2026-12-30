import type { ReactNode } from 'react'
import { Routes, Route, Navigate, useLocation, useParams } from 'react-router-dom'
import { AppLayout } from './layouts/AppLayout'
import { ThemeProvider } from './contexts/ThemeProvider'
import { ToastProvider } from './components/ui/ToastProvider'
import { FrontOfficeHomePage } from './pages/FrontOfficeHomePage'
import { DictationPreviewPage } from './pages/dev/DictationPreviewPage'
import { PatientsPage } from './pages/PatientsPage'
import { PreRegistrationsPage } from './pages/PreRegistrationsPage'
import { preRegistrationOn } from '../shri-health/preRegistration'
import { RegisterFromPortalPage } from './pages/register/RegisterFromPortalPage'
import { PatientProfilePage } from './pages/PatientProfilePage'
import { DoctorDirectoryPage } from './pages/DoctorDirectoryPage'
import { RegisterDoctorPage } from './pages/RegisterDoctorPage'
import { DoctorProfilePage } from './pages/DoctorProfilePage'
import { OutpatientsPage } from './pages/OutpatientsPage'
import { NeuroChecksPage } from './pages/NeuroChecksPage'
import { GuestPassPage } from './pages/GuestPassPage'
import { ActivityAnalyticsPage } from './pages/ActivityAnalyticsPage'
import { GuestPassPrintPage } from './pages/GuestPassPrintPage'
import { EnquiryEstimatePage } from './pages/EnquiryEstimatePage'
import { MlcPage } from './pages/MlcPage'
import { BillingPage } from './pages/BillingPage'
import { InpatientsPage } from './pages/InpatientsPage'
import { PaymentDetailPage } from './pages/PaymentDetailPage'
import { PaymentReceiptPage } from './pages/PaymentReceiptPage'
import { BillPrintHost } from './components/payment/BillPrintHost'
import { NotFoundPage } from './pages/NotFoundPage'
import { todayKey } from './domain/time'
import { useStoreValue } from './hooks/useStore'
import { getAdmissionById } from './domain/admissionSelectors'
// TEMPORARY — no source screen (frontend/docs/SCREEN_PORT.md): demo steps 3 and 6.
import { PatientInsurancePage, TemporaryInsuranceRedirect } from '../shri-health/TemporaryRoutes'
import { homeFor } from '../shri-health/admin/access'
import { AdminArea } from '../shri-health/admin/AdminArea'
import { REAL_API } from '../shri-health/client'
import { useSession } from '../../src/api/session'
import { indiaServicesOn, inpatientsOn } from '../shri-health/indiaFeatures'
import { foRedesignOn } from '../shri-health/foRedesign'
import { useMayRoom } from '../shri-health/rooming'
import { MaWorkspacePage } from './pages/MaWorkspacePage'

const FO_V2 = foRedesignOn()

/**
 * Starts the page afresh when its query changes — Register opened from the
 * search box carries what was typed (?name= / ?mobile=). Keyed on the query
 * only, never on every navigation, so a flow opening over a page never
 * resets it.
 */
function FreshOnQuery({ children }: { children: ReactNode }) {
  const { search } = useLocation()
  return <div key={search}>{children}</div>
}

/** An old address that now lives elsewhere: goes there, keeping whatever
 *  the old link carried in its query (an open flow, a filter). */
function KeepQueryRedirect({ to }: { to: string }) {
  const { search } = useLocation()
  const [path, fixed = ''] = to.split('?')
  const query = new URLSearchParams(fixed)
  for (const [key, value] of new URLSearchParams(search)) if (!query.has(key)) query.set(key, value)
  const rest = query.toString()
  return <Navigate to={rest ? `${path}?${rest}` : path} replace />
}

/** Old links to /appointments/new (with a doctor or slot in router state)
 *  open the schedule flow over Patients › Outpatients, carrying that starting point. */
function ScheduleRedirect() {
  const location = useLocation()
  const state = (location.state ?? {}) as { providerId?: string; slot?: string; date?: string }
  const params = new URLSearchParams({ flow: 'schedule' })
  if (state.providerId) params.set('doctor', state.providerId)
  if (state.slot) {
    params.set('date', state.date ?? todayKey())
    params.set('slot', state.slot)
  }
  return <Navigate to={`/patients/outpatients?${params.toString()}`} replace />
}

/** Old links to /admissions/discharge (with an admission in router state)
 *  open the discharge flow over Patients › Inpatients. */
function DischargeRedirect() {
  const location = useLocation()
  const admissionId = (location.state as { admissionId?: string } | null)?.admissionId
  const params = new URLSearchParams({ flow: 'discharge' })
  if (admissionId) params.set('admission', admissionId)
  return <Navigate to={`/patients/inpatients?${params.toString()}`} replace />
}

/** An admission has no page of its own any more — it lives on the patient's
 *  profile. */
function AdmissionRedirect() {
  const { admissionId } = useParams<{ admissionId: string }>()
  const admission = useStoreValue(getAdmissionById, admissionId ?? '')
  return <Navigate to={admission ? `/patients/${admission.patientId}` : '/patients/inpatients'} replace />
}

// No auth route — no authentication or backend infrastructure is built here
// (none exists to integrate with). The app opens straight into the shared
// Care Entry workspace.
/** "/": the front-desk home, or the administration screens for an administrator when the app first opens
 *  (only with the API, where those screens exist). React Router numbers its history entries; 0 is the first. */
function HomeRoute() {
  const { state } = useSession()
  const mayRoom = useMayRoom()
  const firstPage = ((window.history.state as { idx?: number } | null)?.idx ?? 0) === 0
  const to = REAL_API && state.status === 'signed-in' ? homeFor(state.session.user.roles, firstPage) : null
  // The redesign gives the roles that room (MA, RN) their own workspace here (VITE_FEATURE_FO_REDESIGN).
  if (!to && FO_V2 && mayRoom) return <MaWorkspacePage />
  return to ? <Navigate to={to} replace /> : <FrontOfficeHomePage />
}

function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        {/* "Print bill" prints from any page or flow, without leaving it. */}
        <BillPrintHost />
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/" element={<HomeRoute />} />
            {/* Insurance (demo step 3, M9): from the patient profile; the old address redirects. */}
            <Route path="/temporary/insurance/:patientId" element={<TemporaryInsuranceRedirect />} />

            {/* Patients — one list; finding a patient is the search in the app bar */}
            {/* Patients — one place, three views: everyone, outpatients, inpatients */}
            <Route path="/patients" element={<PatientsPage />} />
            <Route path="/patients/outpatients" element={<OutpatientsPage />} />
            {inpatientsOn() ? <Route path="/patients/inpatients" element={<InpatientsPage />} /> : null}
            {/* SHRI_HEALTH: the neuro checks worklist (#635 section B item 3); the page itself checks the switch and the role. */}
            {REAL_API ? <Route path="/patients/neuro-checks" element={<NeuroChecksPage />} /> : null}
            {preRegistrationOn() ? <Route path="/patients/pre-registrations" element={<PreRegistrationsPage />} /> : null}
            <Route path="/patients/search" element={<Navigate to="/patients" replace />} />
            <Route path="/patients/:uhid" element={<PatientProfilePage />} />
            <Route path="/patients/:uhid/insurance" element={<PatientInsurancePage />} />
            <Route
              path="/register/new"
              element={
                <FreshOnQuery>
                  <RegisterFromPortalPage />
                </FreshOnQuery>
              }
            />

            {/* Doctors */}
            <Route path="/doctors" element={<DoctorDirectoryPage />} />
            <Route path="/doctors/register" element={<RegisterDoctorPage />} />
            {/* Legacy path — doctor availability lives in the schedule flow. */}
            <Route path="/doctors/availability" element={<KeepQueryRedirect to="/patients/outpatients?flow=schedule" />} />
            <Route path="/doctors/:providerId" element={<DoctorProfilePage />} />

            {/* Old Outpatients, Appointments and Queue addresses lead to
                Patients › Outpatients; scheduling is a flow over the page. */}
            <Route path="/outpatients" element={<KeepQueryRedirect to="/patients/outpatients" />} />
            <Route path="/appointments/new" element={<ScheduleRedirect />} />
            <Route path="/appointments" element={<KeepQueryRedirect to="/patients/outpatients" />} />
            <Route path="/op-queue" element={<KeepQueryRedirect to="/patients/outpatients?filter=waiting" />} />

            {/* Services */}
            {/* Guest Pass, Enquiry & Estimate and MLC are India's (ID kinds, mobile, medico-legal): behind
                VITE_FEATURE_INDIA_SERVICES, off, their addresses lead to Not found (live test 28 Dec; Vimal 8146244042). */}
            {!indiaServicesOn() ? null : <Route path="/services/guest-pass" element={<GuestPassPage />} />}
            {!indiaServicesOn() ? null : <Route path="/services/guest-pass/print" element={<GuestPassPrintPage />} />}
            {!indiaServicesOn() ? null : <Route path="/services/enquiry" element={<EnquiryEstimatePage />} />}
            {!indiaServicesOn() ? null : <Route path="/services/mlc" element={<MlcPage />} />}

            {/* Billing — one page; collecting happens in the billing flow */}
            <Route path="/billing" element={<BillingPage />} />
            {/* SHRI_HEALTH: the administrator's area (read only; each screen checks its permission). */}
            {REAL_API ? <Route path="/admin/*" element={<AdminArea />} /> : null}
            <Route path="/activity-analytics" element={<ActivityAnalyticsPage />} />
            <Route path="/reports" element={<Navigate to="/activity-analytics" replace />} />
            <Route path="/billing/bills" element={<Navigate to="/billing?filter=all" replace />} />

            {/* Old Inpatients addresses lead to Patients › Inpatients; admit and
                discharge are flows over the page. */}
            {inpatientsOn() ? <Route path="/admissions" element={<KeepQueryRedirect to="/patients/inpatients" />} /> : null}
            {inpatientsOn() ? <Route path="/admissions/new" element={<Navigate to="/patients?flow=admit" replace />} /> : null}
            {inpatientsOn() ? <Route path="/admissions/list" element={<Navigate to="/patients/inpatients" replace />} /> : null}
            {inpatientsOn() ? <Route path="/admissions/beds" element={<Navigate to="/patients/inpatients?filter=beds" replace />} /> : null}
            {inpatientsOn() ? <Route path="/admissions/discharge" element={<DischargeRedirect />} /> : null}
            {inpatientsOn() ? <Route path="/admissions/:admissionId" element={<AdmissionRedirect />} /> : null}

            {/* Payments — the old list pages now land on Billing's filters, and
                Collect Payment opens the billing flow; one bill and its
                receipt keep their own pages. */}
            <Route path="/payments" element={<Navigate to="/billing" replace />} />
            <Route path="/payments/pending" element={<Navigate to="/billing?filter=due" replace />} />
            <Route path="/payments/history" element={<Navigate to="/billing?filter=all" replace />} />
            <Route path="/payments/collect" element={<Navigate to="/billing?filter=due" replace />} />
            <Route path="/payments/:paymentId" element={<PaymentDetailPage />} />
            <Route path="/payments/:paymentId/receipt" element={<PaymentReceiptPage />} />

            {/* Legacy paths kept working so older links don't dead-end */}
            <Route path="/front-office" element={<Navigate to="/" replace />} />
            {!indiaServicesOn() ? null : <Route path="/services/attendant-pass" element={<Navigate to="/services/guest-pass" replace />} />}
            {!indiaServicesOn() ? null : <Route path="/front-office/attendant-pass" element={<Navigate to="/services/guest-pass" replace />} />}
            {!indiaServicesOn() ? null : <Route path="/front-office/enquiry" element={<Navigate to="/services/enquiry" replace />} />}
            {!indiaServicesOn() ? null : <Route path="/front-office/mlc" element={<Navigate to="/services/mlc" replace />} />}

            {/* Anything else: say so, inside the shell, instead of silently
                landing on the dashboard. */}
            {/* DEV ONLY: the dictation field preview (D126); never in a build. */}
            {import.meta.env.DEV ? <Route path="/dev/dictation-preview" element={<DictationPreviewPage />} /> : null}
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </ThemeProvider>
  )
}

export default App
