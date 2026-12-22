/**
 * The visit's AI suggestions as accept/reject chips on the consultation page's cards (#635 Stage 2,
 * Vimal's cut for Tue 29). Accepting creates only a draft, server-side, in the same transaction
 * (`createdRecord`); rejecting needs a reason and creates nothing. Generated client only. MD and APP
 * only (D110, D127); a 403 or a 409 (AI turned off) hides the chips, as the AI summary does.
 */
import { ApiError, newIdempotencyKey } from '../../src/api/client'
import { decideAmbientSuggestion, listAmbientSuggestions } from '../../src/api/generated/endpoints/ai/ai'
import type { AmbientSuggestion, AmbientSuggestionKind } from '../../src/api/generated/model'
import { hasPermission, signedInUser } from './opd'
import { forget, read } from './resource'

/** Every new card behind one switch, off by default: VITE_FEATURE_INLINE_DRAFTS=on. */
export function inlineDraftsOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_INLINE_DRAFTS === 'on'
}

/** Chips show for MD and APP with the decision permission. */
export function maySeeSuggestions(roles: readonly string[] = signedInUser()?.roles ?? [], may: (p: string) => boolean = hasPermission): boolean {
  return roles.some((r) => r === 'MD' || r === 'APP') && may('ai-suggestions:decision')
}

export type Suggestions = { hidden: true } | { hidden: false; items: AmbientSuggestion[] }

export const suggestionsKey = (encounterId: string) => `visit-ai-suggestions:${encounterId}`

async function load(encounterId: string): Promise<Suggestions> {
  try {
    const res = await listAmbientSuggestions(encounterId, { decision: 'pending', limit: 100 })
    if (res.status !== 200) throw new Error('The AI suggestions could not be read')
    return { hidden: false, items: (res.data as { items: AmbientSuggestion[] }).items ?? [] }
  } catch (e) {
    if (e instanceof ApiError && (e.status === 403 || e.status === 409)) return { hidden: true }
    throw e
  }
}

export function readSuggestions(encounterId: string): Suggestions {
  return read(suggestionsKey(encounterId), () => load(encounterId))
}

/** The pending chips of one kind. */
export function ofKind(s: Suggestions, kind: AmbientSuggestionKind): AmbientSuggestion[] {
  return s.hidden ? [] : s.items.filter((x) => x.kind === kind && x.decision === 'pending')
}

/** What the chip says: the drug or test, then the directions when the suggestion has them. */
export function chipText(s: AmbientSuggestion): string {
  return [s.proposal.code?.display, s.proposal.dosageText].filter(Boolean).join(' · ') || s.rationale
}

/** Accept or reject one chip; the list is read again afterwards either way. */
export async function decide(encounterId: string, id: string, decision: { decision: 'accepted' } | { decision: 'rejected'; reason: string }): Promise<void> {
  try {
    await decideAmbientSuggestion(id, decision, { 'Idempotency-Key': newIdempotencyKey() })
  } finally {
    forget(suggestionsKey(encounterId))
  }
}
