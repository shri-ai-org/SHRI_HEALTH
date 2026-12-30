// SHRI_HEALTH: who may see the front office's Administration area (Vimal on #85, 18 Nov): the
// navigation entry is shown only to the administrator (role ADM), and each screen inside it only
// with its read permission, from GET /me (the server checks every read regardless).
import { useEffect, useState } from 'react'

import { getMe } from '../../../src/api/generated/endpoints/platform/platform'
import { useSession } from '../../../src/api/session'
import { showAiSettings } from './aiSettings'
import { showPasswordResets } from './passwordResets'

/** The admin screens and the permission each one reads with (the contract's x-permission). */
export const ADMIN_SECTIONS = [
  { path: 'users', label: 'Users and roles', permission: 'roles:read' },
  { path: 'audit', label: 'Audit trail', permission: 'audit-events:read' },
  { path: 'fhir', label: 'FHIR R4 view', permission: 'patients:read' },
  { path: 'integrations', label: 'Partner messages', permission: 'integration-messages:read' },
  // "Forgot password?" approvals (#85): only with VITE_FEATURE_PASSWORD_HELP=on (sectionsFor).
  { path: 'password-resets', label: 'Password resets', permission: 'password-resets:read' },
  // The AI switches per feature and per role (D125, D128): only with VITE_FEATURE_ADMIN_AI_SETTINGS=on.
  { path: 'ai-features', label: 'AI features', permission: 'ai-settings:read' },
] as const

export type AdminSection = (typeof ADMIN_SECTIONS)[number]

let mePermissions: Promise<ReadonlySet<string>> | null = null
let readFor: string | null = null

/**
 * The signed-in user's permissions, read once per user. A failed read gives an empty set (fail
 * closed) and is not kept, so opening the area again reads /me again instead of staying empty.
 */
export function permissionsFor(userId: string): Promise<ReadonlySet<string>> {
  if (!mePermissions || readFor !== userId) {
    readFor = userId
    const forget = () => {
      if (readFor === userId) mePermissions = null
      return new Set<string>()
    }
    mePermissions = getMe().then((res) => (res.status === 200 ? new Set(res.data.permissions) : forget()), forget)
  }
  return mePermissions
}

/** Where "/" opens for a user: the administration screens for an administrator who isn't also front desk,
 *  otherwise the front-desk home (null). Live test 28 Dec: admins landed on the check-in list. Only when the
 *  app first opens (`firstPage`), so the sidebar's Dashboard link still opens the front-desk home (Vimal's
 *  review of #912). */
export function homeFor(roles: readonly string[], firstPage = true): '/admin' | null {
  return firstPage && roles.includes('ADM') && !roles.includes('FD') ? '/admin' : null
}

/** The sections a set of permissions opens, in menu order. */
export function sectionsFor(permissions: ReadonlySet<string>): AdminSection[] {
  return ADMIN_SECTIONS.filter((s) =>
    s.path === 'password-resets' ? showPasswordResets(permissions) : s.path === 'ai-features' ? showAiSettings(permissions) : permissions.has(s.permission),
  )
}

export interface AdminAccess {
  /** The signed-in user is the administrator: the navigation shows the Administration entry. */
  isAdmin: boolean
  /** Their permissions once read; null while reading or for anyone who isn't the administrator. */
  permissions: ReadonlySet<string> | null
}

export function useAdminAccess(): AdminAccess {
  const { state } = useSession()
  const user = state.status === 'signed-in' ? state.session.user : null
  const isAdmin = Boolean(user?.roles.includes('ADM'))
  const [permissions, setPermissions] = useState<ReadonlySet<string> | null>(null)
  useEffect(() => {
    if (!user || !isAdmin) return
    let live = true
    void permissionsFor(user.id).then((p) => live && setPermissions(p))
    return () => {
      live = false
    }
  }, [user, isAdmin])
  return { isAdmin, permissions: isAdmin ? permissions : null }
}
