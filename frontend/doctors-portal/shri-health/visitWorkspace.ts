// SHRI_HEALTH: the clinician visit workspace (W17, #635): everything for one visit on one screen.
// Behind VITE_FEATURE_VISIT_WORKSPACE (off by default). Who sees which column follows Vimal's
// decisions on #635 (7693863660): MD and APP the whole workspace; RN starts a consultation and
// documents; MA sees the Waiting state and the chart read-only. A part a role may not read is
// hidden, never an error. The server checks every action regardless.
import { hasPermission, signedInUser } from './opd'

/** The workspace is off unless the build sets VITE_FEATURE_VISIT_WORKSPACE=on. */
export function visitWorkspaceOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_VISIT_WORKSPACE === 'on'
}

export interface WorkspaceAccess {
  /** The chart column (vitals, problems, results…), read-only for MA. */
  chart: boolean
  chartReadOnly: boolean
  /** The visit column (note, orders, prescriptions, plan). */
  visit: boolean
  /** The assist column (copilot, to-do, care gaps, stroke flowsheet). */
  assist: boolean
  /** May press Start consultation. */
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
  const documents = (prescriber || nurse) && has('notes:create')
  return {
    ...NONE,
    chart: true,
    chartReadOnly: !documents,
    visit: documents,
    assist: prescriber,
    start: (prescriber || nurse) && has('appointments:status'),
    finish: prescriber && has('notes:sign') && has('encounters:close'),
  }
}

/** The signed-in user's access. Without the real API (sample data) every part shows, as a doctor. */
export function currentWorkspaceAccess(): WorkspaceAccess | null {
  const real = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__
  return workspaceAccess(real ? (signedInUser()?.roles ?? []) : ['MD'], hasPermission)
}
