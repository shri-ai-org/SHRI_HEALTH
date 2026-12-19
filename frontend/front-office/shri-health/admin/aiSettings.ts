// SHRI_HEALTH: the Administration area's "AI features" screen (D125, D128): the clinic-wide AI
// switch and each feature's switch, per role where the answer carries roles. getAiSettings and
// replaceAiSettings (generated client only); changes are sent only on Save, with If-Match. Turning
// a feature off needs a reason, and only then is one sent: the contract requires `reason` when
// `enabled` is false and refuses it otherwise (a role taken away while the feature stays on sends
// none). Behind VITE_FEATURE_ADMIN_AI_SETTINGS.
import { ApiError, etagOf } from '../../../src/api/client'
import { getAiSettings, replaceAiSettings } from '../../../src/api/generated/endpoints/ai/ai'
import type { AiFeatureSettingUpdate, AiSettings, AiSettingsUpdate } from '../../../src/api/generated/model'

export const READ_PERMISSION = 'ai-settings:read'
export const UPDATE_PERMISSION = 'ai-settings:update'

/** The section is off unless the build sets VITE_FEATURE_ADMIN_AI_SETTINGS=on. */
export function aiSettingsOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_ADMIN_AI_SETTINGS === 'on'
}

export function showAiSettings(permissions: ReadonlySet<string>, env: Record<string, unknown> = import.meta.env): boolean {
  return aiSettingsOn(env) && permissions.has(READ_PERMISSION)
}

const FEATURE_NAMES: Record<string, string> = {
  'ambient-documentation': 'Ambient documentation',
  'chart-summary': 'Chart summary',
  'medication-assistance': 'Medication assistance',
  'order-suggestion': 'Order suggestions',
  'history-search': 'History search',
  assistant: 'Assistant',
}

/** A feature's name in plain words; an unknown one (an extensible enum) as it is. */
export function featureName(code: string): string {
  return FEATURE_NAMES[code] ?? code
}

/** The roles a per-role switch can name, in the order the screen shows them. */
export const ROLES = ['MD', 'APP', 'RN', 'MA', 'FD', 'ADM', 'BIL'] as const
const ROLE_NAMES: Record<string, string> = {
  MD: 'Physicians',
  APP: 'Advanced practice providers',
  RN: 'Nurses',
  MA: 'Medical assistants',
  FD: 'Front desk',
  ADM: 'Administrators',
  BIL: 'Billing',
}
export function roleName(code: string): string {
  return ROLE_NAMES[code] ?? code
}

/** One feature as the screen edits it. `roles` is present only for a feature set per role. */
export interface FeatureRow {
  feature: string
  enabled: boolean
  roles?: string[]
  updatedAt?: string
}
export interface Draft {
  clinicEnabled: boolean
  features: FeatureRow[]
}

export function toDraft(s: AiSettings): Draft {
  return {
    clinicEnabled: s.clinicEnabled,
    features: s.features.map((f) => ({
      feature: f.feature,
      enabled: f.enabled,
      ...(f.roles ? { roles: [...f.roles] } : {}),
      ...(f.updatedAt ? { updatedAt: f.updatedAt } : {}),
    })),
  }
}

/** One change Save will send, in words for the confirm step; `off` marks a turn-off (it needs the reason). */
export interface Change {
  text: string
  off: boolean
}

const sameRoles = (a?: string[], b?: string[]) => [...(a ?? [])].sort().join(',') === [...(b ?? [])].sort().join(',')

/** What differs between the settings as read and the draft. */
export function changesBetween(was: Draft, now: Draft): Change[] {
  const out: Change[] = []
  if (was.clinicEnabled !== now.clinicEnabled)
    out.push({ text: now.clinicEnabled ? 'AI features for the clinic: on' : 'AI features for the clinic: off', off: !now.clinicEnabled })
  for (const f of now.features) {
    const before = was.features.find((b) => b.feature === f.feature)
    if (!before) continue
    const name = featureName(f.feature)
    if (before.enabled !== f.enabled) out.push({ text: `${name}: ${f.enabled ? 'on' : 'off'}`, off: !f.enabled })
    for (const r of ROLES) {
      const had = before.roles?.includes(r) ?? false
      const has = f.roles?.includes(r) ?? false
      if (had !== has) out.push({ text: `${name} for ${roleName(r).toLowerCase()}: ${has ? 'on' : 'off'}`, off: !has })
    }
  }
  return out
}

