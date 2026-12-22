/**
 * W5 (#635): results over time, opened from the visit's test results into the side panel, behind
 * VITE_FEATURE_RESULTS_COMPARISON. The server's grid as it is: one row per analyte or imaging study
 * type, one column per collection day (newest first), the lab's flags, units never converted
 * (D69). One tap filters a group; "Earlier dates" reads the next page and keeps the grid on screen.
 */

import { ChevronsLeft, FlaskConical, RotateCcw } from 'lucide-react'
import { Component, Suspense, useState, useTransition, type ReactNode } from 'react'

import { ApiError } from '../../../../src/api/client'
import type { ResultGroupKind, ResultsComparison as Grid } from '../../../../src/api/generated/model'
import { formatDate } from '../../../shri-health/format'
import { rangeText, unitText } from '../../../shri-health/results'
import {
  cellText,
  columnDay,
  GROUP_LABELS,
  mergeComparison,
  refreshResultsComparison,
  useResultsComparison,
  type ComparisonRead,
} from '../../../shri-health/resultsComparison'
import { EmptyState } from '../ui/EmptyState'
import { Pill } from '../ui/primitives'

const TAP = 'max-[1023px]:min-h-[44px]'
const TONE = { crit: 'text-sh-crit-fg', warn: 'text-sh-warn-fg' } as const

export function ResultsComparison({ patientId }: { patientId: string }) {
  return (
    <Boundary patientId={patientId}>
      <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading results over time…</p>}>
        <Pages patientId={patientId} />
      </Suspense>
    </Boundary>
  )
}

