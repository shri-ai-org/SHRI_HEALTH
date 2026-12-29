/**
 * SHRI_HEALTH: "At a glance" — the tiles on the record overview (S-06-11) with the API (item 4
 * of the demo plan, #85). Four tiles, each from a read the record already uses (logic/glance.ts),
 * read together under one skeleton: the active problems, the current medications, the allergies and
 * the last visit; vitals and test results have their own cards above. A row whose read fails
 * says so and retries alone; the others stay. A restricted chart goes to the route's sealed card.
 * Each row's title opens its tab, where the record has one (Condition, Prescriptions,
 * Appointments); allergies have no tab of their own. Every time is the clinic's (D40).
 */

import { CalendarCheck, Pill, Stethoscope, TriangleAlert, type LucideIcon } from 'lucide-react'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { Patient } from '@/data/kit'

import { formatDate } from '../../../shri-health/format'
import { cn } from '../lib/cn'
import { GLANCE_KEYS, isRestricted, loadGlance, loadRow, type Glance, type GlanceKey, type Listed } from '../logic/glance'
import { recordPath, type RecordSection } from '../logic/record'
import { Skeleton } from '../ui/primitives'
import { AllergyBlock, IconTile, RecordEmpty, toneInsetBar, type RecordTone } from './recordUi'

const TITLE: Record<GlanceKey, string> = {
  problems: 'Active problems',
  medications: 'Current medications',
  allergies: 'Allergies',
  lastVisit: 'Last visit',
}
/** The tab each row opens; allergies have none. */
const TAB: Partial<Record<GlanceKey, RecordSection>> = { problems: 'condition', medications: 'prescriptions', lastVisit: 'appointments' }

const NONE = 'None recorded'

/** Each tile's look: a 4px bar and a tinted icon tile (recordUi). Colour means something: crit for
 *  allergies (on the critical fill, the block the eye finds first), the accent for the rest. */
const LOOK: Record<GlanceKey, { icon: LucideIcon; tone: RecordTone; fill?: string }> = {
  problems: { icon: Stethoscope, tone: 'accent' },
  medications: { icon: Pill, tone: 'accent' },
  allergies: { icon: TriangleAlert, tone: 'crit', fill: 'bg-sh-crit-bg' },
  lastVisit: { icon: CalendarCheck, tone: 'accent' },
}

/** The four reads together under one skeleton, with a retry per row. A restricted chart throws to the
 *  route's sealed card. Shared by every tile group on the Overview, so the chart is read once. */
export function useGlance(patientId: string) {
  const [glance, setGlance] = useState<Glance | null>(null)
  const [restricted, setRestricted] = useState<unknown>(null)
  const [retrying, setRetrying] = useState<Partial<Record<GlanceKey, boolean>>>({})

  useEffect(() => {
    let live = true
    setGlance(null)
    loadGlance(patientId).then(
      (g) => live && setGlance(g),
      (e: unknown) => live && setRestricted(e),
    )
    return () => {
      live = false
    }
  }, [patientId])

  // A restricted chart: the route's sealed card, never part of the chart.
  if (restricted) throw restricted

  function retry(key: GlanceKey) {
    setRetrying((r) => ({ ...r, [key]: true }))
    loadRow(key, patientId).then(
      (data) => setGlance((g) => g && { ...g, [key]: { status: 'ok', data } }),
      (e: unknown) => (isRestricted(e) ? setRestricted(e) : setGlance((g) => g && { ...g, [key]: { status: 'error' } })),
    ).finally(() => setRetrying((r) => ({ ...r, [key]: false })))
  }

  return { glance, retrying, retry }
}

export type GlanceState = ReturnType<typeof useGlance>

/** All four tiles in one row, or (Overview, Minalini 29 Dec) only `keys`, from a `state` read once by the page,
 *  so each tile can sit in its own place on the page; `className` places the group. */
export function GlanceCard({ patient: p, keys, state, className }: { patient: Patient; keys?: GlanceKey[]; state?: GlanceState; className?: string }) {
  return state ? <GlanceTiles patient={p} keys={keys ?? GLANCE_KEYS} state={state} className={className} /> : <OwnGlance patient={p} keys={keys} className={className} />
}

function OwnGlance({ patient: p, keys, className }: { patient: Patient; keys?: GlanceKey[]; className?: string }) {
  const state = useGlance(p.id)
  return <GlanceTiles patient={p} keys={keys ?? GLANCE_KEYS} state={state} className={className} />
}

function GlanceTiles({ patient: p, keys, state, className }: { patient: Patient; keys: GlanceKey[]; state: GlanceState; className?: string }) {
  const { glance, retrying, retry } = state
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} aria-busy={glance === null} className={className}>
      <h2 id={titleId} className="sr-only">
        {keys.length === GLANCE_KEYS.length ? 'At a glance' : keys.map((k) => TITLE[k]).join(' and ')}
      </h2>
      <dl className={keys.length === GLANCE_KEYS.length ? 'grid grid-cols-1 gap-[16px] md:grid-cols-2 xl:grid-cols-4' : 'grid h-full auto-rows-fr gap-[16px]'}>
        {keys.map((key) => {
          // Red only for an allergy on file, never for "No known allergies" or a list nobody filled in.
          const calm = key === 'allergies' && glance?.allergies.status === 'ok' && glance.allergies.data.kind !== 'listed'
          const tone = calm ? 'accent' : LOOK[key].tone
          return (
          <div
            key={key}
            data-glance={key}
            className={cn('min-w-0 rounded-[20px] py-[14px] pl-[20px] pr-[16px]', toneInsetBar(tone), (calm ? undefined : LOOK[key].fill) ?? 'bg-sh-card')}
          >
            <dt className="flex items-center gap-[10px] text-[15px]/[1.3] font-semibold text-sh-text">
              <IconTile icon={LOOK[key].icon} tone={key === 'allergies' && !calm ? 'crit' : tone} size={32} />
              {TAB[key] ? (
                <Link to={recordPath(p, TAB[key]!)} className="rounded-[4px] underline decoration-sh-line-strong underline-offset-[3px] hover:decoration-current max-[1023px]:inline-flex max-[1023px]:min-h-[44px] max-[1023px]:items-center">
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
          )
        })}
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
