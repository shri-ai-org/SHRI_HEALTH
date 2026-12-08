/**
 * A history-search filter (D125) as chips: diagnoses, medications, lab results with their value and
 * date window, and visit reasons, plus the terms that couldn't be mapped. With `onChange` the
 * chips are editable: each can be removed, and a lab's comparison, value and dates can be changed.
 * Without it they only show the criteria (as above the results). One component, so the assistant's
 * criteria blocks can use it too.
 */
import { Pencil, X } from 'lucide-react'
import { useId, useState } from 'react'

import type { HistorySearchFilter, HistorySearchLab, HistorySearchLabComparator, HistorySearchUnmapped } from '../../../../src/api/generated/model'
import { hasDates, unmappedLine } from '../../../shri-health/historySearch'
import { cn } from '../lib/cn'
import { Select, TextInput } from './forms'
import { Icon, Pill } from './primitives'

const COMPARATORS: { code: HistorySearchLabComparator; label: string }[] = [
  { code: 'gt', label: 'over' },
  { code: 'ge', label: 'at least' },
  { code: 'lt', label: 'under' },
  { code: 'le', label: 'at most' },
  { code: 'eq', label: 'equal to' },
]
const COMPARATOR_LABEL = Object.fromEntries(COMPARATORS.map((c) => [c.code, c.label])) as Record<HistorySearchLabComparator, string>

/** A calendar day ("Jan 5, 2026"), read as written: a date-only value has no time zone to shift. */
export function formatDay(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  if (!y || !m || !d) return iso
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(y, m - 1, d)))
}

function window_(from?: string, to?: string): string | null {
  if (from && to) return `${formatDay(from)} to ${formatDay(to)}`
  if (from) return `since ${formatDay(from)}`
  if (to) return `until ${formatDay(to)}`
  return null
}

export function labLabel(l: HistorySearchLab): string {
  const name = l.display ?? l.code
  const value = l.comparator && l.value !== undefined ? ` ${COMPARATOR_LABEL[l.comparator]} ${l.value}${l.unit ? (l.unit === '%' ? '%' : ` ${l.unit}`) : ''}` : ''
  const when = window_(l.from, l.to)
  return `${name}${value}${when ? `, ${when}` : ''}${l.latestOnly ? ' (latest result)' : ''}`
}

type ChipKind = 'conditions' | 'medications' | 'labs' | 'visitReasons'

/** The filter without one criterion. */
export function withoutChip(f: HistorySearchFilter, kind: ChipKind, index: number): HistorySearchFilter {
  const list = (f[kind] ?? []) as unknown[]
  const next = { ...f, [kind]: list.filter((_, i) => i !== index) }
  if (kind === 'visitReasons' && next.visitReasons?.length === 0) {
    delete next.visitReasonsFrom
    delete next.visitReasonsTo
  }
  return next
}

const CHIP = 'inline-flex min-h-[44px] max-w-full items-center gap-[4px] rounded-full border border-sh-line bg-sh-surface pl-[14px] pr-0 text-[13px] text-sh-text'
const CHIP_BUTTON = 'grid size-[44px] shrink-0 place-items-center rounded-full text-sh-text-3 hover:bg-sh-hover hover:text-sh-text focus-visible:outline-2 focus-visible:outline-sh-accent'

function Chip({ label, kindLabel, onRemove, onEdit }: { label: string; kindLabel: string; onRemove?: () => void; onEdit?: () => void }) {
  return (
    <li className={cn(CHIP, !onRemove && 'pr-[14px]')}>
      <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-sh-text-3">{kindLabel}</span>
      <span className="min-w-0 truncate">{label}</span>
      {onEdit && (
        <button type="button" className={CHIP_BUTTON} aria-label={`Edit ${label}`} onClick={onEdit}>
          <Icon icon={Pencil} size={14} />
        </button>
      )}
      {onRemove && (
        <button type="button" className={CHIP_BUTTON} aria-label={`Remove ${label}`} onClick={onRemove}>
          <Icon icon={X} size={14} />
        </button>
      )}
    </li>
  )
}

