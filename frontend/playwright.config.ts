import { defineConfig } from '@playwright/test'

// End-to-end tests: the screens against the real API (`npm run e2e`). The dev server runs in its
// real-API mode (dev/realApi.ts), so the backend's development sign-in and a synthetic session
// stand in for real login. Start the backend first: the local stack (infra/compose), or the API
// on 127.0.0.1:8000 as the frontend CI's e2e job does. Synthetic data only.
const port = 5190
/** The doctors' portal's dev server, signed in as the development physician. */
export const doctorsPort = 5191
/** The front office's dev server, signed in as the development front desk. */
export const frontOfficePort = 5192
/** The patient portal's dev server, signed in as SHRI_E2E_PORTAL_PATIENT (when it is set). */
export const portalPort = 5193
/** The front office's dev server, signed in as the development administrator (the AI switch). */
export const frontOfficeAdminPort = 5195
/** The front office as the development medical assistant (ma), for rooming (e2e/roomingCoded.e2e.ts). */
export const frontOfficeMaPort = 5196
/** The doctors' portal as the development physician with the D126 mics on (e2e/doctorDictation.e2e.ts). */
export const doctorsDictationPort = 5197
/** The doctors' portal with the development-only Copilot preview (e2e/doctorCopilotPreview.e2e.ts). */
export const doctorsCopilotPreviewPort = 5198
const portalPatient = process.env.SHRI_E2E_PORTAL_PATIENT

export default defineConfig({
  testDir: 'e2e',
  testMatch: '*.e2e.ts',
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: `http://localhost:${port}`,
    // CI drives the runner's own Chrome, so no browser is downloaded. Locally, set
    // PLAYWRIGHT_CHANNEL=chrome to use an installed Chrome as well.
    ...(process.env.CI || process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL ?? 'chrome' } : {}),
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `npm run dev -- --port ${port} --strictPort`,
      url: `http://localhost:${port}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'fd' },
    },
    {
      // The doctors' portal as the development physician (md), for the doctor's screens
      // (e2e/doctor*.e2e.ts reach it at DOCTORS_URL).
      command: `npm run dev -w doctors-portal -- --port ${doctorsPort} --strictPort`,
      url: `http://localhost:${doctorsPort}`,
      reuseExistingServer: !process.env.CI,
      // The AI features on (their API calls are stubbed in e2e/doctorAi.e2e.ts: no model, no cost).
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'md',
             VITE_FEATURE_AI_NOTE_DRAFT: 'on', VITE_FEATURE_AI_ASSISTANT: 'on',
             VITE_FEATURE_AI_CHART_SUMMARY: 'on',
             VITE_FEATURE_AI_MORNING_BRIEF: 'on', VITE_FEATURE_AI_DIFFERENTIAL: 'on',
             // Refill requests (e2e/doctorRefills.e2e.ts).
             VITE_FEATURE_REFILL_REQUESTS: 'on',
             // A visit's lab orders (e2e/doctorLabOrders.e2e.ts, mocked).
             VITE_FEATURE_LAB_ORDERS: 'on',
             // The user's own to-do notes on My Day (e2e/doctorTodoNotes.e2e.ts, mocked).
             VITE_FEATURE_TODO_NOTES: 'on' },
    },
    {
      // The doctors' portal again, with the D126 mics on (VITE_FEATURE_DICTATION_FIELDS); the
      // server above keeps the flag off, as a build does by default (e2e/doctorDictation.e2e.ts).
      command: `npm run dev -w doctors-portal -- --port ${doctorsDictationPort} --strictPort`,
      url: `http://localhost:${doctorsDictationPort}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'md',
             VITE_FEATURE_DICTATION_FIELDS: 'on' },
    },
    {
      // The doctors' portal with the Copilot preview: the dev server's session stub signs in the development
      // physician, and the preview's answers are synthetic (it calls no API).
      command: `npm run dev -w doctors-portal -- --port ${doctorsCopilotPreviewPort} --strictPort`,
      url: `http://localhost:${doctorsCopilotPreviewPort}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'md', VITE_COPILOT_PREVIEW: 'on', VITE_HISTORY_SEARCH_PREVIEW: 'on', VITE_FEATURE_HISTORY_SEARCH: 'on', VITE_FEATURE_LAB_ORDERS: 'on',
             VITE_FEATURE_DICTATION_FIELDS: 'on' },
    },
    {
      // The front office as the development front desk (fd), for the desk's screens
      // (e2e/desk*.e2e.ts reach it at http://localhost:5192), with the public "Forgot password?"
      // pages on (e2e/frontOfficePasswordHelp.e2e.ts).
      command: `npm run dev -w front-office -- --port ${frontOfficePort} --strictPort`,
      url: `http://localhost:${frontOfficePort}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'fd',
             VITE_FEATURE_PASSWORD_HELP: 'on' },
    },
    {
      // The front office as the development medical assistant (ma), for rooming (e2e/roomingCoded.e2e.ts).
      command: `npm run dev -w front-office -- --port ${frontOfficeMaPort} --strictPort`,
      url: `http://localhost:${frontOfficeMaPort}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'ma' },
    },
    {
      // The front office as the development administrator (adm), for the clinic's AI switch
      // (e2e/aiSwitch.e2e.ts) and the password-reset approvals on the development preview's
      // synthetic requests (e2e/adminPasswordResets.e2e.ts).
      command: `npm run dev -w front-office -- --port ${frontOfficeAdminPort} --strictPort`,
      url: `http://localhost:${frontOfficeAdminPort}`,
      reuseExistingServer: !process.env.CI,
      env: { SHRI_API: 'real', SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443', SHRI_DEV_USER: 'adm', VITE_FEATURE_ADMIN_AI_SETTINGS: 'on',
             VITE_FEATURE_PASSWORD_HELP: 'on' },
    },
    // The patient portal as a synthetic patient whose clinic books online (e2e/portalBooking.e2e.ts),
    // only when SHRI_E2E_PORTAL_PATIENT names one; without it the portal tests skip.
    ...(portalPatient
      ? [
          {
            command: `npm run dev -- --port ${portalPort} --strictPort`,
            url: `http://localhost:${portalPort}`,
            reuseExistingServer: !process.env.CI,
            env: {
              SHRI_API: 'real',
              SHRI_API_URL: process.env.SHRI_API_URL ?? 'https://localhost:8443',
              SHRI_DEV_USER: 'fd',
              SHRI_DEV_PATIENT: portalPatient,
              // The public "Forgot password?" pages (e2e/portalPasswordHelp.e2e.ts).
              VITE_FEATURE_PASSWORD_HELP: 'on',
              // "Request refill" on the Prescriptions page (e2e/portalRequestRefill.e2e.ts).
              VITE_FEATURE_REFILL_REQUESTS: 'on',
              ...(process.env.SHRI_E2E_PORTAL_CLINIC ? { SHRI_DEV_PATIENT_CLINIC: process.env.SHRI_E2E_PORTAL_CLINIC } : {}),
            },
          },
        ]
      : []),
  ],
})
