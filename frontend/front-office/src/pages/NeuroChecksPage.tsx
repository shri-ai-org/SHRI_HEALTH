import { Activity, AlertTriangle, RotateCcw } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useLocation } from 'react-router-dom'

import type { NeuroCheckWorklistItem } from '../../../src/api/generated/model'
import {
  dueText,
  intervalText,
  refreshNeuroWorklist,
  serverNowOf,
  STATUS_LABEL,
  STATUS_TONE,
  STEP_LABEL,
  useNeuroWorklist,
  useNeuroWorklistOn,
} from '../../shri-health/neuroWorklist'
import { useMayRecordFlowsheet } from '../../shri-health/strokeFlowsheet'
import { PageHeader } from '../components/layout/PageHeader'
import { PatientsTabs } from '../components/patient/PatientsTabs'
import { AppointmentIllustration } from '../components/ui/illustrations/AppointmentIllustration'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { ResponsiveTable } from '../components/ui/ResponsiveTable'
import { readFlow } from '../flows/flowParams'
import { useFlow } from '../flows/useFlow'
import { useNow } from '../hooks/useNow'
import { formatClock } from '../utils/format'
import { NotFoundPage } from './NotFoundPage'

/**
 * The neuro checks worklist (#635 section B item 3, D140): every open visit at the user's facilities
 * with neuro checks ordered or a recent NIHSS or GCS, overdue first, so the medical assistant and the
 * nurse see whose check is due without opening each chart. It reads again on the flowsheet's and
 * the visit's events, every 30 seconds as the fallback, and when a flowsheet closes; the Flowsheet button opens the same entry as on Outpatients, straight from the
 * visit (a visit under observation has no appointment).
 */
export function NeuroChecksPage() {
  const on = useNeuroWorklistOn()
  const mayRecord = useMayRecordFlowsheet()
  const state = useNeuroWorklist(on)
  const now = useNow(15000)
  const { openFlow } = useFlow()
  const location = useLocation()

  // A flowsheet entry changes the list: read it again when the flow closes.
  const flowOpen = readFlow(location.search) !== null
  const wasOpen = useRef(flowOpen)
  useEffect(() => {
    if (wasOpen.current && !flowOpen) void refreshNeuroWorklist()
    wasOpen.current = flowOpen
  }, [flowOpen])

  if (!on) return <NotFoundPage />

  const list = state.status === 'loading' ? undefined : state.list
  const readAt = state.status === 'ready' ? state.readAt : undefined
  const serverNow = list && readAt ? serverNowOf(list, readAt, now) : now
  const rows = list?.items ?? []
  // A failed read with nothing read before shows only the error: never "No neuro checks to do" beside it.
  const failedEmpty = state.status === 'failed' && rows.length === 0

  return (
    <div>
      <PageHeader
        title="Patients"
        illustration={<AppointmentIllustration className="h-8 w-8" />}
        illustrationTone="info"
        tabs={<PatientsTabs />}
      />
      <div className="mt-4 flex flex-col gap-4 sm:mt-5 sm:gap-5">
        {state.status === 'failed' ? (
          <p role="alert" className="inline-flex flex-wrap items-center gap-2 text-sm text-critical-fg">
            <AlertTriangle className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            {state.message}
            <Button size="sm" variant="secondary" className="min-h-11" onClick={() => void refreshNeuroWorklist()}>
              <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.75} />
              Try again
            </Button>
          </p>
        ) : null}
        {failedEmpty ? null : (
          <Card accentTone="info">
            {state.status === 'loading' ? (
              <p className="p-4 text-sm text-ink-muted">Reading the neuro checks…</p>
            ) : rows.length === 0 ? (
              <EmptyState icon={Activity} title="No neuro checks to do" description="Open visits with neuro checks ordered, or a NIHSS or GCS in the last 12 hours, show here." />
            ) : (
              <ResponsiveTable<NeuroCheckWorklistItem>
                rows={rows}
                rowKey={(r) => r.encounterId}
                rowLabel={(r) => r.patientName}
                caption="Neuro checks"
                columns={[
                  {
                    key: 'patient',
                    header: 'Patient',
                    mobile: 'title',
                    cell: (r) => (
                      <>
                        <span className="block font-semibold text-ink">{r.patientName}</span>
                        <span className="block text-xs text-ink-subtle">{[STEP_LABEL[r.visitStep], r.roomName].filter(Boolean).join(' · ')}</span>
                      </>
                    ),
                  },
                  {
                    key: 'status',
                    header: 'Check',
                    mobile: 'aside',
                    cell: (r) => (
                      <>
                        <Badge tone={STATUS_TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge>
                        <span className="mt-1 block text-xs text-ink-subtle">
                          {[intervalText(r), r.nextDueAt ? `${formatClock(Date.parse(r.nextDueAt))}, ${dueText(r.nextDueAt, serverNow)}` : undefined].filter(Boolean).join(' · ')}
                        </span>
                      </>
                    ),
                  },
                  {
                    key: 'last',
                    header: 'Last check',
                    className: 'whitespace-nowrap text-ink-muted',
                    cell: (r) => (r.lastCheckAt ? formatClock(Date.parse(r.lastCheckAt)) : 'None yet'),
                  },
                  {
                    key: 'scores',
                    header: 'Latest scores',
                    className: 'text-ink-muted',
                    cell: (r) =>
                      [r.lastNihss ? `NIHSS ${r.lastNihss.total}` : undefined, r.lastGcs ? `GCS ${r.lastGcs.total}` : undefined].filter(Boolean).join(' · ') || '—',
                  },
                  {
                    key: 'attention',
                    header: 'Needs attention',
                    cell: (r) => (
                      <span className="flex flex-wrap gap-1">
                        {r.openWarnings > 0 ? <Badge tone="critical">{r.openWarnings === 1 ? '1 warning' : `${r.openWarnings} warnings`}</Badge> : null}
                        {r.pendingVerification > 0 ? <Badge tone="warning">{r.pendingVerification === 1 ? '1 to verify' : `${r.pendingVerification} to verify`}</Badge> : null}
                      </span>
                    ),
                  },
                  ...(mayRecord
                    ? [
                        {
                          key: 'actions',
                          header: <span className="sr-only">Actions</span>,
                          label: 'Actions',
                          mobile: 'actions' as const,
                          cell: (r: NeuroCheckWorklistItem) => (
                            <Button size="sm" variant="secondary" onClick={() => openFlow('stroke-flowsheet', { encounter: r.encounterId })}>
                              <Activity className="h-3.5 w-3.5" strokeWidth={1.75} />
                              Flowsheet
                            </Button>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
            )}
          </Card>
        )}
        {state.status === 'ready' ? <p className="text-xs text-ink-subtle">Updated {formatClock(state.readAt)}.</p> : null}
      </div>
    </div>
  )
}
