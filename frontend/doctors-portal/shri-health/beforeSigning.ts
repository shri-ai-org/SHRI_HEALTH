/**
 * The consultation page's "Before signing" bar (#635 Stage 2; Vimal 7884905916 point 4): each
 * item of the server's wrap-up checklist as a short chip that names it and jumps to its card, the
 * blocking ones first. The cards' ids here are the ones the right column gives its sections.
 */
import type { WrapUpChecklist, WrapUpItem } from '../../src/api/generated/model'

export type VisitCard = 'summary' | 'imaging' | 'note' | 'diagnoses' | 'prescriptions' | 'orders' | 'instructions' | 'follow-up'

const ITEM: Record<WrapUpItem['kind'], { label: string; card: VisitCard }> = {
  'no-draft-note': { label: 'Start the note', card: 'note' },
  'other-draft-open': { label: 'Another note draft is open', card: 'note' },
  'note-section-empty': { label: 'Fill the empty note section', card: 'note' },
  'ai-suggestion-undecided': { label: 'Accept or reject the AI draft', card: 'note' },
  'no-diagnosis': { label: 'Add a diagnosis', card: 'diagnoses' },
  'unsigned-orders': { label: 'Review unsigned orders', card: 'orders' },
  'draft-prescriptions': { label: 'Review draft prescriptions', card: 'prescriptions' },
  'no-instructions': { label: 'Add patient instructions', card: 'instructions' },
  'no-follow-up': { label: 'Choose a follow-up', card: 'follow-up' },
  'consent-missing': { label: 'Consent not on file', card: 'note' },
}

export interface BeforeSigningItem {
  key: string
  label: string
  /** The server's sentence, for the chip's accessible description and tooltip. */
  message: string
  blocking: boolean
  card: VisitCard
  recordId?: string
}

/** Each missing consent has its own chip, so the chip says which one (the server names it). */
const consentLabel = (message: string) => message.replace(/^Required consent not recorded: /, 'Consent not on file: ').replace(/\.$/, '')

export function beforeSigning(checklist: WrapUpChecklist): { items: BeforeSigningItem[]; canSign: boolean } {
  const items = checklist.items
    .map((it, i) => ({ key: `${it.kind}:${it.recordId ?? i}`, label: it.kind === 'consent-missing' ? consentLabel(it.message) : (ITEM[it.kind]?.label ?? it.message), message: it.message, blocking: it.blocking, card: ITEM[it.kind]?.card ?? 'note', ...(it.recordId ? { recordId: it.recordId } : {}) }))
    .sort((a, b) => Number(b.blocking) - Number(a.blocking))
  return { items, canSign: checklist.canSignAndFinish && !items.some((x) => x.blocking) }
}

/** The DOM id of a card, so a chip can scroll to it and move focus there. */
export const cardId = (card: VisitCard) => `visit-card-${card}`
