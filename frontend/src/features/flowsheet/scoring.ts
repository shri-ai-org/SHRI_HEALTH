// SHRI_HEALTH shared scoring for the W8 stroke flowsheet (#85, 7759991689; contract #670), used by
// the doctors' portal panel and the front office's entry screen alike: the NIHSS and GCS item lists
// copied from the contract, an item's answer, and the live total. Plain TypeScript, no UI.
import type { FlowsheetKind, FlowsheetNotTestable } from '../../api/generated/model'

/** One scored item: its code, its label, and the scores a tap can choose. */
export interface ScoreItem {
  code: string
  label: string
  options: { value: number; label: string }[]
  /** Whether "not testable" may be chosen for this item. */
  notTestable?: boolean
}

export interface FlowsheetDefinition {
  kind: FlowsheetKind
  title: string
  items: ScoreItem[]
}

/** Each score from the lowest to the highest, labelled by its number only (the contract gives no wording). */
const scores = (lowest: number, highest: number) => Array.from({ length: highest - lowest + 1 }, (_, i) => ({ value: lowest + i, label: `Score ${lowest + i}` }))

/**
 * The item lists, copied from the contract (#670, `FlowsheetItem`'s description in
 * contracts/openapi/modules/encounters.yaml): each item's LOINC code, its name as written there, and
 * its highest score; the GCS items' lowest to highest. The contract gives no lowest NIHSS score per
 * item, so the field's own minimum (`value`, minimum 0) is used. Not testable: all three GCS items;
 * of the NIHSS items only the four motor items, limb ataxia and dysarthria. Nothing here comes from
 * anywhere else.
 */
export const FLOWSHEET_DEFINITIONS: FlowsheetDefinition[] = [
  {
    kind: 'nihss',
    title: 'NIHSS',
    items: [
      { code: '70184-7', label: 'level of consciousness', options: scores(0, 3) },
      { code: '70185-4', label: 'LOC questions', options: scores(0, 2) },
      { code: '70186-2', label: 'LOC commands', options: scores(0, 2) },
      { code: '70187-0', label: 'best gaze', options: scores(0, 2) },
      { code: '70188-8', label: 'visual', options: scores(0, 3) },
      { code: '70189-6', label: 'facial palsy', options: scores(0, 3) },
      { code: '70190-4', label: 'motor left arm', options: scores(0, 4), notTestable: true },
      { code: '70967-5', label: 'motor right arm', options: scores(0, 4), notTestable: true },
      { code: '70191-2', label: 'motor left leg', options: scores(0, 4), notTestable: true },
      { code: '70968-3', label: 'motor right leg', options: scores(0, 4), notTestable: true },
      { code: '70192-0', label: 'limb ataxia', options: scores(0, 2), notTestable: true },
      { code: '70193-8', label: 'sensory', options: scores(0, 2) },
      { code: '70194-6', label: 'best language', options: scores(0, 3) },
      { code: '70195-3', label: 'dysarthria', options: scores(0, 2), notTestable: true },
      { code: '70196-1', label: 'extinction and inattention', options: scores(0, 2) },
    ],
  },
  {
    kind: 'gcs',
    title: 'GCS',
    items: [
      { code: '9267-6', label: 'eye', options: scores(1, 4), notTestable: true },
      { code: '9270-0', label: 'verbal', options: scores(1, 5), notTestable: true },
      { code: '9268-4', label: 'motor', options: scores(1, 6), notTestable: true },
    ],
  },
]

/** One item's answer: a score, or not testable with its reason. */
export type Answer = { value: number } | { notTestable: FlowsheetNotTestable }

/** The live total. Not-testable items add nothing, and the total then says it's incomplete. */
export function totalOf(def: FlowsheetDefinition, answers: Record<string, Answer>) {
  let total = 0
  let notTestable = 0
  let answered = 0
  for (const item of def.items) {
    const a = answers[item.code]
    if (!a) continue
    answered++
    if ('value' in a) total += a.value
    else notTestable++
  }
  // Every item has a score or a reason, and at least one has a score (#85, 7760817064).
  return { total, notTestable, complete: notTestable === 0, allAnswered: def.items.length > 0 && answered === def.items.length && notTestable < answered }
}

/** "10", or "10, 1 not testable": never a plain total when an item couldn't be scored. */
export function totalLabel(t: { total: number; notTestable: number }): string {
  return t.notTestable === 0 ? String(t.total) : `${t.total}, ${t.notTestable} not testable`
}

/** An item's name as shown: the contract's words with the first letter capitalised ("level of consciousness" → "Level of consciousness"). */
export const itemName = (name: string) => name.charAt(0).toUpperCase() + name.slice(1)

/** A not-testable reason in words: "eyes-swollen-shut" → "Eyes swollen shut". */
export const reasonLabel = (reason: string) => reason.charAt(0).toUpperCase() + reason.slice(1).replace(/-/g, ' ')
