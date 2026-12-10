// SHRI_HEALTH: the front office's date-of-birth field (Vimal's review, 8 Dec). U.S. MM/DD/YYYY typed
// as digits only: the slashes fill in after the month and the day, a pasted "04/12/1990" or
// "04121990" works, and anything but digits is ignored. A calendar button opens a month grid (a
// bottom sheet on phones, through Modal). The parent gets yyyy-mm-dd for a real date, '' when
// empty, and what was typed while it is not yet a real date, so its own check can say so (D44).
import { CalendarDays, ChevronLeft, ChevronRight, CircleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { cn } from '../../utils/cn'
import { errorClass, hintClass, inputClass, labelClass } from '../../utils/formClasses'
import { Button } from './Button'
import { Modal } from './Modal'

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']
const FIRST_YEAR = 1900

/**
 * Digits only, with the slashes filled in: "04" becomes "04/" while typing. While deleting, a
 * slash is added only if it is still there, so backspace can go back over it.
 */
export function maskDob(raw: string, deleting = false): string {
  const digits = raw.replace(/\D/g, '').slice(0, 8)
  const keepSlash = !deleting || raw.endsWith('/')
  let out = digits.slice(0, 2)
  if (digits.length > 2 || (digits.length === 2 && keepSlash)) out += '/'
  out += digits.slice(2, 4)
  if (digits.length > 4 || (digits.length === 4 && keepSlash)) out += '/'
  return out + digits.slice(4)
}

function iso(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function realDate(year: number, month: number, day: number): boolean {
  const d = new Date(Date.UTC(year, month - 1, day))
  return year >= FIRST_YEAR && d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day
}

/** yyyy-mm-dd for a complete real date, '' for nothing typed, otherwise the text as typed. */
export function dobValue(text: string): string {
  const digits = text.replace(/\D/g, '')
  if (!digits) return ''
  if (digits.length !== 8) return text
  const [month, day, year] = [Number(digits.slice(0, 2)), Number(digits.slice(2, 4)), Number(digits.slice(4))]
  return realDate(year, month, day) ? iso(year, month, day) : text
}

/** yyyy-mm-dd as MM/DD/YYYY; anything else is shown as it is. */
export function dobText(value: string): string {
  const m = ISO.exec(value)
  return m ? `${m[2]}/${m[3]}/${m[1]}` : value
}

function addDays(value: string, days: number): string {
  const [y, m, d] = value.split('-').map(Number) as [number, number, number]
  const next = new Date(Date.UTC(y, m - 1, d + days))
  return iso(next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate())
}

function spoken(value: string): string {
  const [y, m, d] = value.split('-').map(Number) as [number, number, number]
  return `${MONTHS[m - 1]} ${d}, ${y}`
}

export function DateOfBirthField({
  id,
  name,
  label,
  required,
  value,
  onChange,
  onBlur,
  error,
  max,
}: {
  id: string
  name?: string
  label: string
  required?: boolean
  value: string
  onChange: (value: string) => void
  onBlur?: () => void
  error?: string | undefined
  /** The latest date allowed (today), as yyyy-mm-dd. */
  max: string
}) {
  const [text, setText] = useState(() => dobText(value))
  // A new value from outside (the calendar, a reset) replaces the text; typing doesn't.
  const [seen, setSeen] = useState(value)
  if (value !== seen) {
    setSeen(value)
    if (value !== dobValue(text)) setText(dobText(value))
  }
  const [open, setOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)

  function type(raw: string) {
    const next = maskDob(raw, raw.length < text.length)
    setText(next)
    onChange(dobValue(next))
  }

  function pick(date: string) {
    setText(dobText(date))
    onChange(date)
    close()
  }

  function close() {
    setOpen(false)
    window.setTimeout(() => button.current?.focus(), 0)
  }

  const describedBy = [`${id}-hint`, error ? `${id}-error` : null].filter(Boolean).join(' ')

  return (
    <div className="w-full">
      <label htmlFor={id} className={labelClass}>
        {label}
        {required ? <span className="text-critical-fg">*</span> : null}
      </label>
      <div className="relative">
        <input
          id={id}
          name={name}
          value={text}
          inputMode="numeric"
          autoComplete="bday"
          // Typed, never scanned: the ABHA scanner listener leaves fast typing here alone.
          data-no-scan=""
          placeholder="MM/DD/YYYY"
          maxLength={10}
          required={required}
          onChange={(event) => type(event.target.value)}
          onBlur={onBlur}
          aria-invalid={Boolean(error)}
          aria-describedby={describedBy}
          className={cn(inputClass, 'pr-14 tabular-nums sm:pr-12', error && errorClass)}
        />
        <button
          ref={button}
          type="button"
          onClick={() => setOpen(true)}
          aria-haspopup="dialog"
          aria-label={`Choose ${label} from a calendar`}
          title="Choose from a calendar"
          className="focus-ring absolute right-1.5 top-1/2 inline-flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-lg border border-primary-600/20 bg-primary-50 text-primary-text transition-colors duration-150 hover:border-primary-600/40 hover:bg-primary-100 sm:h-9 sm:w-9"
        >
          <CalendarDays aria-hidden="true" className="h-4 w-4" />
        </button>
      </div>
      <p id={`${id}-hint`} className={hintClass}>
        Month, day, year: type the numbers and the slashes fill in.
      </p>
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-1.5 flex items-start gap-1.5 text-xs font-medium text-critical-fg">
          <CircleAlert aria-hidden="true" className="mt-px h-3.5 w-3.5 shrink-0" />
          {error}
        </p>
      ) : null}
      <Modal open={open} onClose={close} title={label} description="Pick the month and year, then the day." className="sm:max-w-sm" footer={<Button variant="outline" onClick={close}>Cancel</Button>}>
        {open ? <Calendar selected={ISO.test(value) ? value : null} max={max} onPick={pick} /> : null}
      </Modal>
    </div>
  )
}

