// SHRI_HEALTH: the front office's date-of-birth field: its label, hint and message around the one
// shared DateOfBirthInput (src/design-system; bug 1), which types MM/DD/YYYY with the slashes
// filled in, opens a calendar, and is marked data-no-scan for the ABHA scanner listener. The
// parent gets yyyy-mm-dd for a real date, '' when empty, and what was typed while it is not yet a
// real date, so its own check can say so (D44).
import { CircleAlert } from 'lucide-react'
import { DateOfBirthInput } from '../../../../src/design-system/components/DateOfBirthInput'
import { cn } from '../../utils/cn'
import { errorClass, hintClass, inputClass, labelClass } from '../../utils/formClasses'

export { dobText, dobValue, maskDob } from '../../../../src/design-system/components/DateOfBirthInput'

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
  const describedBy = [`${id}-hint`, error ? `${id}-error` : null].filter(Boolean).join(' ')

  return (
    <div className="w-full">
      <label htmlFor={id} className={labelClass}>
        {label}
        {required ? <span className="text-critical-fg">*</span> : null}
      </label>
      <DateOfBirthInput
        id={id}
        name={name}
        label={label}
        value={value}
        onChange={onChange}
        onBlur={onBlur}
        max={max}
        required={required}
        aria-invalid={Boolean(error)}
        aria-describedby={describedBy}
        className={cn(inputClass, 'pr-14 tabular-nums sm:pr-12', error && errorClass)}
      />
      <p id={`${id}-hint`} className={hintClass}>
        Month, day, year: type the numbers and the slashes fill in.
      </p>
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-1.5 flex items-start gap-1.5 text-xs font-medium text-critical-fg">
          <CircleAlert aria-hidden="true" className="mt-px h-3.5 w-3.5 shrink-0" />
          {error}
        </p>
      ) : null}
    </div>
  )
}
