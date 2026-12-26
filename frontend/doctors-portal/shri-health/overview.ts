/**
 * The patient overview (#635 Stage 2): the left column of the consultation page, in one call
 * (`GET /patients/{patientId}/overview`, #706). Read through the generated client and the
 * suspense cache; a 403 becomes `denied` so the column can say so instead of failing.
 */
import { ApiError } from '../../src/api/client'
import { getPatientOverview } from '../../src/api/generated/endpoints/patients/patients'
import type { CodeableConcept, OverviewTrend, PatientOverview } from '../../src/api/generated/model'
import { formatDate } from './format'
import { read } from './resource'

export type OverviewRead = { denied: true } | { denied: false; overview: PatientOverview }

async function load(patientId: string): Promise<OverviewRead> {
  try {
    const res = await getPatientOverview(patientId)
    if (res.status !== 200) throw new Error('The patient overview could not be read')
    return { denied: false, overview: res.data }
  } catch (e) {
    if (e instanceof ApiError && e.status === 403) return { denied: true }
    throw e
  }
}

export function readOverview(patientId: string): OverviewRead {
  return read(`overview:${patientId}`, () => load(patientId))
}

export function conceptText(c: CodeableConcept | undefined): string {
  return c?.text ?? c?.codings?.find((x) => x.display)?.display ?? c?.codings?.[0]?.code ?? 'Unnamed'
}

/** One line per card while it is closed; `undefined` for a part in `unavailable`: the role may not read it. */
export interface OverviewLines {
  allergies: string[] | undefined
  problems: string[] | undefined
  medications: string[] | undefined
  visits: string[] | undefined
  results: string[] | undefined
  /** Open care gaps (D127) with their due dates; `undefined` when the role may not read them. */
  careGaps: string[] | undefined
}

/** `current`: the visit being worked on, which is not one of the past visits. */
export function overviewLines(o: PatientOverview, current?: string): OverviewLines {
  const gone = (k: PatientOverview['unavailable'][number]) => o.unavailable.includes(k)
  return {
    allergies: gone('allergies') ? undefined : (o.allergies ?? []).filter((a) => a.verificationStatus !== 'entered-in-error').map((a) => conceptText(a.code)),
    problems: gone('problems') ? undefined : (o.problems ?? []).filter((p) => p.verificationStatus !== 'entered-in-error').map((p) => conceptText(p.code)),
    medications: gone('medications') ? undefined : (o.medications?.active ?? []).map((m) => [conceptText(m.medication), m.dosageText].filter(Boolean).join(' ')),
    visits: gone('visits') ? undefined : (o.visits ?? []).filter((v) => v.id !== current).map((v) => [formatDate(v.startedAt), v.types?.[0] ? conceptText(v.types[0]) : 'Visit'].join(' · ')),
    results: gone('results') ? undefined : (o.results ?? []).map((r) => `${r.title} ${formatDate(r.effectiveAt)}`),
    careGaps: gone('care-gaps') ? undefined : (o.careGaps ?? []).map((g) => (g.nextDueDate ? `${g.title} (${g.status === 'overdue' ? 'overdue since' : 'due'} ${formatDate(g.nextDueDate)})` : g.title)),
  }
}

/** The closed-card summary: the first items, then "+N". */
export function summary(items: string[] | undefined, empty: string, max = 2): string {
  if (items === undefined) return 'Not available for your role'
  if (items.length === 0) return empty
  const head = items.slice(0, max).join(', ')
  return items.length > max ? `${head}, +${items.length - max}` : head
}

/** Latest value of a trend as shown beside its sparkline ("142/88 mmHg"). */
export function latest(t: OverviewTrend): string {
  const p = t.points.at(-1)
  if (!p) return 'No readings'
  return `${p.value}${p.secondValue ? `/${p.secondValue}` : ''} ${p.unit}`.trim()
}

/** LOINC codes where a falling value is the worse direction (eGFR); for the rest a rise is worse. */
const LOWER_IS_WORSE = new Set(['33914-3', '62238-1', '98979-8', '48642-3', '48643-1'])

/** Whether the latest reading moved the bad way since the one before (Vimal 7884905916 point 6). */
export function worsening(t: OverviewTrend): boolean {
  const [a, b] = t.points.slice(-2).map((p) => Number(p.value))
  if (a === undefined || b === undefined || !Number.isFinite(a) || !Number.isFinite(b) || a === b) return false
  return LOWER_IS_WORSE.has(t.code) ? b < a : b > a
}

/** The hover text: each reading with its date, newest first. */
export function trendTitle(t: OverviewTrend): string {
  return [...t.points].reverse().map((p) => `${formatDate(p.effectiveAt)}: ${p.value}${p.secondValue ? `/${p.secondValue}` : ''} ${p.unit}`.trim()).join('\n')
}
