import type { ReactNode } from 'react'
import { AlertTriangle, CircleCheck, ClipboardList } from 'lucide-react'
import type { Patient } from '../../types/patient'
import { REAL_API } from '../../../shri-health/client'
import { Card, CardTitle } from '../../components/v2'

/**
 * The rooming flow's frame in the medical assistant's workspace (VITE_FEATURE_FO_REDESIGN): a
 * sticky patient header, the flow's own steps and panel, and its footer ("Complete rooming") at
 * the bottom right. The flow (RoomingFlow) keeps all its state, checks and saves.
 */
export function RoomingWorkspace({
  patient,
  reason,
  allergies,
  medications = null,
  footer,
  children,
}: {
  patient: Patient | undefined
  reason: string
  /** The visit's allergies once loaded (null while loading). */
  allergies: string[] | null
  /** The visit's medications once loaded (null while loading). */
  medications?: { name: string; dose: string }[] | null
  footer?: ReactNode
  children: ReactNode
}) {
  // "This visit": only what the flow has already loaded; hidden when there is nothing.
  const summary = Boolean(reason) || (allergies?.length ?? 0) > 0 || (medications?.length ?? 0) > 0
  return (
    <div className={summary ? 'grid grid-cols-1 gap-4 sm:gap-6 xl:grid-cols-[minmax(0,1fr)_17rem]' : undefined}>
      <Card flush aria-label={patient ? `Room ${patient.name}` : 'Room patient'} className="rooming-workspace flex min-w-0 flex-col">
        {/* The patient band: lavender (navy name 13.4:1, muted 5.2:1), the allergy chips coral. */}
        <header className="sticky top-0 z-10 rounded-t-[14px] border-b border-[var(--fo-hairline)] bg-[var(--fo-tint-lavender)] px-5 pb-4 pt-5 sm:px-6 sm:pt-6">
          {patient ? (
            <>
              <h2 className="text-xl font-bold text-[var(--fo-navy)]">{patient.name}</h2>
              <p className="mt-0.5 text-[13px] text-[var(--fo-muted)]">
                {[patient.age === null ? null : `${patient.age} y`, patient.sex, `${REAL_API ? 'MRN' : 'UHID'} ${patient.uhid}`].filter(Boolean).join(' · ')}
              </p>
            </>
          ) : (
            <h2 className="text-xl font-bold text-[var(--fo-navy)]">Room patient</h2>
          )}
          {allergies === null ? null : (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {allergies.length === 0 ? (
                <span className="inline-flex min-h-6 items-center gap-1.5 rounded-full bg-[var(--fo-neutral-bg)] px-2.5 text-xs font-semibold text-[var(--fo-neutral-fg)]">
                  <CircleCheck size={13} aria-hidden="true" />
                  No allergies on the chart yet
                </span>
              ) : (
                allergies.map((allergy) => (
                  <span key={allergy} className="inline-flex min-h-6 items-center gap-1.5 rounded-full bg-[var(--fo-critical-bg)] px-2.5 text-xs font-semibold text-[var(--fo-critical-fg)]">
                    <AlertTriangle size={13} aria-hidden="true" />
                    <span className="sr-only">Allergy: </span>
                    {allergy}
                  </span>
                ))
              )}
            </div>
          )}
        </header>
        <div className="flex-1 px-5 py-5 sm:px-6">{children}</div>
        {footer ? <div className="sticky bottom-0 rounded-b-[14px] border-t border-[var(--fo-hairline)] bg-[var(--fo-white)] px-5 py-3 sm:px-6">{footer}</div> : null}
      </Card>
      {/* "This visit": only what the flow has already loaded; hidden when there is nothing. */}
      {summary ? (
        // "This visit" on amber; its labels in the dark amber (6.8:1).
        <Card tone="amber" as="aside" aria-labelledby="this-visit" className="flex min-w-0 flex-col gap-5 self-start">
          <CardTitle id="this-visit" label="This visit" icon={ClipboardList} family="warn" />
          {reason ? (
            <div>
              <p className="text-[13px] font-semibold text-[var(--fo-warn-fg)]">Reason for visit</p>
              <p className="mt-0.5 text-sm text-[var(--fo-ink)]">{reason}</p>
            </div>
          ) : null}
          {allergies && allergies.length > 0 ? (
            <div>
              <p className="mb-1.5 text-[13px] font-semibold text-[var(--fo-warn-fg)]">Allergies</p>
              <AllergyRows labels={allergies} />
            </div>
          ) : null}
          {medications && medications.length > 0 ? (
            <div>
              <p className="mb-1 text-[13px] font-semibold text-[var(--fo-warn-fg)]">Medications</p>
              <MedicationRows items={medications} />
            </div>
          ) : null}
        </Card>
      ) : null}
    </div>
  )
}

