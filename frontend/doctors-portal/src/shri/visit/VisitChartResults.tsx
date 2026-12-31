/**
 * W17 (#635), wiring B2a: the chart column's test results in the visit workspace. Each lab report is
 * a row; pressing it opens the full report in the side panel, beside the visit, without leaving it
 * (Vimal's spec, 7691606971). Read only, from shri-health/results.ts; every time is the clinic's.
 * W5: "Compare over time" opens the results grid there too (VITE_FEATURE_RESULTS_COMPARISON).
 */

import { FlaskConical, Table2 } from 'lucide-react'

import type { Patient } from '@/data/kit'

import { formatClinicDateTime } from '../../../shri-health/format'
import { usePatientLabResults } from '../../../shri-health/results'
import { resultsComparisonOn } from '../../../shri-health/resultsComparison'
import { LabReportCard } from '../record/ApiResults'
import { EmptyState } from '../ui/EmptyState'
import { Icon, Pill } from '../ui/primitives'

import { ResultsComparison } from './ResultsComparison'
import { useSidePanel } from './SidePanel'

export function VisitChartResults({ patient, onOpened }: { patient: Patient; onOpened?: () => void }) {
  const labs = usePatientLabResults(patient.id)
  const panel = useSidePanel()
  if (labs.denied) return <p className="text-[13px] text-sh-text-2">Your role can’t read test results.</p>
  // Without the comparison switch an empty list is just the empty state; with it the button stays, since
  // the grid also holds imaging reports.
  if (labs.items.length === 0 && !resultsComparisonOn()) return <EmptyState compact icon={FlaskConical} why="No test results on file yet." />
  return (
    <section aria-label="Test results" className="flex flex-col gap-[8px]">
      <div className="flex items-center justify-between gap-[8px]">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">Test results</h3>
        {resultsComparisonOn() && (
          <Pill
            size="sm"
            variant="inner"
            icon={Table2}
            className="max-[1023px]:min-h-[44px]"
            onClick={() => {
              panel.open({ title: 'Results over time', content: <ResultsComparison patientId={patient.id} /> })
              onOpened?.()
            }}
          >
            Compare over time
          </Pill>
        )}
      </div>
      {labs.items.length === 0 && <EmptyState compact icon={FlaskConical} why="No test results on file yet." />}
      <ul className="flex flex-col gap-[8px]">
        {labs.items.map((r) => {
          const outside = r.analytes.filter((a) => a.outside).length
          const at = r.collectedAt ?? r.issuedAt
          return (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => {
                  panel.open({ title: r.name, content: <LabReportCard patientId={patient.id} report={r} /> })
                  onOpened?.()
                }}
                className="flex min-h-[44px] w-full flex-col gap-[2px] rounded-[14px] bg-sh-inner px-[12px] py-[8px] text-left hover:bg-sh-hover"
              >
                <span className="flex w-full items-center justify-between gap-[8px]">
                  <span className="min-w-0 truncate text-[14px] font-semibold text-sh-text">{r.name}</span>
                  {outside > 0 && (
                    <span className="inline-flex shrink-0 items-center gap-[4px] text-[12px] font-semibold text-sh-warn-fg">
                      <Icon icon={FlaskConical} size={13} />
                      {outside} outside range
                    </span>
                  )}
                </span>
                <span className="text-[12px] tabular-nums text-sh-text-2">{at ? formatClinicDateTime(at) : 'date not recorded'}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
