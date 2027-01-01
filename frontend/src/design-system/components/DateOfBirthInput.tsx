/**
 * SHRI_HEALTH: the one date-of-birth input for every app (bug 1; moved from the front office's
 * field, Vimal's review of 8 Dec). U.S. MM/DD/YYYY typed as digits only: the slashes fill in after
 * the month and the day, and anything but digits is ignored. A pasted "04/12/1990", "04121990" or
 * ISO "1990-04-12" fills the field; other pasted text is refused and what is typed stays. Editing
 * in the middle keeps the cursor beside the digit just typed or deleted (Vimal, after #616). A calendar button opens a month grid (a bottom sheet on phones, through Modal). It is
 * marked `data-no-scan`, so the front office's ID-card scanner listener leaves fast typing alone.
 *
 * `onChange` gets yyyy-mm-dd for a real date, '' when empty, and the text as typed while it is not
 * yet a real date (the front office's own check names it). `onValueChange` has DateInput's
 * contract instead: yyyy-mm-dd, '' when empty, or null while it is not a real date. Each screen
 * keeps its own required rule (D44) and sends ISO to the API.
 */

import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type ClipboardEvent, type InputHTMLAttributes, type KeyboardEvent } from 'react'

import { caretAfterDigits, deleteAcrossFormat, dobText, dobValue, FIRST_YEAR, isoDate as iso, localToday, maskDob, pastedDob } from '../../lib/usInputFormat'
import { cn } from '../lib/cn'
import { Button } from './Button'
import { inputClass } from './Field'
import { Modal } from './Modal'

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']

// The typing rules are shared with every app (src/lib/usInputFormat.ts); re-exported for old imports.
export { caretAfterDigits, dobText, dobValue, maskDob, pastedDob }

function addDays(value: string, days: number): string {
  const [y, m, d] = value.split('-').map(Number) as [number, number, number]
  const next = new Date(Date.UTC(y, m - 1, d + days))
  return iso(next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate())
}

function spoken(value: string): string {
  const [y, m, d] = value.split('-').map(Number) as [number, number, number]
  return `${MONTHS[m - 1]} ${d}, ${y}`
}

export interface DateOfBirthInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type' | 'max'> {
  id: string
  /** What the field is called, for the calendar's button and title. */
  label: string
  /** yyyy-mm-dd, '' or the text as typed. */
  value: string
  onChange?: (value: string) => void
  onValueChange?: (iso: string | null) => void
  /** The latest date allowed, as yyyy-mm-dd; today when not given. */
  max?: string
  /** The earliest date allowed, as yyyy-mm-dd; 1900-01-01 when not given (an appointment: today). */
  min?: string
}

export function DateOfBirthInput({ id, label, value, onChange, onValueChange, max = localToday(), min = iso(FIRST_YEAR, 1, 1), autoComplete = 'bday', className, ...rest }: DateOfBirthInputProps) {
  const [text, setText] = useState(() => dobText(value))
  // A new value from outside (the calendar, a reset) replaces the text; typing doesn't.
  const [seen, setSeen] = useState(value)
  if (value !== seen) {
    setSeen(value)
    // A parent that keeps only real dates sends '' while a date is half typed: keep the typing.
    const halfTyped = value === '' && text !== '' && !ISO.test(dobValue(text))
    if (value !== dobValue(text) && !halfTyped) setText(dobText(value))
  }
  const [open, setOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLInputElement>(null)
  // Where the cursor goes after the next render; React's new value would otherwise put it at the end.
  const caret = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (caret.current !== null && input.current === document.activeElement) input.current?.setSelectionRange(caret.current, caret.current)
    caret.current = null
  })

  function emit(next: string) {
    onChange?.(next)
    onValueChange?.(next === '' ? '' : ISO.test(next) ? next : null)
  }

  /** Mask `raw` and keep the cursor after the same number of digits as at `at` in `raw`. */
  function apply(raw: string, at: number, deleting: boolean) {
    const next = maskDob(raw, deleting)
    setText(next)
    caret.current = caretAfterDigits(next, raw.slice(0, at).replace(/\D/g, '').length, !deleting)
    emit(dobValue(next))
  }

  function type(event: ChangeEvent<HTMLInputElement>) {
    const deleting = event.target.value.length < text.length
    // Backspace or Delete that took only a slash in the middle takes the digit beside it instead.
    const { raw, at } = deleteAcrossFormat(text, event.target.value, event.target.selectionStart ?? event.target.value.length, (event.nativeEvent as InputEvent).inputType)
    apply(raw, at, deleting)
  }

  function paste(event: ClipboardEvent<HTMLInputElement>) {
    event.preventDefault()
    const pasted = event.clipboardData.getData('text')
    const whole = pastedDob(pasted)
    if (whole) return apply(whole, whole.length, false)
    // Part of a date (digits, maybe slashes) goes in at the cursor; anything else is refused.
    if (!/^[\d/]+$/.test(pasted.trim())) return
    const { selectionStart: start, selectionEnd: end } = event.currentTarget
    const from = start ?? text.length
    const raw = text.slice(0, from) + pasted.trim() + text.slice(end ?? from)
    apply(raw, from + pasted.trim().length, false)
  }

  function pick(date: string) {
    setText(dobText(date))
    emit(date)
    close()
  }

  function close() {
    setOpen(false)
    window.setTimeout(() => button.current?.focus(), 0)
  }

  return (
    <>
      <div className="relative">
        <input
          {...rest}
          id={id}
          type="text"
          value={text}
          inputMode="numeric"
          autoComplete={autoComplete}
          // Typed, never scanned: the front office's scanner listener leaves fast typing here alone.
          data-no-scan=""
          placeholder="MM/DD/YYYY"
          maxLength={10}
          ref={input}
          onChange={type}
          onPaste={paste}
          className={cn(inputClass, 'pr-14 tabular-nums sm:pr-12', className)}
        />
        <button
          ref={button}
          type="button"
          onClick={() => setOpen(true)}
          aria-haspopup="dialog"
          aria-label={`Choose ${label} from a calendar`}
          title="Choose from a calendar"
          className="focus-ring absolute right-1.5 top-1/2 inline-flex h-10 w-10 -translate-y-1/2 before:absolute before:-inset-0.5 before:content-[''] items-center justify-center rounded-lg border border-primary-600/20 bg-primary-50 text-primary-text transition-colors duration-150 hover:border-primary-600/40 hover:bg-primary-100 sm:h-9 sm:w-9"
        >
          <CalendarDays aria-hidden="true" className="h-4 w-4" />
        </button>
      </div>
      <Modal open={open} onClose={close} title={label} size="sm" footer={<Button variant="outline" onClick={close}>Cancel</Button>}>
        <p className="mb-3 text-sm text-ink-subtle">Pick the month and year, then the day.</p>
        {open ? <Calendar selected={ISO.test(value) && value >= min && value <= max ? value : null} min={min} max={max} onPick={pick} /> : null}
      </Modal>
    </>
  )
}

