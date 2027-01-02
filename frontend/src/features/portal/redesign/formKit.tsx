import { AlertCircle, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from '../../../design-system/lib/cn'
import type { Tone } from './parts'

/*
 * The redesign's form kit: every patient-portal form is built from these, so they upgrade together.
 * Inputs, selects, labels, hints and inline errors are styled once in redesign.css (`.rd-form`).
 */

/** One step of a form: its number in navy (or a plain icon when unnumbered), a title and its fields. */
export function FormSection({ step, icon: Icon, tone = 'blue', title, description, children }: { step?: number; icon: LucideIcon; tone?: Tone; title: string; description?: ReactNode; children: ReactNode }) {
  const id = `section-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
  return (
    <section aria-labelledby={id} className="rd-form-section border-b border-(--rd-line) py-6 first:pt-0 last:border-b-0 last:pb-0">
      <div className="mb-5 flex items-baseline gap-3">
        {step ? (
          <span aria-hidden="true" className="w-7 shrink-0 text-[1.75rem] leading-none font-semibold text-(--rd-brand) tabular-nums">
            {step}
          </span>
        ) : (
          <span aria-hidden="true" className={cn(`rd-tone-${tone}`, 'shrink-0 self-center text-(--rd-ink-tone)')}>
            <Icon size={20} />
          </span>
        )}
        <div className="min-w-0">
          <h2 id={id} className="text-xl font-semibold tracking-tight text-(--rd-ink)">
            {step ? <span className="sr-only">Step {step}: </span> : null}
            {title}
          </h2>
          {description ? <p className="mt-0.5 text-sm text-(--rd-muted)">{description}</p> : null}
        </div>
      </div>
      <div className="space-y-5">{children}</div>
    </section>
  )
}

export type Choice = { value: string; label: string; detail?: string }

/**
 * A few options as selectable rows (radio buttons). The first option carries the field's id, so the
 * error summary's link lands on it.
 */
export function ChoiceGroup({ id, label, hint, error, required, options, value, onChange, disabled }: { id: string; label: string; hint?: string | undefined; error?: string | undefined; required?: boolean; options: Choice[]; value: string; onChange: (v: string) => void; disabled?: boolean }) {
  const hintId = hint ? `${id}-hint` : undefined
  const errorId = error ? `${id}-error` : undefined
  return (
    <fieldset aria-describedby={[hintId, errorId].filter(Boolean).join(' ') || undefined} disabled={disabled} className="min-w-0">
      <legend className="mb-1.5 font-medium text-(--rd-ink)">
        {label}
        {required ? (
          <span className="ml-1 text-(--rd-rose-ink)">
            <span aria-hidden="true">*</span>
            <span className="sr-only"> (required)</span>
          </span>
        ) : null}
      </legend>
      {hint ? (
        <p id={hintId} className="mb-2 text-sm text-(--rd-muted)">
          {hint}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {options.map((o, i) => {
          const on = o.value === value
          return (
            <label
              key={o.value}
              className={cn(
                'rd-choice flex min-h-12 cursor-pointer items-center gap-2.5 rounded-xl border-[1.5px] px-3.5 py-2',
                // Nothing chosen: every option is in error. A refused choice: only that one.
                error && (!value || on) ? 'border-(--rd-rose-ink)' : on ? 'border-(--rd-current-ink)' : 'border-(--rd-field-line) hover:border-(--rd-muted)',
                on ? 'bg-(--rd-current-bg) text-(--rd-current-ink)' : 'bg-(--rd-card) text-(--rd-ink)',
                disabled ? 'cursor-not-allowed opacity-60' : '',
              )}
            >
              <input type="radio" name={id} id={i === 0 ? id : `${id}-${i}`} value={o.value} checked={on} onChange={() => onChange(o.value)} className="size-4 accent-(--rd-current-ink)" />
              <span className="min-w-0">
                <span className="block font-medium">{o.label}</span>
                {o.detail ? <span className="block text-sm text-(--rd-muted)">{o.detail}</span> : null}
              </span>
            </label>
          )
        })}
      </div>
      {error ? (
        <p id={errorId} className="mt-1.5 text-sm font-medium text-(--rd-rose-ink)">
          {error}
        </p>
      ) : null}
    </fieldset>
  )
}

export interface ErrorSummaryProps {
  errors: Array<{ fieldId: string; message: string }>
  /** Focus moves here when this changes: a count of submits for a form that checks again as the patient types. Default: each new list. */
  focusKey?: unknown
}

/** The calm error summary: soft tint, a count, links that move focus to each field (WCAG 3.3.1). */
export function CalmErrorSummary({ errors, focusKey = errors }: ErrorSummaryProps) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    box.current?.focus()
  }, [focusKey])
  if (errors.length === 0) return null
  return (
    <div ref={box} tabIndex={-1} role="alert" className="rd-tone-rose flex gap-3 rounded-xl border border-(--rd-line) bg-(--rd-bg) px-4 py-3 text-(--rd-ink-tone) outline-none focus-visible:ring-2 focus-visible:ring-(--rd-ink-tone)">
      <AlertCircle aria-hidden="true" size={20} className="mt-0.5 shrink-0" />
      <div className="min-w-0">
        <p className="font-semibold">{errors.length === 1 ? 'There is 1 thing to fix' : `There are ${errors.length} things to fix`}</p>
        <ul className="mt-1 space-y-0.5 text-sm">
          {errors.map((e) => (
            <li key={e.fieldId}>
              <a
                href={`#${e.fieldId}`}
                className="inline-flex min-h-11 items-center underline underline-offset-2 lg:min-h-0"
                onClick={(ev) => {
                  ev.preventDefault()
                  document.getElementById(e.fieldId)?.focus()
                }}
              >
                {e.message}
              </a>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

/** A short summary of what is being booked or sent; sticky beside the form on wide screens. */
export function SummaryCard({ title, rows, footer }: { title: string; rows: Array<{ term: string; value: ReactNode }>; footer?: ReactNode }) {
  return (
    <aside aria-label={title} className="self-start rounded-xl border border-(--rd-line) bg-(--rd-card) p-4 lg:sticky lg:top-6">
      <h2 className="mb-3 font-semibold text-(--rd-ink)">{title}</h2>
      <dl className="space-y-2.5">
        {rows.map((r) => (
          <div key={r.term} className="flex flex-col">
            <dt className="text-sm text-(--rd-muted)">{r.term}</dt>
            <dd className="font-medium text-(--rd-ink)">{r.value}</dd>
          </div>
        ))}
      </dl>
      {footer ? <div className="mt-4 border-t border-(--rd-line) pt-3 text-sm text-(--rd-muted)">{footer}</div> : null}
    </aside>
  )
}

/** The form's actions: one primary, quiet secondary; on phones a bar stuck above the tab bar. */
export function ActionBar({ children }: { children: ReactNode }) {
  return (
    <div className="rd-action-bar sticky bottom-16 z-10 -mx-4 flex gap-3 [&>*:last-child]:flex-1 sm:[&>*:last-child]:flex-none border-t border-(--rd-line) bg-(--rd-card) px-4 py-3 sm:static sm:mx-0 sm:justify-end sm:border-t-0 sm:bg-transparent sm:px-0 sm:pt-6 md:bottom-0">
      {children}
    </div>
  )
}