function LabEditor({ lab, onDone }: { lab: HistorySearchLab; onDone: (l: HistorySearchLab) => void }) {
  const id = useId()
  const [draft, setDraft] = useState<HistorySearchLab>(lab)
  const set = (patch: Partial<HistorySearchLab>) => setDraft((d) => ({ ...d, ...patch }))
  return (
    <li className="flex w-full flex-col gap-[10px] rounded-[16px] border border-sh-line bg-sh-surface p-[12px]">
      <span className="text-[13px] font-semibold text-sh-text">{lab.display ?? lab.code}</span>
      <div className="grid grid-cols-2 gap-[8px] sm:grid-cols-4">
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-cmp`}>
          Comparison
          <Select id={`${id}-cmp`} value={draft.comparator ?? ''} onChange={(e) => set({ comparator: (e.target.value || undefined) as HistorySearchLabComparator | undefined })}>
            <option value="">Any value</option>
            {COMPARATORS.map((c) => (
              <option key={c.code} value={c.code}>
                {c.label}
              </option>
            ))}
          </Select>
        </label>
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-val`}>
          Value{lab.unit ? ` (${lab.unit})` : ''}
          <TextInput id={`${id}-val`} inputMode="decimal" value={draft.value ?? ''} onChange={(e) => set({ value: e.target.value.trim() === '' ? undefined : e.target.value.trim() })} />
        </label>
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-from`}>
          From
          <TextInput id={`${id}-from`} type="date" value={draft.from ?? ''} onChange={(e) => set({ from: e.target.value || undefined })} />
        </label>
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-to`}>
          To
          <TextInput id={`${id}-to`} type="date" value={draft.to ?? ''} onChange={(e) => set({ to: e.target.value || undefined })} />
        </label>
      </div>
      <Pill variant="primary" size="xl" className="self-start" onClick={() => onDone(clean(draft))}>
        Done
      </Pill>
    </li>
  )
}

/** Drops fields the user emptied, so no undefined goes in the request. */
function clean(l: HistorySearchLab): HistorySearchLab {
  return Object.fromEntries(Object.entries(l).filter(([, v]) => v !== undefined)) as HistorySearchLab
}

export function CriteriaChips({
  filter,
  unmapped = [],
  onChange,
  label = 'Search criteria',
}: {
  filter: HistorySearchFilter
  unmapped?: HistorySearchUnmapped[]
  /** Editable when given: removing a chip or editing a lab passes the new filter. */
  onChange?: (f: HistorySearchFilter) => void
  label?: string
}) {
  const [editing, setEditing] = useState<number | null>(null)
  const remove = onChange ? (kind: ChipKind, i: number) => () => onChange(withoutChip(filter, kind, i)) : () => undefined
  const editable = Boolean(onChange)
  const reasonsWhen = window_(filter.visitReasonsFrom, filter.visitReasonsTo)
  return (
    <div className="flex flex-col gap-[8px]">
      <ul aria-label={label} className="flex flex-wrap gap-[8px]">
        {(filter.conditions ?? []).map((c, i) => (
          <Chip key={`c${i}`} kindLabel="Diagnosis" label={`${c.display ?? c.code}${c.includeDescendants ? ' (and its subtypes)' : ''}`} {...(editable ? { onRemove: remove('conditions', i) } : {})} />
        ))}
        {(filter.medications ?? []).map((m, i) => (
          <Chip key={`m${i}`} kindLabel="Medication" label={`${m.display ?? m.code}${m.activeOnly ? ' (active)' : ''}`} {...(editable ? { onRemove: remove('medications', i) } : {})} />
        ))}
        {(filter.labs ?? []).map((l, i) =>
          editing === i && onChange ? (
            <LabEditor
              key={`l${i}`}
              lab={l}
              onDone={(next) => {
                onChange({ ...filter, labs: (filter.labs ?? []).map((x, j) => (j === i ? next : x)) })
                setEditing(null)
              }}
            />
          ) : (
            <Chip key={`l${i}`} kindLabel="Lab" label={labLabel(l)} {...(editable ? { onRemove: remove('labs', i), onEdit: () => setEditing(i) } : {})} />
          ),
        )}
        {(filter.visitReasons ?? []).map((r, i) => (
          <Chip key={`v${i}`} kindLabel="Visit reason" label={`${r}${reasonsWhen ? `, ${reasonsWhen}` : ''}`} {...(editable ? { onRemove: remove('visitReasons', i) } : {})} />
        ))}
      </ul>
      {unmapped.length > 0 && (
        <ul aria-label="Not searched" className="flex flex-col gap-[4px]">
          {unmapped.map((u, i) => (
            <li key={`${u.term}-${i}`} className="text-[12px] text-sh-text-2">
              {unmappedLine(u)}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Zero matches (Vimal on #85, 8 Dec): the criteria stay shown, and this says how to widen them. */
export function noMatchesText(filter: HistorySearchFilter): string {
  return `No patients match these criteria. To find more, remove a criterion${hasDates(filter) ? ' or widen the dates' : ''}.`
}
