/**
 * SHRI_HEALTH: "At a glance" — the first card on the record overview (S-06-11) with the API (item 4
 * of the demo plan, #85). Six rows, each from a read the record already uses (logic/glance.ts),
 * read together under one skeleton: the active problems, the current medications, the allergies,
 * the latest vitals, the latest abnormal lab results and the last visit. A row whose read fails
 * says so and retries alone; the others stay. A restricted chart goes to the route's sealed card.
 * Each row's title opens its tab, where the record has one (Condition, Prescriptions, Test results,
 * Appointments); allergies and vitals have no tab of their own. Every time is the clinic's (D40).
 */

import { Activity, CalendarCheck, FlaskConical, Pill, Stethoscope, TriangleAlert, type LucideIcon } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { Patient } from '@/data/kit'

import { formatClinicDateTime, formatDate } from '../../../shri-health/format'
import { cn } from '../lib/cn'
import { GLANCE_KEYS, isRestricted, loadGlance, loadRow, type Glance, type GlanceKey, type Listed } from '../logic/glance'
import { recordPath, type RecordSection } from '../logic/record'
import { Skeleton } from '../ui/primitives'
import { AllergyBlock, IconTile, RecordEmpty, toneInsetBar, type RecordTone } from './recordUi'

const TITLE: Record<GlanceKey, string> = {
  problems: 'Active problems',
  medications: 'Current medications',
  allergies: 'Allergies',
  vitals: 'Latest vitals',
  labs: 'Latest abnormal results',
  lastVisit: 'Last visit',
}
/** The tab each row opens; allergies and vitals have none. */
const TAB: Partial<Record<GlanceKey, RecordSection>> = { problems: 'condition', medications: 'prescriptions', labs: 'results', lastVisit: 'appointments' }

const NONE = 'None recorded'

/** Each tile's look: a 4px bar and a tinted icon tile (recordUi). Colour means something: crit for
 *  allergies (on the critical fill, the block the eye finds first), warn for abnormal labs, the
 *  accent for the rest. */
const LOOK: Record<GlanceKey, { icon: LucideIcon; tone: RecordTone; fill?: string }> = {
  problems: { icon: Stethoscope, tone: 'accent' },
  medications: { icon: Pill, tone: 'accent' },
  allergies: { icon: TriangleAlert, tone: 'crit', fill: 'bg-sh-crit-bg' },
  vitals: { icon: Activity, tone: 'accent' },
  labs: { icon: FlaskConical, tone: 'warn' },
  lastVisit: { icon: CalendarCheck, tone: 'accent' },
}

/** The medicines list runs long, so it takes two rows beside the short tiles, and the last visit runs full
 *  width under them: tiles in a row share its height without large empty blocks (Minalini, 29 Dec). */
const SPAN: Partial<Record<GlanceKey, string>> = { medications: 'md:row-span-2', lastVisit: 'md:col-span-2 lg:col-span-3' }

