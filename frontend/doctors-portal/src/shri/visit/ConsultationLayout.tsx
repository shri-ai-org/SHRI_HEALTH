/**
 * The Stage 2 consultation page (#635; Vimal's mock decisions 7884123226 and 7884905916): one page
 * for the whole visit. A sticky patient bar on top, the patient overview on the left, the visit on
 * the right; each column scrolls on its own and the page itself fits 1440×900 and 1024×768.
 * Behind VITE_FEATURE_CONSULTATION_V2 (VisitWorkspacePage picks it); the rest of the right column
 * (diagnoses, prescriptions, orders, instructions, follow-up, the Before signing bar) follows.
 */
import { Component, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { OverviewInsurance, Slot, WrapUpChecklist } from '../../../../src/api/generated/model'
import { clinicNow, formatTime } from '../../../shri-health/format'
import { readOverview } from '../../../shri-health/overview'
import type { WorkspaceAccess } from '../../../shri-health/visitWorkspace'
import { signAndFinishVisit, startVisit, unavailableReason, useVisitWorkspace, wrapUpVisit } from '../../../shri-health/visitWorkspaceData'
import { nextState, type VisitAction, type VisitState } from '../../../shri-health/visitState'
import { CALL_OPEN, inLiveCall } from '../telehealth/liveCall'
import { VideoVisitPanel } from '../telehealth/VideoVisitPanel'
import { cardId } from '../../../shri-health/beforeSigning'
import { ambientNext, hearsNotice, recordConsent, type AmbientPhase } from '../../../shri-health/ambientDraft'
import { useClinical } from '../../../shri-health/clinical'
import { useVoiceEngine } from '../logic/voiceEngine'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { BeforeSigningBar } from './BeforeSigningBar'
import { DiagnosesCard } from './DiagnosesCard'
import { OrdersCard, PrescriptionsCard } from './DraftCards'
import { FollowUpCard } from './FollowUpCard'
import { OverviewColumn } from './OverviewColumn'
import { PatientBar } from './PatientBar'
import { ProcedureCard } from './ProcedureCard'
import { TherapyPlanCard } from './TherapyPlanCard'
import { hasUnsavedNote } from './VisitNote'
import { procedureNoteOn } from '../../../shri-health/procedureNote'
import { therapyPlanOn } from '../../../shri-health/therapyPlans'
import { nurseCommOn } from '../../../shri-health/nurseCommunications'
import { NurseInstructionsCard } from '../orders/NurseInstructionsCard'

export function ConsultationLayout({ encounterId, access, visit }: { encounterId: string; access: WorkspaceAccess; visit: ReactNode | ((signed: boolean) => ReactNode) }) {
  const ws = useVisitWorkspace(encounterId)
  const navigate = useNavigate()
  const [state, setState] = useState<VisitState>(ws.visitState)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [checklist, setChecklist] = useState<WrapUpChecklist | null>(null)
  const [followUp, setFollowUp] = useState<Slot | undefined>()
  // Draft with AI (behind VITE_FEATURE_AMBIENT_DRAFT, off): the one-tap consent is saved first, then
  // the voice engine listens (our speech service when one is set up, the browser's recognition
  // otherwise; Vimal 7908932154, option a: no audio is stored), and
  // Stop sends the text to the note-draft service in ambient mode with the consent's id. The
  // Recording chip shows only while the recogniser is really recording.
  const ambientOn = import.meta.env.VITE_FEATURE_AMBIENT_DRAFT === 'on'
  const [ambient, setAmbient] = useState<AmbientPhase>('off')
  const [consentSaving, setConsentSaving] = useState(false)
  const [consentId, setConsentId] = useState<string | null>(null)
  const listen = useVoiceEngine({ arbiterId: `ambient:${encounterId}` })
  const heard = useRef('')
  heard.current = [listen.settled, listen.interim].filter(Boolean).join(' ').trim()
  const capturing = listen.phase === 'recording'
  // The recogniser can end on its own (the tab went to the background, another mic took over, the
  // 15-minute cap). What it heard is kept, so the visit shows Paused with Resume and Stop; starting
  // again from Draft with AI would have thrown those words away.
  useEffect(() => {
    if (listen.phase === 'review') setAmbient((a) => (a === 'listening' ? ambientNext(a, 'pause') : a))
  }, [listen.phase])
  async function agree() {
    setConsentSaving(true)
    const r = await recordConsent(encounterId)
    setConsentSaving(false)
    if (!r.ok) return setNotice(r.message)
    setConsentId(r.consent.id)
    setAmbient(ambientNext('asking-consent', 'consented'))
    setNotice(`Recording consent saved at ${formatTime(r.consent.agreedAt)}.`)
    listen.start()
  }
  async function stopAndDraft() {
    listen.stop()
    setAmbient((a) => ambientNext(a, 'stop'))
    const text = heard.current
    if (!text || !consentId) return setNotice('Nothing was heard, so no draft was made.')
    setNotice('Drafting the note from the visit…')
    try {
      await useClinical.getState().draftWithAi(encounterId, text, { ambient: { recordingConsentId: consentId } })
      setNotice('The AI draft is in the note. Review and edit it before you sign.')
    } catch (error) {
      setNotice(error instanceof Error && error.message ? error.message : 'The draft could not be made. The note is unchanged.')
    }
  }
  const unavailable = unavailableReason(ws)
  /** Why it isn't listening; this page has Resume, not a mic button. */
  const listenNotice = ambient === 'off' ? null : (listen.supportNotice ?? listen.notice)?.replace('press the mic to continue', 'press Resume to continue')

  /** Draft with AI: the visit's standing consent (#750) starts listening at once; without one, ask. */
  function draft() {
    const standing = ws.recordingConsent && !ws.recordingConsent.withdrawnAt ? ws.recordingConsent : undefined
    if (!standing) return setAmbient((a) => ambientNext(a, 'open'))
    setNotice('')
    setConsentId(standing.id)
    setAmbient('listening')
    listen.start()
  }

  /** The note's typed text is saved before the visit is wrapped up or signed; false if it wasn't. */
  async function noteSaved() {
    useClinical.getState().saveDraft(encounterId, 'auto')
    await useClinical.getState().server[encounterId]?.queue
    return !hasUnsavedNote(encounterId)
  }

  /** Before signing, read again after the visit's prescriptions changed on this page. */
  async function refreshChecklist() {
    if (state !== 'wrapping-up' || !checklist) return
    const r = await wrapUpVisit(encounterId)
    if (r.ok && r.value) setChecklist(r.value.checklist)
  }

  async function onAction(action: VisitAction) {
    setNotice('')
    if (action === 'next') return inLiveCall() ? setNotice(CALL_OPEN) : navigate('/')
    // The microphone never outlasts the consultation: Recording and Stop show only during it. Words
    // already heard are not thrown away: the visit stays until Stop has drafted them.
    if ((action === 'wrap-up' || action === 'sign') && (ambient === 'listening' || ambient === 'paused')) {
      listen.stop()
      if (heard.current) {
        setAmbient('paused')
        return setNotice(`The microphone is off. Press Stop to draft the note from what was heard, then ${action === 'sign' ? 'sign' : 'wrap up'}.`)
      }
      setAmbient('off')
    }
    setBusy(true)
    if ((action === 'wrap-up' || action === 'sign') && !(await noteSaved())) {
      setBusy(false)
      return setNotice('Your latest note text could not be saved, so nothing changed. Try again.')
    }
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
    // In a live call the page stays: the patient is still there.
    if (action === 'sign' && !inLiveCall()) return navigate('/')
    if (action === 'sign') setNotice('The visit is signed. The video call is still open: end it when you’re done.')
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
      canDraft={ambientOn && access.finish}
      ambient={capturing || ambient === 'paused' ? ambient : 'off'}
      onPause={() => { listen.stop(); setAmbient((a) => ambientNext(a, 'pause')) }}
      onResume={() => { listen.start({ resume: true }); setAmbient((a) => ambientNext(a, 'resume')) }}
      onStop={() => void stopAndDraft()}
      now={clinicNow()}
      busy={busy || Boolean(unavailable)}
      onAction={(a) => void onAction(a)}
      onDraft={draft}
    />
  )

  return (
    <div data-consultation="" className="flex w-full flex-col gap-[12px] min-[1024px]:h-[calc(100dvh-24px)] min-[1024px]:min-h-0">
      <WithoutOnFailure fallback={bar()}>
        <Suspense fallback={bar()}>
          <WithInsurance patientId={ws.patient.id} render={bar} />
        </Suspense>
      </WithoutOnFailure>
      <ConfirmDialog
        open={ambient === 'asking-consent'}
        title="Patient agreed to recording?"
        consequence={`Ask the patient first. Draft with AI listens to the visit to draft the note; in California everyone in the conversation must agree before anything is recorded. ${hearsNotice(Boolean(ws.telehealth))} Your answer is saved with the time and your name.`}
        confirmLabel="Patient agreed to recording"
        confirmDisabled={consentSaving}
        onConfirm={() => void agree()}
        onCancel={() => setAmbient((a) => ambientNext(a, 'cancel'))}
      />
      {(notice || unavailable || listenNotice) && (
        <div role="status" className="rounded-[14px] bg-sh-warn-bg px-[14px] py-[8px] text-[13px] text-sh-warn-fg">
          {notice || unavailable}
          {listenNotice ? ` ${listenNotice}` : ''}
        </div>
      )}
      {capturing && ambient === 'listening' && (
        <p className="px-[14px] text-[13px] text-sh-text-2">{hearsNotice(Boolean(ws.telehealth))}</p>
      )}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-[12px] min-[1024px]:grid-cols-[360px_minmax(0,1fr)] min-[1440px]:grid-cols-[420px_minmax(0,1fr)]">
        <OverviewColumn patientId={ws.patient.id} openEncounterId={encounterId} />
        {/* Cards keep their full height and the column scrolls: Card is min-h-0, so without shrink-0 a
            card squeezed to its header and the next card drew over it (Vimal's audit, 8017699378). */}
        <div className="flex min-h-0 flex-col gap-[8px] overflow-y-auto [&>*]:shrink-0" aria-label="Visit">
          {/* A telehealth visit has its video panel on top of the visit (Stage 4, #720; Vimal, 7368530465). */}
          {ws.telehealth && ws.appointment && (
            <VideoVisitPanel appointmentId={ws.appointment.id} patientId={ws.patient.id} patientFirstName={ws.patient.name.given?.[0] ?? ws.patient.name.family} clinicianName={ws.appointment.provider.displayName} />
          )}
          <div id={cardId('note')} tabIndex={-1} className="outline-none">{typeof visit === 'function' ? visit(state === 'done') : visit}</div>
          {access.visit && <DiagnosesCard encounterId={encounterId} readOnly={state === 'done'} />}
          {access.visit && <PrescriptionsCard encounterId={encounterId} readOnly={state === 'done'} onChanged={() => void refreshChecklist()} />}
          {access.visit && <OrdersCard patientId={ws.patient.id} encounterId={encounterId} readOnly={state === 'done'} />}
          {/* #635 W3 on the visit page too, not only on the Orders screen (Vimal's audit, 8017699378; VITE_FEATURE_NURSE_COMMUNICATION). */}
          {access.visit && nurseCommOn() && <NurseInstructionsCard patientId={ws.patient.id} encounterId={encounterId} />}
          {/* #635 W9: consent signed on screen, then the procedure note (MD and APP; VITE_FEATURE_PROCEDURE_NOTE). */}
          {procedureNoteOn() && access.finish && <ProcedureCard encounterId={encounterId} patientId={ws.patient.id} canAdd={state !== 'done'} />}
          {/* #635 W10: the patient's therapy plans; MD and APP add one to this visit (VITE_FEATURE_THERAPY_PLAN). */}
          {therapyPlanOn() && access.visit && <TherapyPlanCard patientId={ws.patient.id} encounterId={encounterId} canAdd={state !== 'done'} />}
          {/* D136: the clinician books their own visit's follow-up (MD and APP, who may finish). */}
          {access.finish && <FollowUpCard encounterId={encounterId} picked={followUp} onPick={setFollowUp} readOnly={state === 'done'} />}
          {checklist && state === 'wrapping-up' && <BeforeSigningBar checklist={checklist} busy={busy || Boolean(unavailable)} onSign={access.finish ? () => void onAction('sign') : undefined} />}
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