function Calendar({ selected, max, onPick }: { selected: string | null; max: string; onPick: (date: string) => void }) {
  const start = selected ?? max
  const [focus, setFocus] = useState(start)
  const [year, month] = focus.split('-').map(Number) as [number, number]
  const grid = useRef<HTMLDivElement>(null)
  const maxYear = Number(max.slice(0, 4))

  useEffect(() => {
    grid.current?.querySelector<HTMLButtonElement>(`[data-date="${focus}"]`)?.focus()
  }, [focus])

  function show(nextYear: number, nextMonth: number) {
    const day = Math.min(Number(focus.slice(8)), new Date(Date.UTC(nextYear, nextMonth, 0)).getUTCDate())
    const next = iso(nextYear, nextMonth, day)
    setFocus(next > max ? max : next)
  }

  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
    if (step === undefined) return
    event.preventDefault()
    const next = addDays(focus, step)
    if (next <= max && Number(next.slice(0, 4)) >= FIRST_YEAR) setFocus(next)
  }

  const lead = new Date(Date.UTC(year, month - 1, 1)).getUTCDay()
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate()
  const today = max
  const prevOk = year > FIRST_YEAR || month > 1
  const nextOk = iso(year, month, 1) < iso(maxYear, Number(max.slice(5, 7)), 1)

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => (month === 1 ? show(year - 1, 12) : show(year, month - 1))}
          disabled={!prevOk}
          aria-label="Previous month"
          className="focus-ring inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-text disabled:opacity-40"
        >
          <ChevronLeft aria-hidden="true" className="h-4 w-4" />
        </button>
        <select aria-label="Month" value={month} onChange={(e) => show(year, Number(e.target.value))} className={cn(inputClass, 'min-w-0 flex-1')}>
          {MONTHS.map((m, i) => (
            <option key={m} value={i + 1} disabled={year === maxYear && i + 1 > Number(max.slice(5, 7))}>
              {m}
            </option>
          ))}
        </select>
        <select aria-label="Year" value={year} onChange={(e) => show(Number(e.target.value), month)} className={cn(inputClass, 'w-24 shrink-0')}>
          {Array.from({ length: maxYear - FIRST_YEAR + 1 }, (_, i) => maxYear - i).map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => (month === 12 ? show(year + 1, 1) : show(year, month + 1))}
          disabled={!nextOk}
          aria-label="Next month"
          className="focus-ring inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-text disabled:opacity-40"
        >
          <ChevronRight aria-hidden="true" className="h-4 w-4" />
        </button>
      </div>
      <div ref={grid} role="group" aria-label={`${MONTHS[month - 1]} ${year}`} onKeyDown={onKey} className="grid grid-cols-7 gap-1 text-center">
        {WEEKDAYS.map((w) => (
          <span key={w} aria-hidden="true" className="py-1 text-xs font-medium text-ink-subtle">
            {w}
          </span>
        ))}
        {Array.from({ length: lead }, (_, i) => (
          <span key={`lead-${i}`} aria-hidden="true" />
        ))}
        {Array.from({ length: days }, (_, i) => {
          const date = iso(year, month, i + 1)
          const isSelected = date === selected
          return (
            <button
              key={date}
              type="button"
              data-date={date}
              tabIndex={date === focus ? 0 : -1}
              disabled={date > max}
              aria-label={spoken(date)}
              aria-pressed={isSelected}
              aria-current={date === today ? 'date' : undefined}
              onClick={() => onPick(date)}
              className={cn(
                'focus-ring h-10 rounded-xl text-sm tabular-nums transition-colors duration-150 disabled:text-ink-subtle disabled:opacity-40',
                isSelected ? 'bg-primary-600 font-semibold text-white' : 'text-ink hover:bg-primary-50',
                date === today && !isSelected && 'ring-1 ring-primary-600/40',
              )}
            >
              {i + 1}
            </button>
          )
        })}
      </div>
    </div>
  )
}
