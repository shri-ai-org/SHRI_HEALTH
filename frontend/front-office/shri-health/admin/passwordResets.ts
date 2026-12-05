// SHRI_HEALTH: the administrator's password-reset approvals (#85, Vimal's settled design of 18 Nov):
// pending "Forgot password?" requests from staff and patients, each approved (the sign-in service
// then emails its own reset link) or declined with a reason code. The list needs
// password-resets:read, a decision password-resets:approve (#459). These screens never see a password
// or a reset link (D3). `connected` is the generated client; the page takes the handlers.
import { ApiError, newIdempotencyKey } from '../../../src/api/client'
import { approvePasswordResetRequest, declinePasswordResetRequest, listPasswordResetRequests } from '../../../src/api/generated/endpoints/platform/platform'
import type { PasswordResetDeclineReason, PasswordResetRequest, PasswordResetRequestList } from '../../../src/api/generated/model'

import { getClinicTimeZone } from '../../src/domain/time'
import { passwordHelpOn } from '../passwordHelp'

/** One pending request, as the approval screen shows it. The server masks the mobile number. */
export interface ResetRequestRow {
  id: string
  displayName: string
  realm: 'staff' | 'patient'
  /** How the requester named the account, as the server shows it (a mobile number is masked there). */
  askedWith: { kind: 'username' | 'email' | 'mobile'; display: string }
  requestedAt: string
  expiresAt: string
}

/** The contract's request as a row. */
export function toRow(r: PasswordResetRequest): ResetRequestRow {
  return {
    id: r.id,
    displayName: r.accountDisplayName,
    realm: r.realm === 'staff' ? 'staff' : 'patient',
    askedWith: { kind: r.requestedWith.kind as ResetRequestRow['askedWith']['kind'], display: r.requestedWith.display },
    requestedAt: r.requestedAt,
    expiresAt: r.expiresAt,
  }
}

export type ListOutcome = { kind: 'ok'; items: ResetRequestRow[] } | { kind: 'forbidden' } | { kind: 'rate-limited' } | { kind: 'error' }

/** A decision's outcome, one per answer the screen must handle. */
export type DecisionOutcome =
  | { kind: 'done' }
  | { kind: 'forbidden' } // 403
  | { kind: 'not-found' } // 404
  | { kind: 'conflict' } // 409: already decided, or expired
  | { kind: 'stale' } // 412: not defined for these calls today; handled in case it is
  | { kind: 'invalid' } // 422: the reason isn't on the list
  | { kind: 'unavailable' } // 503: the reset email couldn't be sent; the request stays pending
  | { kind: 'rate-limited' } // 429
  | { kind: 'error' }

export interface PasswordResetHandlers {
  list(): Promise<ListOutcome>
  approve(row: ResetRequestRow): Promise<DecisionOutcome>
  decline(row: ResetRequestRow, reasonCode: PasswordResetDeclineReason): Promise<DecisionOutcome>
}

/** Reading the list (the tab) and deciding (Approve and Decline) are separate permissions (#459; Vimal on #85). */
export const READ_PERMISSION = 'password-resets:read'
export const APPROVE_PERMISSION = 'password-resets:approve'

/**
 * Development server only, never a production build: VITE_PASSWORD_HELP_PREVIEW=on shows the section
 * to the administrator with synthetic requests, since the real /me has no password-resets:approve
 * until core serves it.
 */
export function devPreviewOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.DEV === true && env.VITE_PASSWORD_HELP_PREVIEW === 'on'
}

/** Whether the section shows: the switch is on, and they may read the list (or the dev preview is on). */
export function showPasswordResets(permissions: ReadonlySet<string>, env: Record<string, unknown> = import.meta.env): boolean {
  return passwordHelpOn(env) && (permissions.has(READ_PERMISSION) || devPreviewOn(env))
}

/** "•••-•••-0142" (screen readers get "ending in 0142" from the page), or a dash when there is none. */

/** What the screen says after a decision that didn't go through, and whether the list is read again. */
export function decisionProblem(outcome: Exclude<DecisionOutcome, { kind: 'done' }>): { text: string; reload: boolean } {
  switch (outcome.kind) {
    case 'forbidden':
      return { text: "Your account can't approve or decline password resets.", reload: false }
    case 'not-found':
      return { text: 'That request no longer exists. The list has been updated.', reload: true }
    case 'conflict':
      return { text: 'That request was already decided or has expired. The list has been updated.', reload: true }
    case 'stale':
      return { text: 'That request changed after the list was read. The list has been updated; check it and try again.', reload: true }
    case 'invalid':
      return { text: 'Choose a reason from the list, then try again.', reload: false }
    case 'unavailable':
      return { text: "The reset email couldn't be sent. The request is still pending; try again in a few minutes.", reload: false }
    case 'rate-limited':
      return { text: 'Too many actions. Wait a few minutes, then try again.', reload: false }
    case 'error':
      return { text: "Couldn't save the decision. Check your connection, then try again.", reload: false }
  }
}

/** The clinic's zone when the API has given it; otherwise America/Los_Angeles, never the computer's zone. */
export const FALLBACK_TIME_ZONE = 'America/Los_Angeles'

/** A request's time in US words and 12-hour time ("Dec 3, 2026, 10:17 AM"), in the clinic's zone. */
export function requestTime(at: string | undefined | null): string {
  if (!at) return '—'
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short', hour12: true, timeZone: getClinicTimeZone() ?? FALLBACK_TIME_ZONE }).format(new Date(at))
}

/** Why a request is declined: the contract's fixed codes, in words. */
export const DECLINE_REASONS: { value: PasswordResetDeclineReason; label: string }[] = [
  { value: 'identity-not-confirmed', label: 'Couldn’t confirm who asked' },
  { value: 'not-requested-by-user', label: 'The account holder didn’t ask for it' },
  { value: 'duplicate', label: 'A duplicate of another request' },
  { value: 'other', label: 'Another reason' },
]

function decisionOutcome(err: unknown): Exclude<DecisionOutcome, { kind: 'done' }> {
  if (!(err instanceof ApiError)) return { kind: 'error' }
  switch (err.status) {
    case 403:
      return { kind: 'forbidden' }
    case 404:
      return { kind: 'not-found' }
    case 409:
      return { kind: 'conflict' }
    case 412:
      return { kind: 'stale' }
    case 400:
    case 422:
      return { kind: 'invalid' }
    case 429:
      return { kind: 'rate-limited' }
    case 503:
      return { kind: 'unavailable' }
    default:
      return { kind: 'error' }
  }
}

/** The real calls (#459): the pending list (up to 100), and each decision with its own Idempotency-Key. */
export const connected: PasswordResetHandlers = {
  async list() {
    try {
      const res = await listPasswordResetRequests({ status: 'pending', limit: 100 })
      return { kind: 'ok', items: (res.data as PasswordResetRequestList).items.map(toRow) }
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) return { kind: 'forbidden' }
      if (err instanceof ApiError && err.status === 429) return { kind: 'rate-limited' }
      return { kind: 'error' }
    }
  },
  async approve(row) {
    try {
      await approvePasswordResetRequest(row.id, { 'Idempotency-Key': newIdempotencyKey() })
      return { kind: 'done' }
    } catch (err) {
      return decisionOutcome(err)
    }
  },
  async decline(row, reasonCode) {
    try {
      await declinePasswordResetRequest(row.id, { reasonCode }, { 'Idempotency-Key': newIdempotencyKey() })
      return { kind: 'done' }
    } catch (err) {
      return decisionOutcome(err)
    }
  },
}
