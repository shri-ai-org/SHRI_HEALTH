/**
 * A history-search filter (D125) as chips: diagnoses, medications, lab results with their value and
 * date window, and visit reasons, plus the terms that couldn't be mapped. With `onChange` the
 * chips are editable: each can be removed, and a lab's comparison, value and dates can be changed.
 * Without it they only show the criteria (as above the results). One component, so the assistant's
 * criteria blocks can use it too.
 */
import { Pencil, X } from 'lucide-react'
import { useId, useState } from 'react'

import type { AdministrativeGender, HistorySearchFilter, HistorySearchLab, HistorySearchLabComparator, HistorySearchUnmapped } from '../../../../src/api/generated/model'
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

/** The chart's legal sex in plain words (#577: `gender` is the chart's administrative gender). */
const SEX_LABEL: Record<AdministrativeGender, string> = { female: 'Female', male: 'Male', other: 'Other', unknown: 'Unknown' }

/** Age in whole years (#577): "40 to 60", "50 and older", "60 and younger"; null without one. */
export function ageLabel(f: HistorySearchFilter): string | null {
  if (f.ageFrom !== undefined && f.ageTo !== undefined) return `${f.ageFrom} to ${f.ageTo}`
  if (f.ageFrom !== undefined) return `${f.ageFrom} and older`
  if (f.ageTo !== undefined) return `${f.ageTo} and younger`
  return null
}

/** Why an age range can't be used, in words; null when it can (the API refuses "from" above "to", D65). */
export function ageProblem(from: string, to: string): string | null {
  const whole = (v: string) => v === '' || (/^\d{1,3}$/.test(v) && Number(v) <= 130)
  if (!whole(from) || !whole(to)) return 'Use whole years from 0 to 130.'
  if (from !== '' && to !== '' && Number(from) > Number(to)) return '“From” must not be above “To”.'
  return null
}

type ChipKind = 'conditions' | 'medications' | 'labs' | 'visitReasons' | 'age' | 'sex'

/** The filter without one criterion. */
export function withoutChip(f: HistorySearchFilter, kind: ChipKind, index: number): HistorySearchFilter {
  if (kind === 'age' || kind === 'sex') {
    const next = { ...f }
    if (kind === 'age') {
      delete next.ageFrom
      delete next.ageTo
    } else delete next.gender
    return next
  }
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

function AgeEditor({ filter, onDone }: { filter: HistorySearchFilter; onDone: (f: HistorySearchFilter) => void }) {
  const id = useId()
  const [from, setFrom] = useState(filter.ageFrom === undefined ? '' : String(filter.ageFrom))
  const [to, setTo] = useState(filter.ageTo === undefined ? '' : String(filter.ageTo))
  const problem = ageProblem(from.trim(), to.trim())
  function done() {
    const next = withoutChip(filter, 'age', 0)
    if (from.trim() !== '') next.ageFrom = Number(from)
    if (to.trim() !== '') next.ageTo = Number(to)
    onDone(next)
  }
  return (
    <li className="flex w-full flex-col gap-[10px] rounded-[16px] border border-sh-line bg-sh-surface p-[12px]">
      <span className="text-[13px] font-semibold text-sh-text">Age, in whole years</span>
      <div className="grid grid-cols-2 gap-[8px] sm:max-w-[320px]">
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-from`}>
          From
          <TextInput id={`${id}-from`} inputMode="numeric" value={from} aria-invalid={Boolean(problem)} aria-describedby={problem ? `${id}-problem` : undefined} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2" htmlFor={`${id}-to`}>
          To
          <TextInput id={`${id}-to`} inputMode="numeric" value={to} aria-invalid={Boolean(problem)} aria-describedby={problem ? `${id}-problem` : undefined} onChange={(e) => setTo(e.target.value)} />
        </label>
      </div>
      {problem && (
        <p id={`${id}-problem`} role="alert" className="text-[12px] text-sh-crit-fg">
          {problem}
        </p>
      )}
      <Pill variant="primary" size="xl" className="self-start" disabled={Boolean(problem)} onClick={done}>
        Done
      </Pill>
    </li>
  )
}

function SexEditor({ filter, onDone }: { filter: HistorySearchFilter; onDone: (f: HistorySearchFilter) => void }) {
  const id = useId()
  const [sex, setSex] = useState<AdministrativeGender>(filter.gender ?? 'female')
  return (
    <li className="flex w-full flex-col gap-[10px] rounded-[16px] border border-sh-line bg-sh-surface p-[12px]">
      <label className="flex flex-col gap-[4px] text-[12px] text-sh-text-2 sm:max-w-[240px]" htmlFor={`${id}-sex`}>
        Legal sex
        <Select id={`${id}-sex`} value={sex} onChange={(e) => setSex(e.target.value as AdministrativeGender)}>
          {(Object.keys(SEX_LABEL) as AdministrativeGender[]).map((g) => (
            <option key={g} value={g}>
              {SEX_LABEL[g]}
            </option>
          ))}
        </Select>
      </label>
      <Pill variant="primary" size="xl" className="self-start" onClick={() => onDone({ ...filter, gender: sex })}>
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
  const [editing, setEditing] = useState<number | 'age' | 'sex' | null>(null)
  const remove = onChange ? (kind: ChipKind, i: number) => () => onChange(withoutChip(filter, kind, i)) : () => undefined
  const editable = Boolean(onChange)
  const reasonsWhen = window_(filter.visitReasonsFrom, filter.visitReasonsTo)
  const age = ageLabel(filter)
  const finish = (next: HistorySearchFilter) => {
    onChange?.(next)
    setEditing(null)
  }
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
        {/* Age and legal sex (#577) narrow the other criteria; they never stand alone. */}
        {age !== null &&
          (editing === 'age' && onChange ? (
            <AgeEditor key="age" filter={filter} onDone={finish} />
          ) : (
            <Chip key="age" kindLabel="Age" label={age} {...(editable ? { onRemove: remove('age', 0), onEdit: () => setEditing('age') } : {})} />
          ))}
        {filter.gender !== undefined &&
          (editing === 'sex' && onChange ? (
            <SexEditor key="sex" filter={filter} onDone={finish} />
          ) : (
            <Chip key="sex" kindLabel="Legal sex" label={SEX_LABEL[filter.gender]} {...(editable ? { onRemove: remove('sex', 0), onEdit: () => setEditing('sex') } : {})} />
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
