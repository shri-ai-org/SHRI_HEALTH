import { useEffect, useId, useRef, useState } from 'react'
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { Check, MoreHorizontal } from 'lucide-react'
import { Link } from 'react-router-dom'
import { cn } from '../../utils/cn'
import { FAMILY_CLASS, FAMILY_RAIL, FAMILY_TEXT, statusStyle, type Family } from './families'

/**
 * The redesign's new pieces (VITE_FEATURE_FO_REDESIGN). White and typography-led: no boxed cards,
 * hairlines instead of shadows, colour only where it means something. Buttons, badges, fields and
 * tables are the existing components, re-skinned by fo-v2.css. Only `--fo-*` tokens are used,
 * and they exist only under :root.fo-v2.
 */

/** A section: white by default, or a cool-grey well where grouping helps; never a shadow. */
export function Panel({
  variant = 'plain',
  as: Tag = 'section',
  flush = false,
  className,
  ...props
}: ComponentPropsWithoutRef<'section'> & { variant?: 'plain' | 'well'; as?: 'section' | 'div' | 'aside'; flush?: boolean }) {
  return (
    <Tag
      data-panel={variant}
      className={cn('min-w-0', variant === 'well' && 'rounded-lg bg-[var(--fo-well)]', !flush && variant === 'well' && 'p-4', className)}
      {...props}
    />
  )
}

export type CardTone = 'white' | 'blue' | 'lavender' | 'amber' | 'mint' | 'cool' | 'canvas' | 'navy'

const CARD_TONE: Record<CardTone, string> = {
  white: 'bg-[var(--fo-white)]',
  blue: 'bg-[var(--fo-tint-blue)]',
  lavender: 'bg-[var(--fo-tint-lavender)]',
  amber: 'bg-[var(--fo-tint-amber)]',
  // Mint (Quick actions): teal text 6.1:1; outlines on it need --fo-outline-on-tint (3.7:1).
  mint: 'bg-[var(--fo-clinical-bg)]',
  // A neutral cool tint (Quick actions).
  cool: 'bg-[var(--fo-tint-cool)]',
  // The canvas tone: a quiet card for tools.
  canvas: 'bg-[var(--fo-canvas)]',
  // The one dark anchor (the dashboard's hero): white text 15.3:1.
  navy: 'border-transparent bg-[var(--fo-navy)] text-white',
}

/**
 * One card per content group: radius 14, a hairline, one soft shadow, padding 20 (24 from 640 px),
 * or none when `flush` (the card's own rows reach its edges). Never a card inside a card: inside,
 * dividers. `accent` adds a 3 px top rule in a category's accent (Needs attention: coral).
 */
export function Card({
  tone = 'white',
  accent,
  flush = false,
  as: Tag = 'section',
  className,
  ...props
}: ComponentPropsWithoutRef<'section'> & { tone?: CardTone; accent?: 'critical'; flush?: boolean; as?: 'section' | 'div' | 'aside' | 'nav' | 'header' }) {
  return (
    <Tag
      data-card={tone}
      className={cn(
        'min-w-0 rounded-[14px] border border-[var(--fo-hairline)] shadow-[var(--fo-card-shadow)]',
        CARD_TONE[tone],
        accent === 'critical' && 'border-t-[3px] border-t-[var(--fo-critical-accent)]',
        !flush && 'p-5 sm:p-6',
        className,
      )}
      {...props}
    />
  )
}

/** The section's identity: a small rounded icon chip in its category's soft colour. */
export function IconChip({ icon: Icon, family }: { icon: LucideIcon; family: Family }) {
  return (
    <span aria-hidden="true" className={cn('flex h-7 w-7 shrink-0 items-center justify-center rounded-lg', FAMILY_CLASS[family])}>
      <Icon size={15} strokeWidth={2} />
    </span>
  )
}

/**
 * A card's title row: its icon chip, the label (12/600 uppercase, muted), its count, and a link
 * or tools on the right. The same row on every card, in both portals.
 */
