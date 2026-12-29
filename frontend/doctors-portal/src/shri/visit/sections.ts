import { cardId, type VisitCard } from '../../../shri-health/beforeSigning'

/** A part of the visit page the jump links go to: it stops below the sticky patient bar, whose height
 *  the page keeps in --visit-bar. */
export const SECTION = 'outline-none min-[1024px]:scroll-mt-[calc(var(--visit-bar,120px)+12px)]'

/** Scrolls to a card and puts the focus there; a card the user doesn't have falls back to the note. */
export function jumpTo(card: VisitCard) {
  const el = document.getElementById(cardId(card)) ?? document.getElementById(cardId('note'))
  if (!el) return
  const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' })
  el.focus({ preventScroll: true })
}