function Pages({ patientId }: { patientId: string }) {
  const [befores, setBefores] = useState<(string | undefined)[]>([undefined])
  const [loading, startTransition] = useTransition()
  const [group, setGroup] = useState<ResultGroupKind | undefined>()
  const reads: ComparisonRead[] = befores.map((b) => useResultsComparison(patientId, b))
  if (reads[0].denied) return <p className="text-[13px] text-sh-text-2">Your role can’t read test results.</p>
  const grids = reads.flatMap((r) => (r.denied ? [] : [r.grid]))
  const grid = grids.reduce((a: Grid, b) => mergeComparison(a, b))
  const next = grids[grids.length - 1].nextColumns
  if (grid.columns.length === 0) return <EmptyState compact icon={FlaskConical} why="No final results to compare yet." />

  const present = grid.groups.filter((g) => g.rows.length > 0)
  const shown = present.filter((g) => !group || g.group === group)
  return (
    <div className="flex flex-col gap-[12px]">
      {present.length > 1 && (
        <div role="group" aria-label="Show a group" className="flex flex-wrap gap-[6px]">
          <Pill size="sm" variant={group ? 'inner' : 'primary'} aria-pressed={!group} className={TAP} onClick={() => setGroup(undefined)}>
            All groups
          </Pill>
          {present.map((g) => (
            <Pill key={g.group} size="sm" variant={group === g.group ? 'primary' : 'inner'} aria-pressed={group === g.group} className={TAP} onClick={() => setGroup(group === g.group ? undefined : g.group)}>
              {GROUP_LABELS[g.group] ?? g.label}
            </Pill>
          ))}
        </div>
      )}
      <div role="region" aria-label="Results over time" tabIndex={0} className="relative overflow-x-auto rounded-[14px] bg-sh-inner outline-offset-2">
        <table className="border-separate border-spacing-0 text-[13px] text-sh-text">
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-[1] w-[120px] min-w-[120px] bg-sh-inner px-[10px] py-[8px] text-left text-[12px] font-semibold text-sh-text-2">
                Test
              </th>
              {grid.columns.map((c) => (
                <th key={c.key} scope="col" className="whitespace-nowrap px-[10px] py-[8px] text-right text-[12px] font-semibold tabular-nums text-sh-text-2">
                  <DateHead day={columnDay(c.collectedOn)} />
                </th>
              ))}
            </tr>
          </thead>
          {shown.map((g) => (
            <tbody key={g.group}>
              <tr>
                <th scope="colgroup" colSpan={grid.columns.length + 1} className="sticky left-0 bg-sh-inner px-[10px] pb-[4px] pt-[12px] text-left text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">
                  {GROUP_LABELS[g.group] ?? g.label}
                </th>
              </tr>
              {g.rows.map((r) => {
                const range = rangeText(r.referenceRange)
                const unit = r.unit ? unitText(r.unit) : ''
                return (
                  <tr key={`${r.code.system}|${r.code.code}`}>
                    <th scope="row" className="sticky left-0 z-[1] w-[120px] min-w-[120px] border-t border-sh-line bg-sh-inner px-[10px] py-[8px] text-left align-top font-normal">
                      <span className="block font-semibold">{r.code.display ?? r.code.code}</span>
                      {(range || unit) && <span className="block text-[12px] text-sh-text-2">{range || unit}</span>}
                    </th>
                    {grid.columns.map((c) => {
                      const cell = r.cells.find((x) => x.columnKey === c.key)
                      if (!cell) return <td key={c.key} className="border-t border-sh-line px-[10px] py-[8px] text-right text-sh-text-3"><span aria-label="No result">–</span></td>
                      const t = cellText(cell)
                      const imaging = g.group === 'imaging'
                      return (
                        <td key={c.key} className={`border-t border-sh-line px-[10px] py-[8px] align-top ${imaging ? 'min-w-[140px] text-left' : 'whitespace-nowrap text-right tabular-nums'}`}>
                          <span className={`block ${imaging ? 'line-clamp-3' : 'font-semibold'} ${t.tone ? TONE[t.tone] : ''}`} title={imaging ? t.value : t.flag}>
                            {t.value}
                            {t.code && (
                              <>
                                {' '}
                                <span aria-hidden="true">{t.code}</span>
                                <span className="sr-only">{t.flag}</span>
                              </>
                            )}
                          </span>
                          {cell.unitDiffers && <span className="block text-[12px] text-sh-text-2">other unit</span>}
                          {(cell.status === 'corrected' || cell.status === 'amended') && <span className="block text-[12px] text-sh-text-2">{cell.status}</span>}
                          {!!cell.moreOnDay && <span className="block text-[12px] text-sh-text-2">+{cell.moreOnDay} more</span>}
                          {imaging && !!cell.imageCount && <span className="block text-[12px] text-sh-text-2">{cell.imageCount === 1 ? '1 image' : `${cell.imageCount} images`}</span>}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          ))}
        </table>
      </div>
      {next && (
        <Pill size="sm" variant="control" icon={ChevronsLeft} className={`self-start ${TAP}`} disabled={loading} onClick={() => startTransition(() => setBefores((b) => [...b, next]))}>
          {loading ? 'Reading earlier dates…' : 'Earlier dates'}
        </Pill>
      )}
    </div>
  )
}

/** "Dec 20" over "2026": a narrow column. */
function DateHead({ day }: { day: Date }) {
  const [md, y] = formatDate(day).split(', ')
  return (
    <>
      <span className="block">{md}</span>
      {y && <span className="block font-normal text-sh-text-2">{y}</span>}
    </>
  )
}

/** A read that failed: a 403 says so; anything else offers Try again. */
class Boundary extends Component<{ patientId: string; children: ReactNode }, { error: unknown }> {
  state: { error: unknown } = { error: null }
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const forbidden = error instanceof ApiError && error.status === 403
    return (
      <div role="alert" className="flex flex-col items-start gap-[8px] text-[13px] text-sh-text">
        <p>{forbidden ? 'You don’t have access to this patient’s results.' : 'The results could not be loaded.'}</p>
        {!forbidden && (
          <Pill size="sm" variant="control" icon={RotateCcw} className={TAP} onClick={() => { refreshResultsComparison(this.props.patientId); this.setState({ error: null }) }}>
            Try again
          </Pill>
        )}
      </div>
    )
  }
}