export function CardTitle({
  id,
  label,
  count,
  icon,
  family = 'neutral',
  children,
  className,
}: {
  id?: string
  label: ReactNode
  count?: number
  icon?: LucideIcon
  family?: Family
  children?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex flex-wrap items-center justify-between gap-x-4 gap-y-2', className)}>
      <h2 id={id} className="flex items-center gap-2.5 text-xs font-semibold uppercase tracking-[0.06em] text-[var(--fo-muted)]">
        {icon ? <IconChip icon={icon} family={family} /> : null}
        {label}
        {count === undefined ? null : <span className="tabular-nums text-[var(--fo-ink)]">{count}</span>}
      </h2>
      {children}
    </div>
  )
}

/** A section label: 12/600 uppercase, muted. */
export function SectionLabel({ children, className, id }: { children: ReactNode; className?: string; id?: string }) {
  return (
    <h2 id={id} className={cn('text-xs font-semibold uppercase tracking-[0.06em] text-[var(--fo-muted)]', className)}>
      {children}
    </h2>
  )
}

export interface Stat {
  label: string
  value: ReactNode
  /** Opens the place that holds the figure. */
  to?: string
  title?: string
  /** Or filters the list under it (a pressed button). */
  onSelect?: () => void
  selected?: boolean
  /** The figure's category colour (Pending amber, Received green); navy when none. */
  family?: Family
}