type VitalKey = 'systolic' | 'diastolic' | 'heartRate' | 'temperature' | 'oxygenSaturation' | 'weight' | 'height'

/** One vitals field: its label, a 44 px input with the unit inside it, and the flow's own message. */
function VitalInput({
  id,
  label,
  unit,
  value,
  error,
  disabled,
  numeric,
  onChange,
}: {
  id: string
  label: string
  unit: string
  value: string
  error?: string
  disabled: boolean
  numeric?: boolean
  onChange: (value: string) => void
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-[var(--fo-ink)]">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          inputMode={numeric ? 'numeric' : 'decimal'}
          value={value}
          disabled={disabled}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => onChange(e.target.value)}
          className={`h-11 w-full rounded-md border bg-[var(--fo-white)] pl-3 pr-14 text-sm tabular-nums text-[var(--fo-ink)] focus:outline-2 focus:outline-offset-2 focus:outline-[var(--fo-blue)] disabled:bg-[var(--fo-well)] ${error ? 'border-[var(--fo-critical-fg)]' : 'border-[var(--fo-outline)]'}`}
        />
        <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-[13px] text-[var(--fo-muted)]">
          {unit}
        </span>
      </div>
      {error ? (
        <p id={`${id}-error`} className="text-[13px] font-medium text-[var(--fo-critical-fg)]">
          {error}
        </p>
      ) : null}
    </div>
  )
}

/**
 * The vitals in the workspace, grouped: blood pressure; heart and oxygen; temperature; body.
 * The values, the checks and their messages are the flow's own (no new rules).
 */
export function GroupedVitals({
  vitals,
  errors,
  disabled,
  onChange,
}: {
  vitals: Record<VitalKey, string>
  errors: Partial<Record<VitalKey, string>>
  disabled: boolean
  onChange: (field: VitalKey, value: string) => void
}) {
  const field = (key: VitalKey, label: string, unit: string, numeric = false) => (
    <VitalInput id={`rooming-${key}`} label={label} unit={unit} value={vitals[key]} error={errors[key]} disabled={disabled} numeric={numeric} onChange={(v) => onChange(key, v)} />
  )
  // A group with one field of the same name (Temperature) needs no group label.
  const group = (title: string | null, children: ReactNode, cols = 'sm:grid-cols-2') => (
    <fieldset className="min-w-0">
      {title ? <legend className="mb-2 text-xs font-semibold uppercase tracking-[0.06em] text-[var(--fo-muted)]">{title}</legend> : null}
      <div className={`grid grid-cols-1 gap-3 ${cols}`}>{children}</div>
    </fieldset>
  )
  return (
    <div className="@container">
    <div className="grid grid-cols-1 gap-6 @2xl:grid-cols-2">
      {group('Blood pressure', <>{field('systolic', 'Systolic', 'mmHg', true)}{field('diastolic', 'Diastolic', 'mmHg', true)}</>)}
      {group('Heart and oxygen', <>{field('heartRate', 'Heart rate', 'bpm')}{field('oxygenSaturation', 'SpO2', '%')}</>)}
      {group(null, field('temperature', 'Temperature', '°F'), 'sm:grid-cols-2')}
      {group('Body', <>{field('weight', 'Weight', 'lb')}{field('height', 'Height', 'in')}</>)}
    </div>
    </div>
  )
}

/** The chart's allergies as coral alert rows. */
export function AllergyRows({ labels }: { labels: string[] }) {
  return (
    <ul className="flex flex-col gap-1.5">
      {labels.map((label) => (
        <li key={label} className="flex min-h-10 items-center gap-2.5 rounded-md bg-[var(--fo-critical-bg)] px-3 text-sm font-semibold text-[var(--fo-critical-fg)]">
          <AlertTriangle size={16} aria-hidden="true" className="shrink-0" />
          <span className="sr-only">Allergy: </span>
          {label}
        </li>
      ))}
    </ul>
  )
}

/** The chart's medications as a tidy list: the name, then the dose in muted text. */
export function MedicationRows({ items }: { items: { name: string; dose: string }[] }) {
  return (
    <ul className="divide-y divide-[var(--fo-hairline)] border-y border-[var(--fo-hairline)]">
      {items.map((m) => (
        <li key={`${m.name}|${m.dose}`} className="flex min-h-11 flex-wrap items-baseline justify-between gap-x-4 py-2 text-sm">
          <span className="font-semibold text-[var(--fo-ink)]">{m.name}</span>
          {m.dose ? <span className="text-[var(--fo-muted)]">{m.dose}</span> : null}
        </li>
      ))}
    </ul>
  )
}
