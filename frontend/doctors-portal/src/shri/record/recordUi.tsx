/**
 * SHRI_HEALTH: the patient record's shared look (the My Day pattern, sh- tokens only). Every record
 * tab builds from these so headings, rows, chips, tables and empty states read the same everywhere:
 * - SectionCard: the big-cornered card with a 44px tinted icon tile (its one icon), a bold title
 *   and a coloured count badge.
 * - RecordRows / RecordRow: a bold dark first line and a regular muted second line (13px at least).
 * - StatusChip / FlagChip: a tinted fill with its word, never colour alone.
 * - AllergyBlock: the critical fill, an icon, the allergen in bold and its reaction beside it.
 * - RECORD_TABLE: column headings, zebra rows, bold values and muted units for result tables.
 * - RecordEmpty: one muted line.
 * Colour carries meaning only: crit for allergies and abnormal, warn for labs, the accent otherwise.
 * Muted text is `text-sh-text-2` (6.3:1 or better on the card, inner and critical fills, light and
 * dark); `text-sh-text-3` only for times on the plain card (5.2:1 light, 6.0:1 dark).
 */

import { ArrowDown, ArrowUp, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ComponentPropsWithoutRef, ReactNode } from 'react'

import { cn } from '../lib/cn'
import type { Tone } from '../mocks/types'
import { Card, Icon } from '../ui/primitives'

/** The portal's status tones plus the brand accent. */
export type RecordTone = Tone | 'accent'

/** Tinted fill and its text colour (icon tiles, badges, chips). */
export function toneFill(tone: RecordTone): string {
  return tone === 'accent' ? 'bg-sh-accent-soft text-sh-accent-ink' : `sh-tone-${tone} bg-(--t-bg) text-(--t-fg)`
}
/** The At a glance tiles' 4px bar: an inset shadow, so it follows the rounded corner with no border. */
export function toneInsetBar(tone: RecordTone): string {
  return tone === 'accent' ? 'shadow-[inset_4px_0_0_var(--accent)]' : `sh-tone-${tone} shadow-[inset_4px_0_0_var(--t)]`
}

export function CountBadge({ n, tone }: { n: number; tone: RecordTone }) {
  return <span className={cn('inline-flex h-[24px] min-w-[24px] items-center justify-center rounded-full px-[8px] text-[13px]/none font-bold tabular-nums', toneFill(tone))}>{n}</span>
}

export function IconTile({ icon, tone, size = 44 }: { icon: LucideIcon; tone: RecordTone; size?: 32 | 44 }) {
  return (
    <span
      className={cn('inline-flex shrink-0 items-center justify-center', size === 44 ? 'size-[44px] rounded-[14px]' : 'size-[32px] rounded-[10px]', toneFill(tone))}
      aria-hidden="true"
    >
      <Icon icon={icon} size={size === 44 ? 20 : 16} />
    </span>
  )
}

type SectionCardProps = Omit<ComponentPropsWithoutRef<'section'>, 'title'> & {
  title: ReactNode
  icon: LucideIcon
  tone: RecordTone
  count?: number
  right?: ReactNode
}

/** The record's section card: icon tile, bold title, coloured count. */
export function SectionCard({ title, icon, tone, count, right, className, children, ...rest }: SectionCardProps) {
  return (
    <Card
      titleSize="sm"
      title={
        <span className="inline-flex items-center gap-[12px]">
          <IconTile icon={icon} tone={tone} />
          <span className="font-semibold">{title}</span>
          {count !== undefined && <CountBadge n={count} tone={tone} />}
        </span>
      }
      right={right}
      className={className}
      {...rest}
    >
      {children}
    </Card>
  )
}

/** A list of record rows, spaced and ruled. */
export function RecordRows({ children, as: Tag = 'ul', className }: { children: ReactNode; as?: 'ul' | 'ol'; className?: string }) {
  return <Tag className={cn('flex flex-col divide-y divide-sh-line', className)}>{children}</Tag>
}

/** One row: the bold primary line, the muted detail under it, and anything on the right (a chip). */
export function RecordRow({ primary, detail, right, lead }: { primary: ReactNode; detail?: ReactNode; right?: ReactNode; lead?: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-[12px] gap-y-[6px] py-[12px] first:pt-0 last:pb-0">
      {lead}
      <span className="min-w-0 flex-1">
        <span className="block text-[15px]/[1.35] font-semibold text-sh-text [overflow-wrap:anywhere]">{primary}</span>
        {detail && <span className="mt-[2px] block text-[13px]/[1.45] tabular-nums text-sh-text-2">{detail}</span>}
      </span>
      {right}
    </li>
  )
}

/** A status word on its tinted fill: Open, Active, Abnormal, Normal. */
export function StatusChip({ word, tone, icon }: { word: string; tone: RecordTone; icon?: LucideIcon }) {
  return (
    <span className={cn('inline-flex h-[26px] shrink-0 items-center gap-[5px] rounded-full px-[10px] text-[13px]/none font-semibold', toneFill(tone))}>
      {icon && <Icon icon={icon} size={13} />}
      {word}
    </span>
  )
}

/** A result flag as a chip: Normal, High, Low, Critical…; arrows add a shape for High and Low. */
export function FlagChip({ flag }: { flag: string }) {
  const word = flag.replace(/^[↑↓]+\s*/, '')
  const f = word.toLowerCase()
  const tone: RecordTone = f.startsWith('critical') ? 'crit' : f === 'normal' ? 'norm' : 'warn'
  const icon = f.includes('high') ? ArrowUp : f.includes('low') ? ArrowDown : undefined
  return <StatusChip word={word} tone={tone} icon={icon} />
}

/** Allergies: the block the eye finds first. Each allergen bold, its reaction beside it. */
export function AllergyBlock({ items }: { items: { substance: string; reaction?: string }[] }) {
  return (
    <ul className="flex flex-col gap-[8px]">
      {items.map((a, i) => (
        <li key={i} className="flex min-w-0 items-start gap-[8px]">
          <Icon icon={TriangleAlert} size={15} className="mt-[2px] text-sh-crit-fg" />
          <span className="min-w-0 text-[14px]/[1.4] [overflow-wrap:anywhere]">
            <strong className="font-bold text-sh-text">{a.substance}</strong>
            {a.reaction && <span className="text-sh-text-2"> · {a.reaction}</span>}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** Result tables: stronger headings, soft zebra rows, bold values, muted units. */
export const RECORD_TABLE = {
  table: 'w-full border-separate border-spacing-0 text-[14px]',
  th: 'border-b border-sh-line-strong px-[12px] pb-[8px] text-left text-[13px] font-semibold text-sh-text-2',
  row: 'even:bg-sh-inner',
  td: 'px-[12px] py-[10px] align-middle first:rounded-l-[10px] last:rounded-r-[10px]',
  value: 'font-bold tabular-nums text-sh-text',
  unit: 'text-[13px] text-sh-text-2',
} as const

/** Nothing to show: one muted line, and an action when there is one. */
export function RecordEmpty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-[10px] py-[4px]">
      <p className="text-[14px]/[1.45] text-sh-text-2">{children}</p>
      {action}
    </div>
  )
}
