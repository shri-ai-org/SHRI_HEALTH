// SHRI_HEALTH: the clinician visit workspace (W17, #635): everything for one visit on one screen.
// Behind VITE_FEATURE_VISIT_WORKSPACE (off by default). Who sees which column follows Vimal's
// decisions on #635 (7693863660, as amended): MD and APP the whole workspace, including Start
// consultation; RN and MA see the Waiting state and the chart read-only, and room and call in the
// patient where they do today. A part a role may not read is hidden, never an error. The server
// checks every action regardless.
import { hasPermission, signedInUser } from './opd'

/** The workspace is off unless the build sets VITE_FEATURE_VISIT_WORKSPACE=on. */
export function visitWorkspaceOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_VISIT_WORKSPACE === 'on'
}

/** The Stage 2 consultation layout (#635) is off unless the build sets VITE_FEATURE_CONSULTATION_V2=on. */
export function consultationV2On(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_CONSULTATION_V2 === 'on'
}

/**
 * The Stage 2 visit page is the way into a visit (#635 Stage 2 "Entry"; Vimal, 22 Dec): with both
 * switches on, Start consultation, the queue and a patient with a visit today open
 * `/encounter/:id/workspace`, and the old `/encounter/:id/note` address redirects there.
 */
export function consultationPageOn(env: Record<string, unknown> = import.meta.env): boolean {
  return visitWorkspaceOn(env) && consultationV2On(env)
}

/** The visit page's address. */
export const workspacePath = (encounterId: string) => `/encounter/${encounterId}/workspace`

export interface WorkspaceAccess {
  /** The chart column (vitals, problems, results…), read-only for MA. */
  chart: boolean
  chartReadOnly: boolean
  /** The visit column (note, orders, prescriptions, plan). */
  visit: boolean
  /** The assist column (copilot, to-do, care gaps, stroke flowsheet). */
  assist: boolean
  /** May press Start consultation: it sets "with provider", so MD and APP only. */
  start: boolean
  /** May press Sign & finish: it also closes the visit, so it needs encounters:close (#639), which
   *  only MD and APP hold. */
  finish: boolean
}

const NONE: WorkspaceAccess = { chart: false, chartReadOnly: true, visit: false, assist: false, start: false, finish: false }

/** What a user with these roles and permissions sees; null when the workspace isn't theirs at all. */
export function workspaceAccess(roles: readonly string[], has: (permission: string) => boolean): WorkspaceAccess | null {
  if (!has('encounters:read')) return null
  const prescriber = roles.some((r) => r === 'MD' || r === 'APP')
  const nurse = roles.includes('RN')
  const assistant = roles.includes('MA')
  if (!prescriber && !nurse && !assistant) return null
  // Only MD and APP work in the visit itself (the note, the orders, Start consultation).
  const documents = prescriber && has('notes:create')
  return {
    ...NONE,
    chart: true,
    chartReadOnly: !documents,
    visit: documents,
    assist: prescriber,
    start: prescriber && has('appointments:status'),
    finish: prescriber && has('notes:sign') && has('encounters:close'),
  }
}

/** The signed-in user's access. Without the real API (sample data) every part shows, as a doctor. */
export function currentWorkspaceAccess(): WorkspaceAccess | null {
  const real = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__
  return workspaceAccess(real ? (signedInUser()?.roles ?? []) : ['MD'], hasPermission)
}
