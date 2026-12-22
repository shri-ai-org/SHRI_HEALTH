/**
 * The Stage 2 consultation page (#635; Vimal's mock decisions 7884123226 and 7884905916): one page
 * for the whole visit. A sticky patient bar on top, the patient overview on the left, the visit on
 * the right; each column scrolls on its own and the page itself fits 1440×900 and 1024×768.
 * Behind VITE_FEATURE_CONSULTATION_V2 (VisitWorkspacePage picks it); the rest of the right column
 * (diagnoses, prescriptions, orders, instructions, follow-up, the Before signing bar) follows.
 */
import { Component, Suspense, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { OverviewInsurance, Slot, WrapUpChecklist } from '../../../../src/api/generated/model'
import { clinicNow } from '../../../shri-health/format'
import { readOverview } from '../../../shri-health/overview'
import type { WorkspaceAccess } from '../../../shri-health/visitWorkspace'
import { signAndFinishVisit, startVisit, unavailableReason, useVisitWorkspace, wrapUpVisit } from '../../../shri-health/visitWorkspaceData'
import { nextState, type VisitAction, type VisitState } from '../../../shri-health/visitState'
import { VideoVisitPanel } from '../telehealth/VideoVisitPanel'
import { cardId } from '../../../shri-health/beforeSigning'
import { BeforeSigningBar } from './BeforeSigningBar'
import { FollowUpCard } from './FollowUpCard'
import { OverviewColumn } from './OverviewColumn'
import { PatientBar } from './PatientBar'

export function ConsultationLayout({ encounterId, access, visit }: { encounterId: string; access: WorkspaceAccess; visit: ReactNode }) {
  const ws = useVisitWorkspace(encounterId)
  const navigate = useNavigate()
  const [state, setState] = useState<VisitState>(ws.visitState)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [checklist, setChecklist] = useState<WrapUpChecklist | null>(null)
  const [followUp, setFollowUp] = useState<Slot | undefined>()
  const unavailable = unavailableReason(ws)

  async function onAction(action: VisitAction) {
    setNotice('')
    if (action === 'next') return navigate('/')
    setBusy(true)
    const result =
      action === 'start'
        ? await startVisit(encounterId)
        : action === 'wrap-up'
          ? await wrapUpVisit(encounterId)
          : action === 'sign'
            ? await signAndFinishVisit(encounterId, ws.draftNote?.id, followUp ? { startAt: followUp.startAt } : undefined)
            : { ok: false as const, message: '' }
    setBusy(false)
    if (!result.ok) return setNotice(result.message)
    if (action === 'wrap-up' && result.value && 'checklist' in result.value) setChecklist(result.value.checklist)
    // Sign & finish returns to the schedule (Stage 2); the next patient is highlighted there.
    if (action === 'sign') return navigate('/')
    setState(nextState(state))
  }

  const bar = (insurance?: OverviewInsurance) => (
    <PatientBar
      patient={ws.patient}
      allergies={ws.unavailable.includes('allergies') ? undefined : ws.allergies}
      problems={ws.problems}
      insurance={insurance}
      roomName={ws.roomName}
      state={state}
      waitingSince={ws.waitingSince}
      consultationStartedAt={ws.consultationStartedAt}
      allowed={{ start: access.start, document: access.visit, finish: access.finish }}
      canDraft={false}
      now={clinicNow()}
      busy={busy || Boolean(unavailable)}
      onAction={(a) => void onAction(a)}
      onDraft={() => {}}
    />
  )

  return (
    <div data-consultation="" className="flex w-full flex-col gap-[12px] min-[1024px]:h-[calc(100dvh-24px)] min-[1024px]:min-h-0">
      <WithoutOnFailure fallback={bar()}>
        <Suspense fallback={bar()}>
          <WithInsurance patientId={ws.patient.id} render={bar} />
        </Suspense>
      </WithoutOnFailure>
      {(notice || unavailable) && (
        <div role="status" className="rounded-[14px] bg-sh-warn-bg px-[14px] py-[8px] text-[13px] text-sh-warn-fg">
          {notice || unavailable}
        </div>
      )}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-[12px] min-[1024px]:grid-cols-[360px_minmax(0,1fr)] min-[1440px]:grid-cols-[420px_minmax(0,1fr)]">
        <OverviewColumn patientId={ws.patient.id} />
        <div className="flex min-h-0 flex-col gap-[8px] overflow-y-auto" aria-label="Visit">
          {/* A telehealth visit has its video panel on top of the visit (Stage 4, #720; Vimal, 7368530465). */}
          {ws.telehealth && ws.appointment && (
            <VideoVisitPanel appointmentId={ws.appointment.id} patientFirstName={ws.patient.name.given?.[0] ?? ws.patient.name.family} clinicianName={ws.appointment.provider.displayName} />
          )}
          <div id={cardId('note')} tabIndex={-1} className="outline-none">{visit}</div>
          {/* D136: the clinician books their own visit's follow-up (MD and APP, who may finish). */}
          {access.finish && <FollowUpCard encounterId={encounterId} picked={followUp} onPick={setFollowUp} />}
          {checklist && state === 'wrapping-up' && <BeforeSigningBar checklist={checklist} />}
        </div>
      </div>
    </div>
  )
}

/** The bar's insurance chip comes from the overview read; the bar never waits for it or fails with it. */
function WithInsurance({ patientId, render }: { patientId: string; render: (insurance?: OverviewInsurance) => ReactNode }) {
  const r = readOverview(patientId)
  return <>{render(r.denied ? undefined : r.overview.insurance)}</>
}

class WithoutOnFailure extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}