/** True when Save needs a reason: a changed feature ends up turned off (the only case the body carries one). */
export function needsReason(was: Draft, now: Draft): boolean {
  return now.features.some((f) => {
    const before = was.features.find((b) => b.feature === f.feature)
    return !!before && !f.enabled && (before.enabled !== f.enabled || !sameRoles(before.roles, f.roles))
  })
}

export const REASON_MAX = 500

/**
 * The request: the clinic switch and only the features that changed (a feature left out keeps its
 * setting). A changed feature that ends up off carries the reason; one that stays on never does.
 */
export function updateBody(was: Draft, now: Draft, reason: string): AiSettingsUpdate {
  const features: AiFeatureSettingUpdate[] = []
  for (const f of now.features) {
    const before = was.features.find((b) => b.feature === f.feature)
    if (!before || (before.enabled === f.enabled && sameRoles(before.roles, f.roles))) continue
    features.push({
      feature: f.feature as AiFeatureSettingUpdate['feature'],
      enabled: f.enabled,
      ...(f.roles ? { roles: [...f.roles] } : {}),
      // AiFeatureSettingUpdate.reason: required when `enabled` is false, not allowed otherwise.
      ...(!f.enabled ? { reason: reason.trim() } : {}),
    })
  }
  return { clinicEnabled: now.clinicEnabled, ...(features.length ? { features } : {}) }
}

/** Why a call didn't go through, one case per answer the contract defines. */
export type SettingsProblem =
  | { kind: 'forbidden' } // 403: hides the section
  | { kind: 'stale' } // 412
  | { kind: 'invalid' } // 422: a reason missing, or a feature listed twice
  | { kind: 'rate-limited' } // 429
  | { kind: 'session-expired' } // 401
  | { kind: 'error' }

export function settingsProblem(err: unknown): SettingsProblem {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  switch (err.status) {
    case 401:
      return { kind: 'session-expired' }
    case 403:
      return { kind: 'forbidden' }
    case 412:
    case 428:
      return { kind: 'stale' }
    case 422:
      return { kind: 'invalid' }
    case 429:
      return { kind: 'rate-limited' }
    default:
      return { kind: 'error' }
  }
}

export function problemText(p: SettingsProblem): string {
  switch (p.kind) {
    case 'forbidden':
      return 'Your account can’t see the AI settings.'
    case 'stale':
      return 'Someone else changed these settings. Reload to see the current ones.'
    case 'invalid':
      return 'The change was refused: a reason is missing, or a feature was listed twice. Check the changes and try again.'
    case 'rate-limited':
      return 'Too many changes just now. Wait a minute, then try again.'
    case 'session-expired':
      return 'Your session ended. Sign in again to continue.'
    case 'error':
      return 'Something went wrong. Try again.'
  }
}

export type SettingsRead = { kind: 'ok'; settings: AiSettings; etag: string } | { kind: 'problem'; problem: SettingsProblem }

export async function loadAiSettings(): Promise<SettingsRead> {
  try {
    const res = await getAiSettings()
    const etag = etagOf(res)
    if (res.status !== 200 || !etag) return { kind: 'problem', problem: { kind: 'error' } }
    return { kind: 'ok', settings: res.data, etag }
  } catch (err) {
    return { kind: 'problem', problem: settingsProblem(err) }
  }
}

/** Saves exactly over the version read (If-Match); the answer is the new settings and version. */
export async function saveAiSettings(body: AiSettingsUpdate, etag: string): Promise<SettingsRead> {
  try {
    const res = await replaceAiSettings(body, { 'If-Match': etag })
    const next = etagOf(res)
    if (res.status !== 200 || !next) return { kind: 'problem', problem: { kind: 'error' } }
    return { kind: 'ok', settings: res.data, etag: next }
  } catch (err) {
    return { kind: 'problem', problem: settingsProblem(err) }
  }
}
