import type { ComponentPropsWithoutRef, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { Check } from 'lucide-react'
import { cn } from '../../utils/cn'
import { FAMILY_CLASS, FAMILY_TEXT, statusStyle, type Family } from './families'

/**
 * The redesign's new pieces (VITE_FEATURE_FO_REDESIGN). Buttons, badges, fields, tables, avatars
 * and empty states are the existing components, re-skinned by fo-v2.css; only these are new.
 * They use only `--fo-*` tokens, which exist under :root.fo-v2.
 */

export type PanelVariant = 'raised' | 'sunken' | 'dark' | 'attention'

const PANEL: Record<PanelVariant, string> = {
  // A white panel: the one shadow level, a hairline edge.
  raised: 'border border-[var(--fo-border)] bg-[var(--fo-raised)] text-[var(--fo-ink)] shadow-[var(--fo-shadow)]',
  // A well in the page: no edge, no shadow.
  sunken: 'bg-[var(--fo-sunken)] text-[var(--fo-ink)]',
  // The one dark region per screen: deep teal with ivory text (8.3:1).
  dark: 'bg-[var(--fo-teal-800)] text-[var(--fo-on-dark)] [[data-theme=dark]_&]:bg-[var(--fo-teal-100)]',
  // Something that needs a person: rose-tinted, rose text (7.5:1).
  attention: 'bg-[var(--fo-rose-bg)] text-[var(--fo-rose-fg)]',
}

/**
 * A section's container: radius 12, padding 16 (20 from 640 px), or none when `flush` (the caller
 * pads its own parts). Not every section is a white card.
 */
export function Panel({
  variant = 'raised',
  as: Tag = 'section',
  flush = false,
  className,
  ...props
}: ComponentPropsWithoutRef<'section'> & { variant?: PanelVariant; as?: 'section' | 'div' | 'aside'; flush?: boolean }) {
  return <Tag data-panel={variant} className={cn('min-w-0 rounded-xl', !flush && 'p-4 sm:p-5', PANEL[variant], className)} {...props} />
}

/** A section label: 12/500 uppercase, letter-spaced. */
export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn('text-xs font-medium uppercase tracking-[0.04em]', className)}>{children}</p>
}

/** A key number: 36/700, tabular, with its label under it. */
export function KeyNumber({ value, label, className }: { value: ReactNode; label: ReactNode; className?: string }) {
  return (
    <div className={cn('min-w-0', className)}>
      <p className="text-[2.25rem] font-bold leading-none tabular-nums tracking-[-0.02em]">{value}</p>
      <p className="mt-1.5 text-[13px] font-medium">{label}</p>
    </div>
  )
}

/** A status: its family's colour, an icon and the word, never colour alone. */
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

/** A queue lane: a header in its family (name, count), then its rows. */
export function Lane({ title, count, family, children, empty }: { title: string; count: number; family: Family; children?: ReactNode; empty?: ReactNode }) {
  return (
    <section aria-label={`${title}, ${count}`} className="flex min-w-0 flex-col gap-2 rounded-xl bg-[var(--fo-sunken)] p-2">
      <header className={cn('flex min-h-9 items-center justify-between gap-2 rounded-lg px-3', FAMILY_CLASS[family])}>
        <h3 className="truncate text-[13px] font-semibold">{title}</h3>
        <span className={cn('text-sm font-bold tabular-nums', FAMILY_TEXT[family])}>{count}</span>
      </header>
      {count === 0 ? <p className="px-3 py-2 text-[13px] text-[var(--fo-ink-muted)]">{empty ?? 'No one here.'}</p> : <ul className="flex flex-col gap-1.5">{children}</ul>}
    </section>
  )
}

export interface Step {
  label: string
  done: boolean
  /** Moves the focus panel to this step. */
  onSelect?: () => void
}

/**
 * Steps with done / current / to-do. The current step is the first one not done; each step is a
 * 44 px button when it can be chosen, and says its state to a screen reader.
 */
export function Stepper({ steps, label = 'Steps' }: { steps: readonly Step[]; label?: string }) {
  const current = steps.findIndex((s) => !s.done)
  return (
    <ol aria-label={label} className="flex flex-col gap-1">
      {steps.map((step, i) => {
        const state = step.done ? 'done' : i === current ? 'current' : 'todo'
        const body = (
          <>
            <span
              aria-hidden="true"
              className={cn(
                'flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold tabular-nums',
                state === 'done' && 'bg-[var(--fo-sage-bg)] text-[var(--fo-sage-fg)]',
                state === 'current' && 'bg-[var(--fo-teal-700)] text-white',
                state === 'todo' && 'border border-[var(--fo-border-strong)] text-[var(--fo-ink-muted)]',
              )}
            >
              {state === 'done' ? <Check size={14} strokeWidth={2.6} /> : i + 1}
            </span>
            <span className={cn('min-w-0 flex-1 truncate text-sm', state === 'current' ? 'font-semibold text-[var(--fo-ink)]' : 'text-[var(--fo-ink-muted)]')}>{step.label}</span>
            <span className="sr-only">{state === 'done' ? ', done' : state === 'current' ? ', current step' : ', to do'}</span>
          </>
        )
        return (
          <li key={step.label} aria-current={state === 'current' ? 'step' : undefined}>
            {step.onSelect ? (
              <button
                type="button"
                onClick={step.onSelect}
                className={cn('flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left hover:bg-[var(--fo-sunken)]', state === 'current' && 'bg-[var(--fo-teal-bg)]')}
              >
                {body}
              </button>
            ) : (
              <div className={cn('flex min-h-11 items-center gap-3 rounded-lg px-3', state === 'current' && 'bg-[var(--fo-teal-bg)]')}>{body}</div>
            )}
          </li>
        )
      })}
    </ol>
  )
}

/** A loading block in the sunken tone. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('rounded-lg bg-[var(--fo-sunken)]', className)} />
}
