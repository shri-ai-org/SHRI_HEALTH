// W5 (#635): results over time, from `getResultsComparison` — the server's ready-made grid (groups,
// one row per analyte or imaging study type, one column per collection day in the facility's
// zone, newest first). Behind VITE_FEATURE_RESULTS_COMPARISON (off by default). Nothing is
// computed here but the merge of earlier pages: units are never converted (D69), flags are the
// lab's own.

import { ApiError } from '../../src/api/client'
import { getResultsComparison } from '../../src/api/generated/endpoints/orders/orders'
import type { ResultCell, ResultColumn, ResultGroup, ResultGroupKind, ResultsComparison } from '../../src/api/generated/model'
import { forget, read } from './resource'
import { FLAG, unitText } from './results'

/** Columns per page: about two screens of dates. */
const COLUMNS = 8

/** The comparison is off unless the build sets VITE_FEATURE_RESULTS_COMPARISON=on. */
export function resultsComparisonOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_RESULTS_COMPARISON === 'on'
}

export type ComparisonRead = { denied: true } | { denied: false; grid: ResultsComparison }

const key = (patientId: string, before?: string) => `results-comparison:${patientId}:${before ?? ''}`

/** One page of the grid: the newest dates, or those before `before` (suspends until read). */
export function useResultsComparison(patientId: string, before?: string): ComparisonRead {
  return read(key(patientId, before), async (): Promise<ComparisonRead> => {
    try {
      const res = await getResultsComparison(patientId, { columns: COLUMNS, ...(before ? { before } : {}) })
      if (res.status !== 200) throw new Error('The results could not be read')
      return { denied: false, grid: res.data as ResultsComparison }
    } catch (e) {
      if (e instanceof ApiError && e.status === 403 && e.code === 'permission-denied') return { denied: true }
      throw e
    }
  })
}

export function refreshResultsComparison(patientId: string, before?: string): void {
  forget(key(patientId, before))
}

/** Two pages as one grid: the earlier page's columns after, rows matched by group and code. The server
 *  numbers columns per page (page 2 starts at c1 again), so columns and cells are keyed by their day
 *  here, a day repeated by offset paging is kept once, and each cell's unit mark is recomputed against
 *  the merged row's unit. */
export function mergeComparison(a: ResultsComparison, b: ResultsComparison): ResultsComparison {
  const dayKey = (page: ResultsComparison) => {
    const days = new Map(page.columns.map((c) => [c.key, `d:${String(c.collectedOn)}`]))
    return (cell: ResultCell): ResultCell => ({ ...cell, columnKey: days.get(cell.columnKey) ?? cell.columnKey })
  }
  const ka = dayKey(a)
  const kb = dayKey(b)
  const groups: ResultGroup[] = a.groups.map((g) => ({ ...g, rows: g.rows.map((r) => ({ ...r, cells: r.cells.map(ka) })) }))
  for (const g of b.groups) {
    let into = groups.find((x) => x.group === g.group)
    if (!into) groups.push((into = { ...g, rows: [] }))
    for (const r of g.rows) {
      const cells = r.cells.map(kb)
      const same = into.rows.find((x) => x.code.system === r.code.system && x.code.code === r.code.code)
      if (!same) into.rows.push({ ...r, cells })
      else same.cells.push(...cells.filter((c) => !same.cells.some((x) => x.columnKey === c.columnKey)))
    }
  }
  for (const g of groups)
    for (const r of g.rows)
      r.cells = r.cells.map((c) => (c.value?.unit && r.unit ? { ...c, unitDiffers: c.value.unit !== r.unit } : c))
  const columns: ResultColumn[] = []
  for (const c of [...a.columns, ...b.columns]) {
    const key = `d:${String(c.collectedOn)}`
    if (!columns.some((x) => x.key === key)) columns.push({ ...c, key })
  }
  return { ...b, columns, groups }
}

export const GROUP_LABELS: Record<ResultGroupKind, string> = {
  hematology: 'Hematology',
  chemistry: 'Chemistry',
  'other-lab': 'Other lab',
  imaging: 'Imaging',
}

/** The day of a column (a date without a time, so no zone shift). */
export function columnDay(collectedOn: string): Date {
  const [y, m, d] = collectedOn.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export type CellTone = 'crit' | 'warn' | undefined

/** What a cell shows: the value (its unit only when it differs from the row's), the lab's flag as its
 * short code (L, H, LL, HH, A) with the word for screen readers, and the tone. */
export function cellText(c: ResultCell): { value: string; code?: string; flag?: string; tone: CellTone } {
  const value = c.value ? `${c.value.value}${c.unitDiffers ? ` ${unitText(c.value.unit)}` : ''}` : (c.valueText ?? c.impression ?? '')
  const i = c.interpretation
  const tone: CellTone = i === 'HH' || i === 'LL' ? 'crit' : i && i !== 'N' ? 'warn' : undefined
  const flagged = i && i !== 'N' ? i : undefined
  return { value, code: flagged, flag: flagged ? FLAG[flagged] : undefined, tone }
}
