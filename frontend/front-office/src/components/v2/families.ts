import type { LucideIcon } from 'lucide-react'
import { Ban, CheckCircle2, CircleDashed, Clock, CreditCard, DoorOpen, Info, PenLine, UserCheck, AlertTriangle } from 'lucide-react'

/**
 * The redesign's colour families (fo-v2.css): one per category, the same in the front desk's and
 * the medical assistant's screens, each a soft surface with deep text (6.3:1 or more).
 */
export type Family = 'indigo' | 'sage' | 'teal' | 'peach' | 'rose' | 'powder' | 'slate'

export const FAMILIES: readonly Family[] = ['indigo', 'sage', 'teal', 'peach', 'rose', 'powder', 'slate']

/** Surface and text classes per family (the `--fo-*` tokens). */
export const FAMILY_CLASS: Record<Family, string> = {
  indigo: 'bg-[var(--fo-indigo-bg)] text-[var(--fo-indigo-fg)]',
  sage: 'bg-[var(--fo-sage-bg)] text-[var(--fo-sage-fg)]',
  teal: 'bg-[var(--fo-teal-bg)] text-[var(--fo-teal-fg)]',
  peach: 'bg-[var(--fo-peach-bg)] text-[var(--fo-peach-fg)]',
  rose: 'bg-[var(--fo-rose-bg)] text-[var(--fo-rose-fg)]',
  powder: 'bg-[var(--fo-powder-bg)] text-[var(--fo-powder-fg)]',
  slate: 'bg-[var(--fo-slate-bg)] text-[var(--fo-slate-fg)]',
}

/** The text colour alone, for a lane header's count or an icon. */
export const FAMILY_TEXT: Record<Family, string> = {
  indigo: 'text-[var(--fo-indigo-fg)]',
  sage: 'text-[var(--fo-sage-fg)]',
  teal: 'text-[var(--fo-teal-fg)]',
  peach: 'text-[var(--fo-peach-fg)]',
  rose: 'text-[var(--fo-rose-fg)]',
  powder: 'text-[var(--fo-powder-fg)]',
  slate: 'text-[var(--fo-slate-fg)]',
}

/**
 * The status words already on main (OutpatientList.statusOf, rooming), each with its family and
 * icon, so a status never relies on colour alone. Unknown words fall back to powder (information).
 */
const STATUS: Record<string, { family: Family; icon: LucideIcon }> = {
  'To check in': { family: 'slate', icon: CircleDashed },
  Booked: { family: 'slate', icon: CircleDashed },
  'Payment pending': { family: 'peach', icon: CreditCard },
  'Waiting for consultation': { family: 'indigo', icon: Clock },
  Called: { family: 'indigo', icon: Clock },
  'Ready for clinician': { family: 'teal', icon: UserCheck },
  'In room': { family: 'teal', icon: DoorOpen },
  Completed: { family: 'sage', icon: CheckCircle2 },
  'Note not signed yet': { family: 'peach', icon: PenLine },
  'No-show': { family: 'rose', icon: AlertTriangle },
  Cancelled: { family: 'slate', icon: Ban },
}

export function statusStyle(label: string): { family: Family; icon: LucideIcon } {
  return STATUS[label] ?? { family: 'powder', icon: Info }
}