function Calendar({ selected, min, max, onPick }: { selected: string | null; min: string; max: string; onPick: (date: string) => void }) {
  // With a range that starts after 1900 (an appointment), the calendar opens at its first day.
  const start = selected ?? (min > iso(FIRST_YEAR, 1, 1) ? min : max)
  const [focus, setFocus] = useState(start)
  const [year, month] = focus.split('-').map(Number) as [number, number]
  const grid = useRef<HTMLDivElement>(null)
  const maxYear = Number(max.slice(0, 4))
  const minYear = Math.max(FIRST_YEAR, Number(min.slice(0, 4)))

  useEffect(() => {
    grid.current?.querySelector<HTMLButtonElement>(`[data-date="${focus}"]`)?.focus()
  }, [focus])

  function show(nextYear: number, nextMonth: number) {
    const day = Math.min(Number(focus.slice(8)), new Date(Date.UTC(nextYear, nextMonth, 0)).getUTCDate())
    const next = iso(nextYear, nextMonth, day)
    setFocus(next > max ? max : next < min ? min : next)
  }

  function onKey(event: KeyboardEvent<HTMLButtonElement>) {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
    if (step === undefined) return
    event.preventDefault()
    const next = addDays(focus, step)
    if (next <= max && next >= min && Number(next.slice(0, 4)) >= FIRST_YEAR) setFocus(next)
  }

  const lead = new Date(Date.UTC(year, month - 1, 1)).getUTCDay()
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate()
  // The day marked "today": the range's end for a birth date, its start for an appointment.
  const today = min > iso(FIRST_YEAR, 1, 1) ? min : max
  const prevOk = iso(year, month, 1) > iso(minYear, Number(min.slice(5, 7)), 1) && (year > FIRST_YEAR || month > 1)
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
            <option key={m} value={i + 1} disabled={(year === maxYear && i + 1 > Number(max.slice(5, 7))) || (year === minYear && i + 1 < Number(min.slice(5, 7)))}>
              {m}
            </option>
          ))}
        </select>
        <select aria-label="Year" value={year} onChange={(e) => show(Number(e.target.value), month)} className={cn(inputClass, 'w-24 shrink-0')}>
          {Array.from({ length: maxYear - minYear + 1 }, (_, i) => maxYear - i).map((y) => (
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
      <div ref={grid} role="group" aria-label={`${MONTHS[month - 1]} ${year}`} className="grid grid-cols-7 gap-1 text-center">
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
              disabled={date > max || date < min}
              aria-label={spoken(date)}
              aria-pressed={isSelected}
              aria-current={date === today ? 'date' : undefined}
              onClick={() => onPick(date)}
              onKeyDown={onKey}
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