export function GlanceCard({ patient: p }: { patient: Patient }) {
  const [glance, setGlance] = useState<Glance | null>(null)
  const [restricted, setRestricted] = useState<unknown>(null)
  const [retrying, setRetrying] = useState<Partial<Record<GlanceKey, boolean>>>({})

  useEffect(() => {
    let live = true
    setGlance(null)
    loadGlance(p.id).then(
      (g) => live && setGlance(g),
      (e: unknown) => live && setRestricted(e),
    )
    return () => {
      live = false
    }
  }, [p.id])

  // A restricted chart: the route's sealed card, never part of the chart.
  if (restricted) throw restricted

  function retry(key: GlanceKey) {
    setRetrying((r) => ({ ...r, [key]: true }))
    loadRow(key, p.id).then(
      (data) => setGlance((g) => g && { ...g, [key]: { status: 'ok', data } }),
      (e: unknown) => (isRestricted(e) ? setRestricted(e) : setGlance((g) => g && { ...g, [key]: { status: 'error' } })),
    ).finally(() => setRetrying((r) => ({ ...r, [key]: false })))
  }

  return (
    <section aria-labelledby="glance-title" aria-busy={glance === null}>
      <h2 id="glance-title" className="sr-only">
        At a glance
      </h2>
      <dl className="grid grid-cols-1 gap-[16px] md:grid-cols-2 lg:grid-cols-3">
        {GLANCE_KEYS.map((key) => (
          <div
            key={key}
            data-glance={key}
            className={cn('min-w-0 rounded-[20px] py-[14px] pl-[20px] pr-[16px]', SPAN[key], toneInsetBar(LOOK[key].tone), LOOK[key].fill ?? 'bg-sh-card')}
          >
            <dt className="flex items-center gap-[10px] text-[15px]/[1.3] font-semibold text-sh-text">
              <IconTile icon={LOOK[key].icon} tone={key === 'allergies' ? 'crit' : LOOK[key].tone} size={32} />
              {TAB[key] ? (
                <Link to={recordPath(p, TAB[key]!)} className="rounded-[4px] underline decoration-sh-line-strong underline-offset-[3px] hover:decoration-current">
                  {TITLE[key]}
                </Link>
              ) : (
                TITLE[key]
              )}
            </dt>
            <dd className="mt-[10px] text-[13px]/[1.45] text-sh-text">
              {glance === null ? (
                <span className="flex flex-col gap-[6px]">
                  <Skeleton className="h-[14px] w-4/5" />
                  <Skeleton className="h-[14px] w-3/5" />
                </span>
              ) : glance[key].status === 'error' ? (
                <span className="flex flex-wrap items-center gap-x-[8px] text-sh-text-2">
                  Couldn't load.
                  <button
                    type="button"
                    disabled={retrying[key]}
                    onClick={() => retry(key)}
                    className="inline-flex min-h-[28px] items-center rounded-[6px] px-[2px] font-medium text-sh-text underline decoration-sh-line-strong underline-offset-[3px] hover:decoration-current disabled:opacity-60"
                  >
                    Try again
                  </button>
                </span>
              ) : (
                <RowValue glance={glance} k={key} />
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function ListedLines<T>({ list, line, gap = 'gap-[6px]' }: { list: Listed<T>; line: (item: T) => ReactNode; gap?: string }) {
  if (list.items.length === 0) return <RecordEmpty>{NONE}</RecordEmpty>
  return (
    <ul className={cn('flex flex-col', gap)}>
      {list.items.map((item, i) => (
        <li key={i} className="min-w-0">
          {line(item)}
        </li>
      ))}
      {list.more > 0 && <li className="text-sh-text-2">and {list.more} more</li>}
    </ul>
  )
}

/** "120/80 mmHg" → the number bold, the unit muted; display only. */
function splitUnit(value: string): [string, string] {
  const i = value.indexOf(' ')
  return i < 0 ? [value, ''] : [value.slice(0, i), value.slice(i + 1).trim()]
}

function RowValue({ glance, k }: { glance: Glance; k: GlanceKey }) {
  const row = glance[k]
  if (row.status !== 'ok') return null
  switch (k) {
    case 'problems': {
      const d = glance.problems.status === 'ok' ? glance.problems.data : null
      return (
        d && (
          <ListedLines
            list={d}
            line={(name) => (
              <span className="flex items-baseline gap-[8px]">
                <span className="size-[8px] shrink-0 translate-y-[-1px] rounded-full bg-sh-accent" aria-hidden="true" />
                <span className="line-clamp-2 text-[14px] font-semibold">{name}</span>
              </span>
            )}
          />
        )
      )
    }
    case 'medications': {
      const d = glance.medications.status === 'ok' ? glance.medications.data : null
      return (
        d && (
          <ListedLines
            list={d}
            gap="gap-[10px]"
            line={(m) => (
              <>
                <strong className="block text-[14px] font-semibold text-sh-text [overflow-wrap:anywhere]">{m.name}</strong>
                {m.directions && <span className="mt-[2px] line-clamp-2 block text-sh-text-2">{m.directions}</span>}
              </>
            )}
          />
        )
      )
    }
    case 'allergies': {
      const d = glance.allergies.status === 'ok' ? glance.allergies.data : null
      if (!d) return null
      if (d.kind === 'none-known') return <span className="text-[14px] font-semibold">No known allergies</span>
      if (d.kind === 'not-recorded') return <RecordEmpty>Not recorded</RecordEmpty>
      return (
        <AllergyBlock items={d.items} />
      )
    }
    case 'vitals': {
      const d = glance.vitals.status === 'ok' ? glance.vitals.data : null
      if (!d) return <RecordEmpty>{NONE}</RecordEmpty>
      return (
        <>
          <p className="flex flex-wrap gap-x-[16px] gap-y-[6px] tabular-nums">
            {d.readings.map((r) => {
              const [n, unit] = splitUnit(r.value)
              return (
                <span key={r.label} className="flex flex-col">
                  <span className="text-[13px] text-sh-text-2">{r.label}</span>
                  <span>
                    <span className="text-[18px]/[1.2] font-bold text-sh-text">{n}</span>
                    {unit && <span className="text-[13px] text-sh-text-2"> {unit}</span>}
                  </span>
                </span>
              )
            })}
          </p>
          <p className="mt-[8px] text-[13px] text-sh-text-2">{formatClinicDateTime(d.at)}</p>
        </>
      )
    }
    case 'labs': {
      const d = glance.labs.status === 'ok' ? glance.labs.data : null
      if (!d) return null
      if (d.length === 0) return <RecordEmpty>{NONE}</RecordEmpty>
      return (
        <ul className="flex flex-col gap-[8px]">
          {d.map((l, i) => (
            <li key={i} className="min-w-0 tabular-nums">
              <span className="block truncate">
                <span className="font-semibold">{l.test}</span> <span className="text-[14px] font-bold">{l.value}</span>
                {l.unit && <span className="text-sh-text-2"> {l.unit}</span>}
              </span>
              <span className="block text-[13px] text-sh-text-2">
                <span className={cn('font-semibold', l.flag.startsWith('Critical') ? 'text-sh-crit-fg' : 'text-sh-warn-fg')}>{l.flag}</span>
                <span className="text-sh-text-2"> · {formatDate(l.at)}</span>
              </span>
            </li>
          ))}
        </ul>
      )
    }
    case 'lastVisit': {
      const d = glance.lastVisit.status === 'ok' ? glance.lastVisit.data : null
      if (!d) return <RecordEmpty>{NONE}</RecordEmpty>
      return (
        <>
          <p>
            <span className="text-[14px] font-bold">{formatDate(d.at)}</span>
            {d.type && <span className="text-sh-text-2"> · {d.type}</span>}
          </p>
          {d.clinician && <p className="mt-[2px] text-[13px] text-sh-text-2">{d.clinician}</p>}
        </>
      )
    }
  }
}
