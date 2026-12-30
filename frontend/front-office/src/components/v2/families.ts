import type { LucideIcon } from 'lucide-react'
import { AlertTriangle, Ban, CheckCircle2, CircleDashed, Clock, CreditCard, DoorOpen, Info, PenLine, UserCheck, Megaphone } from 'lucide-react'

/**
 * The redesign's categories (fo-v2.css): each colour has one meaning, the same in the front
 * desk's and the medical assistant's screens; each is a soft surface with dark text (5.6:1 or more).
 */
export type Family = 'patients' | 'waiting' | 'clinical' | 'done' | 'warn' | 'critical' | 'neutral'

export const FAMILIES: readonly Family[] = ['patients', 'waiting', 'clinical', 'done', 'warn', 'critical', 'neutral']

/** Surface and text classes per family (the `--fo-*` tokens). */
export const FAMILY_CLASS: Record<Family, string> = {
  patients: 'bg-[var(--fo-patients-bg)] text-[var(--fo-patients-fg)]',
  waiting: 'bg-[var(--fo-waiting-bg)] text-[var(--fo-waiting-fg)]',
  clinical: 'bg-[var(--fo-clinical-bg)] text-[var(--fo-clinical-fg)]',
  done: 'bg-[var(--fo-done-bg)] text-[var(--fo-done-fg)]',
  warn: 'bg-[var(--fo-warn-bg)] text-[var(--fo-warn-fg)]',
  critical: 'bg-[var(--fo-critical-bg)] text-[var(--fo-critical-fg)]',
  neutral: 'bg-[var(--fo-neutral-bg)] text-[var(--fo-neutral-fg)]',
}

/** The text colour alone, for a count, an icon or a rail. */
export const FAMILY_TEXT: Record<Family, string> = {
  patients: 'text-[var(--fo-patients-fg)]',
  waiting: 'text-[var(--fo-waiting-fg)]',
  clinical: 'text-[var(--fo-clinical-fg)]',
  done: 'text-[var(--fo-done-fg)]',
  warn: 'text-[var(--fo-warn-fg)]',
  critical: 'text-[var(--fo-critical-fg)]',
  neutral: 'text-[var(--fo-neutral-fg)]',
}

/** A 3 px rail in the family's accent (attention items, the selected row); never text. */
export const FAMILY_RAIL: Record<Family, string> = {
  patients: 'before:bg-[var(--fo-patients-accent)]',
  waiting: 'before:bg-[var(--fo-waiting-accent)]',
  clinical: 'before:bg-[var(--fo-clinical-accent)]',
  done: 'before:bg-[var(--fo-done-accent)]',
  warn: 'before:bg-[var(--fo-warn-accent)]',
  critical: 'before:bg-[var(--fo-critical-accent)]',
  neutral: 'before:bg-[var(--fo-neutral-accent)]',
}

/**
 * The status words already on main (OutpatientList.statusOf, rooming after #914), each with its
 * family and icon, so a status never relies on colour alone. One colour per status everywhere:
 * To check in amber, Checked in blue, Waiting lavender, Ready / In room / Called teal, Completed
 * green, No-show and Cancelled slate (late is coral on the row). Unknown words fall back to slate.
 */
const STATUS: Record<string, { family: Family; icon: LucideIcon }> = {
  'To check in': { family: 'warn', icon: CircleDashed },
  Booked: { family: 'neutral', icon: CircleDashed },
  'Payment pending': { family: 'warn', icon: CreditCard },
  'Checked in': { family: 'patients', icon: UserCheck },
  'Waiting for consultation': { family: 'waiting', icon: Clock },
  Called: { family: 'clinical', icon: Megaphone },
  'Ready for clinician': { family: 'clinical', icon: UserCheck },
  'In room': { family: 'clinical', icon: DoorOpen },
  Completed: { family: 'done', icon: CheckCircle2 },
  'Note not signed yet': { family: 'warn', icon: PenLine },
  'No-show': { family: 'neutral', icon: AlertTriangle },
  Cancelled: { family: 'neutral', icon: Ban },
}

export function statusStyle(label: string): { family: Family; icon: LucideIcon } {
  return STATUS[label] ?? { family: 'neutral', icon: Info }
}

/** Initials by status family: a stronger tint (the accent at 28%) with the family's dark text. */
export const FAMILY_AVATAR: Record<Family, string> = {
  patients: 'bg-[var(--fo-avatar-patients)] text-[var(--fo-patients-fg)]',
  waiting: 'bg-[var(--fo-avatar-waiting)] text-[var(--fo-waiting-fg)]',
  clinical: 'bg-[var(--fo-avatar-clinical)] text-[var(--fo-clinical-fg)]',
  done: 'bg-[var(--fo-avatar-done)] text-[var(--fo-done-fg)]',
  warn: 'bg-[var(--fo-avatar-warn)] text-[var(--fo-warn-fg)]',
  critical: 'bg-[var(--fo-avatar-critical)] text-[var(--fo-critical-fg)]',
  neutral: 'bg-[var(--fo-avatar-neutral)] text-[var(--fo-neutral-fg)]',
}
