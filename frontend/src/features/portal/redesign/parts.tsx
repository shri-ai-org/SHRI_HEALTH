import { ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '../../../design-system/lib/cn'
import { Link } from '../router'
import logo from './logo.png'

/** The redesign's soft accents: one per tile, the same set for chips. */
export type Tone = 'teal' | 'violet' | 'blue' | 'amber' | 'rose' | 'neutral'

/** A small status chip: soft fill, dark text of the same family. */
export function Chip({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={cn(`rd-tone-${tone}`, 'inline-flex items-center gap-1.5 rounded-full bg-(--rd-bg) px-2.5 py-0.5 text-sm font-medium whitespace-nowrap text-(--rd-ink-tone)')}>
      <span aria-hidden="true" className="size-1.5 rounded-full bg-(--rd-dot)" />
      {children}
    </span>
  )
}

/** The soft band behind each page's header: navy for visits and account, sage for health records, lavender for messages. */
export type Band = 'navy' | 'sage' | 'lavender'
const SAGE = ['/test-results', '/health-issues', '/allergies', '/prescriptions', '/health-trends', '/immunizations', '/reports', '/patient-documents', '/document-templates', '/patient-education']
export function bandFor(path: string): Band {
  const under = (p: string) => path === p || path.startsWith(`${p}/`)
  if (under('/messages')) return 'lavender'
  if (SAGE.some(under)) return 'sage'
  return 'navy'
}

/** The logo: the ribbon, as in the other portals. Always beside the name "Shri-AI Health". */
export function BrandMark() {
  return <img src={logo} alt="" width={153} height={256} draggable={false} className="block h-10 w-auto shrink-0 object-contain select-none" />
}

/** Up to two initials, for people (never a photo). */
export function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : '')).toUpperCase()
}

/** A section without a card frame: a title row over hairline-divided content. */
export function Section({ id, title, action, children, className }: { id: string; title: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-labelledby={id} className={className}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 id={id} className="text-lg font-semibold text-(--rd-ink)">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  )
}

/** One list row that opens something: leading mark, text, optional chip, chevron. 44px or more. */
export function RowLink({ to, lead, title, detail, chip }: { to: string; lead?: ReactNode; title: ReactNode; detail?: ReactNode; chip?: ReactNode }) {
  return (
    <Link to={to} className="rd-row flex min-h-14 items-center gap-3 px-4 py-3 hover:bg-(--rd-hover)">
      {lead}
      <span className="min-w-0 flex-1">
        <span className="block font-medium text-(--rd-ink)">{title}</span>
        {detail ? <span className="mt-0.5 block text-sm text-(--rd-muted)">{detail}</span> : null}
      </span>
      {chip ? <span className="hidden shrink-0 sm:inline-flex">{chip}</span> : null}
      <ChevronRight aria-hidden="true" size={18} className="shrink-0 text-(--rd-muted)" />
    </Link>
  )
}

/** A white panel with a hairline: used for lists, so not every section is the same card. */
export function Panel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('overflow-hidden rounded-xl border border-(--rd-line) bg-(--rd-card)', className)}>{children}</div>
}

/** A round icon well in a tone (activity feed, empty states). */
export function IconDot({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span aria-hidden="true" className={cn(`rd-tone-${tone}`, 'flex size-9 shrink-0 items-center justify-center rounded-full bg-(--rd-bg) text-(--rd-ink-tone)')}>
      {children}
    </span>
  )
}

/** The two-way switch (Upcoming / Past): real tabs, arrow keys move between them. */
export function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Array<{ value: T; label: string }>; onChange: (v: T) => void }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex rounded-lg border border-(--rd-line) bg-(--rd-card) p-1">
      {options.map((o, i) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          id={`tab-${o.value}`}
          aria-selected={o.value === value}
          aria-controls={`panel-${o.value}`}
          tabIndex={o.value === value ? 0 : -1}
          onClick={() => onChange(o.value)}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            const next = options[(i + (e.key === 'ArrowRight' ? 1 : options.length - 1)) % options.length]
            if (!next) return
            onChange(next.value)
            document.getElementById(`tab-${next.value}`)?.focus()
          }}
          className={cn(
            'min-h-11 rounded-md px-4 text-sm font-medium',
            o.value === value ? 'bg-(--rd-current-bg) text-(--rd-current-ink)' : 'text-(--rd-muted) hover:bg-(--rd-hover)',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