/** Key numbers in one line, 28/700 tabular, split by hairlines; no tiles (its card frames it). */
export function StatStrip({ stats, label }: { stats: readonly Stat[]; label: string }) {
  return (
    <ul aria-label={label} className="flex flex-wrap divide-x divide-[var(--fo-hairline)]">
      {stats.map((stat) => {
        const body = (
          <>
            <span className={cn('block text-[1.75rem] font-bold leading-tight tabular-nums', stat.family ? FAMILY_TEXT[stat.family] : 'text-[var(--fo-navy)]')}>{stat.value}</span>
            <span className="mt-0.5 block text-[13px] font-medium text-[var(--fo-muted)]">{stat.label}</span>
          </>
        )
        return (
          <li key={stat.label} className="min-w-[9rem] flex-1 first:pl-0 [&:not(:first-child)]:pl-6">
            {stat.to ? (
              <Link to={stat.to} title={stat.title} className="group -mx-2 block rounded-md px-2 py-3 hover:bg-[var(--fo-well)]">
                {body}
              </Link>
            ) : stat.onSelect ? (
              <button
                type="button"
                aria-pressed={stat.selected}
                title={stat.title}
                onClick={stat.onSelect}
                className={cn('-mx-2 block w-[calc(100%+1rem)] rounded-md px-2 py-3 text-left hover:bg-[var(--fo-well)]', stat.selected && 'shadow-[inset_0_-2px_0_var(--fo-blue)]')}
              >
                {body}
              </button>
            ) : (
              <div className="py-3">{body}</div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export interface Segment<K extends string> {
  key: K
  label: string
  count?: number
  /** The category colour: the chosen tab fills with its soft colour, its count is a badge in it. */
  family?: Family
}

/** A filter as joined segments (not pills): the chosen one white with navy text. 44 px on phones. */
export function SegmentedFilter<K extends string>({
  segments,
  value,
  onChange,
  label,
}: {
  segments: readonly Segment<K>[]
  value: K
  onChange: (key: K) => void
  label: string
}) {
  return (
    <div role="group" aria-label={label} className="flex w-fit max-w-full overflow-x-auto rounded-md border border-[var(--fo-hairline)] bg-[var(--fo-well)] p-0.5">
      {segments.map((segment) => {
        const on = segment.key === value
        return (
          <button
            key={segment.key}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(segment.key)}
            className={cn(
              'flex min-h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[5px] px-3 text-[13px] font-semibold max-sm:min-h-11',
              // A tab with nothing in it is dimmed (its words stay 5.5:1).
              segment.count === 0 && !on && 'font-medium',
              on
                ? segment.family
                  ? FAMILY_CLASS[segment.family]
                  : 'bg-[var(--fo-white)] text-[var(--fo-navy)] shadow-[0_0_0_1px_var(--fo-hairline)]'
                : 'text-[var(--fo-muted)] hover:text-[var(--fo-ink)]',
            )}
          >
            {segment.label}
            {segment.count === undefined ? null : segment.family ? (
              <span className={cn('rounded-full px-1.5 text-xs tabular-nums', on ? 'bg-[var(--fo-white)]' : 'bg-[var(--fo-white)] text-[var(--fo-muted)] shadow-[0_0_0_1px_var(--fo-hairline)]')}>{segment.count}</span>
            ) : (
              <span className="tabular-nums text-[var(--fo-muted)]">{segment.count}</span>
            )}
          </button>
        )
      })}
    </div>
  )
}

/** A status pill: its family's soft surface, dark text, an icon and the word, never colour alone. */
export function StatusChip({ label, family, icon, className }: { label: string; family?: Family; icon?: LucideIcon; className?: string }) {
  const style = statusStyle(label)
  const Icon = icon ?? style.icon
  return (
    <span
      data-family={family ?? style.family}
      className={cn('inline-flex min-h-6 max-w-full items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold', FAMILY_CLASS[family ?? style.family], className)}
    >
      <Icon size={13} strokeWidth={2.2} aria-hidden="true" className="shrink-0" />
      <span className="truncate">{label}</span>
    </span>
  )
}

/**
 * One attention item. Only the most urgent kind (coral) is tinted with a rail; the others are plain
 * with an 8 px dot in their accent. One quiet link colour (#3D4856: 8.1:1 or more), full text wrapping.
 */
export function AttentionItem({ family, title, detail, action }: { family: Family; title: string; detail: ReactNode; action?: ReactNode }) {
  const urgent = family === 'critical'
  return (
    <li
      className={cn(
        'relative flex flex-col items-start gap-1.5 rounded-lg pr-3',
        urgent ? cn('py-3 pl-4 before:absolute before:inset-y-3 before:left-1 before:w-[3px] before:rounded-full', FAMILY_RAIL[family], FAMILY_CLASS[family]) : 'pl-1',
      )}
    >
      <div className="w-full min-w-0">
        <p className="flex items-center gap-2 text-sm font-semibold text-[var(--fo-ink)]">
          {urgent ? null : <span aria-hidden="true" className={cn('h-2 w-2 shrink-0 rounded-full', FAMILY_DOT[family])} />}
          {title}
        </p>
        <p className={cn('text-[13px] text-[var(--fo-ink)]', urgent ? '' : 'pl-4')}>{detail}</p>
      </div>
      {action ? (
        <div className={cn('shrink-0 [&_button]:border-0! [&_button]:bg-transparent! [&_button]:text-[var(--fo-neutral-fg)]! [&_button]:underline [&_button]:underline-offset-2', urgent ? '-ml-3' : 'ml-1')}>{action}</div>
      ) : null}
    </li>
  )
}

/** An 8 px dot in a family's accent (decorative; the words carry the meaning). */
export const FAMILY_DOT: Record<Family, string> = {
  patients: 'bg-[var(--fo-patients-accent)]',
  waiting: 'bg-[var(--fo-waiting-accent)]',
  clinical: 'bg-[var(--fo-clinical-accent)]',
  done: 'bg-[var(--fo-done-accent)]',
  warn: 'bg-[var(--fo-warn-accent)]',
  critical: 'bg-[var(--fo-critical-accent)]',
  neutral: 'bg-[var(--fo-neutral-accent)]',
}

export interface Step {
  label: string
  done: boolean
  /** Moves the focus panel to this step. */
  onSelect?: () => void
}

/**
 * The steps in a row on a thin line: done = a filled teal check, current = a blue ring with its
 * number, to do = muted. The line fills in teal up to the last step done. Each step is a 44 px
 * button when it can be chosen, and says its state to a screen reader.
 */
export function Stepper({ steps, label = 'Steps' }: { steps: readonly Step[]; label?: string }) {
  const current = steps.findIndex((s) => !s.done)
  const doneRun = current === -1 ? steps.length - 1 : Math.max(0, current)
  const fill = steps.length > 1 ? (doneRun / (steps.length - 1)) * 100 : 0
  const inset = `${50 / steps.length}%`
  return (
    <ol aria-label={label} className="relative grid" style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))` }}>
      <span aria-hidden="true" className="absolute top-[22px] h-0.5 bg-[var(--fo-hairline)]" style={{ left: inset, right: inset }}>
        <span className="block h-full bg-[var(--fo-clinical-accent)]" style={{ width: `${fill}%` }} />
      </span>
      {steps.map((step, i) => {
        const state = step.done ? 'done' : i === current ? 'current' : 'todo'
        const body = (
          <>
            <span
              aria-hidden="true"
              className={cn(
                'relative flex h-9 w-9 items-center justify-center rounded-full text-sm font-bold tabular-nums',
                state === 'done' && 'bg-[var(--fo-clinical-fg)] text-white',
                state === 'current' && 'bg-[var(--fo-white)] text-[var(--fo-link)] ring-2 ring-[var(--fo-blue)] ring-offset-2 ring-offset-[var(--fo-white)]',
                state === 'todo' && 'border border-[var(--fo-outline)] bg-[var(--fo-white)] text-[var(--fo-muted)]',
              )}
            >
              {state === 'done' ? <Check size={16} strokeWidth={3} /> : i + 1}
            </span>
            <span className={cn('text-[13px]', state === 'current' ? 'font-semibold text-[var(--fo-navy)]' : state === 'done' ? 'font-medium text-[var(--fo-ink)]' : 'font-medium text-[var(--fo-muted)]')}>{step.label}</span>
            <span className="sr-only">{state === 'done' ? ', done' : state === 'current' ? ', current step' : ', to do'}</span>
          </>
        )
        const frame = 'flex min-h-11 flex-col items-center gap-1.5 rounded-md px-1 pt-1 pb-1'
        return (
          <li key={step.label} aria-current={state === 'current' ? 'step' : undefined} className="flex justify-center">
            {step.onSelect ? (
              <button type="button" onClick={step.onSelect} className={cn(frame, 'hover:bg-[var(--fo-well)]')}>
                {body}
              </button>
            ) : (
              <div className={frame}>{body}</div>
            )}
          </li>
        )
      })}
    </ol>
  )
}

/** A loading block in the well tone. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('rounded-md bg-[var(--fo-well)]', className)} />
}

export interface MenuAction {
  label: string
  onSelect: () => void
}

/**
 * A row's extra actions behind one "More" icon button (36 px, 44 px on phones), as a menu:
 * arrow keys move, Escape or a click outside closes and gives focus back to the button.
 * Only existing actions go in here.
 */
export function MoreMenu({ label, actions }: { label: string; actions: readonly MenuAction[] }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return undefined
    root.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const onDown = (event: MouseEvent) => root.current && !root.current.contains(event.target as Node) && setOpen(false)
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    const items = [...(root.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    const at = items.indexOf(document.activeElement as HTMLElement)
    if (event.key === 'Escape') {
      setOpen(false)
      button.current?.focus()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      items[(at + (event.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length]?.focus()
    }
  }

  return (
    <div ref={root} className="relative" onKeyDown={onKey}>
      <button
        ref={button}
        type="button"
        data-row-menu=""
        aria-label={label}
        title="More"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        className="flex h-9 w-9 items-center justify-center rounded-full text-[var(--fo-muted)] hover:bg-[var(--fo-well)] hover:text-[var(--fo-ink)] max-sm:h-11 max-sm:w-11"
      >
        <MoreHorizontal size={18} aria-hidden="true" />
      </button>
      {open ? (
        <div id={id} role="menu" aria-label={label} className="absolute right-0 top-full z-40 mt-1 min-w-48 rounded-lg border border-[var(--fo-hairline)] bg-[var(--fo-white)] py-1 shadow-[var(--fo-menu-shadow)]">
          {actions.map((action) => (
            <button
              key={action.label}
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={() => {
                setOpen(false)
                action.onSelect()
              }}
              className="flex min-h-11 w-full items-center px-4 text-left text-sm text-[var(--fo-ink)] hover:bg-[var(--fo-well)] focus:bg-[var(--fo-well)] focus:outline-none"
            >
              {action.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
