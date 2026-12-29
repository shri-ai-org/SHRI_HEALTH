/**
 * The visit page (#635; redesigned with Vimal, 29 Dec): one page for the whole visit, top to bottom,
 * and only the page scrolls. A sticky patient bar with jump links, the video call, the summary on four
 * cards, the scans, the note, diagnoses beside prescriptions, orders beside nurse instructions, the
 * follow-up, then Sign and finish or Before signing. Nothing here opens another screen, signing included.
 * Behind VITE_FEATURE_CONSULTATION_V2 (VisitWorkspacePage picks it).
 */
import { Download, ShieldCheck, UserRoundCheck, X } from 'lucide-react'
import { Component, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { Patient } from '@/data/kit'

import type { OverviewInsurance, Slot, WrapUpChecklist } from '../../../../src/api/generated/model'
import { clinicNow, formatTime } from '../../../shri-health/format'
import { readOverview } from '../../../shri-health/overview'
import type { WorkspaceAccess } from '../../../shri-health/visitWorkspace'
import { afterVisitSummaryLink, makeAfterVisitSummary, signAndFinishVisit, startVisit, unavailableReason, useVisitWorkspace, wrapUpVisit } from '../../../shri-health/visitWorkspaceData'
import { shortcutFor, type VisitAction, type VisitState } from '../../../shri-health/visitState'
import { CALL_OPEN, inLiveCall } from '../telehealth/liveCall'
import { VideoVisitPanel } from '../telehealth/VideoVisitPanel'
import { beforeSigning, cardId, type VisitCard } from '../../../shri-health/beforeSigning'
import { ambientNext, hearsNotice, recordConsent, type AmbientPhase } from '../../../shri-health/ambientDraft'
import { useClinical } from '../../../shri-health/clinical'
import { useVoiceEngine } from '../logic/voiceEngine'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Pill, RoundButton } from '../ui/primitives'
import { BEFORE_SIGNING, BeforeSigningBar } from './BeforeSigningBar'
import { DiagnosesCard } from './DiagnosesCard'
import { OrdersCard, PrescriptionsCard } from './DraftCards'
import { FollowUpCard } from './FollowUpCard'
import { PatientBar } from './PatientBar'
import { ProcedureCard } from './ProcedureCard'
import { jumpTo, SECTION } from './sections'
import { TherapyPlanCard } from './TherapyPlanCard'
import { VisitSummary } from './VisitSummary'
import { hasUnsavedNote } from './VisitNote'
import { procedureNoteOn } from '../../../shri-health/procedureNote'
import { therapyPlanOn } from '../../../shri-health/therapyPlans'
import { nurseCommOn } from '../../../shri-health/nurseCommunications'
import { ImagingPanel } from '../imaging/ImagingPanel'
import { NurseInstructionsCard } from '../orders/NurseInstructionsCard'

/** The jump links under the patient's name, in page order; `null` while the user has no such card. */
const JUMPS: { card: VisitCard; label: string; needs?: 'visit' | 'finish' }[] = [
  { card: 'summary', label: 'Summary' },
  { card: 'imaging', label: 'Imaging' },
  { card: 'note', label: 'Note' },
  { card: 'diagnoses', label: 'Diagnoses', needs: 'visit' },
  { card: 'prescriptions', label: 'Prescriptions', needs: 'visit' },
  { card: 'orders', label: 'Orders', needs: 'visit' },
  { card: 'follow-up', label: 'Follow-up', needs: 'finish' },
]

export function ConsultationLayout({ encounterId, patient, access, visit }: { encounterId: string; patient: Patient; access: WorkspaceAccess; visit: ReactNode | ((signed: boolean) => ReactNode) }) {
  const ws = useVisitWorkspace(encounterId)
  const navigate = useNavigate()
  const [state, setState] = useState<VisitState>(ws.visitState)
  const [busy, setBusy] = useState(false)
  /** Sign and finish asks first (live test 28 Dec: it signed at once), whichever control or Ctrl+Enter asked. */
  const [confirmSign, setConfirmSign] = useState(false)
  /** Counts the times Sign and finish found something in the way: Before signing then takes the focus. */
  const [heldBack, setHeldBack] = useState(0)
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
  // The sticky bar's height, for the parts that stop below it (sections.ts); it wraps at some widths.
  const page = useRef<HTMLDivElement>(null)
  const stuck = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = stuck.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const seen = new ResizeObserver(() => page.current?.style.setProperty('--visit-bar', `${Math.round(el.getBoundingClientRect().height)}px`))
    seen.observe(el)
    return () => seen.disconnect()
  }, [])
  const unavailable = unavailableReason(ws)
  const stop = busy || Boolean(unavailable)
  const canDraft = ambientOn && access.finish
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

  /** Check again, in Before signing: the note's latest text is saved first, so it counts. */
  async function checkAgain() {
    setBusy(true)
    const saved = await noteSaved()
    if (saved) await refreshChecklist()
    setBusy(false)
    if (!saved) setNotice('Your latest note text could not be saved, so nothing changed. Try again.')
  }

  /** Before signing, read again after the visit's prescriptions or orders changed on this page. */
  async function refreshChecklist() {
    if (state !== 'wrapping-up' || !checklist) return
    const r = await wrapUpVisit(encounterId)
    if (r.ok && r.value) setChecklist(r.value.checklist)
  }

  useEffect(() => {
    if (!heldBack) return
    const el = document.getElementById(BEFORE_SIGNING)
    el?.scrollIntoView?.({ block: 'nearest' })
    el?.focus({ preventScroll: true })
  }, [heldBack])

  /** The visit's shortcuts: Alt+S start, Alt+D Draft with AI, Alt+W wrap up only, Ctrl+Enter sign and finish. */
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.defaultPrevented || ev.repeat || stop || document.querySelector('[aria-modal="true"]')) return
      const action = shortcutFor(ev)
      // Wrapping up is only a check (the server keeps the visit in consultation), so drafting goes on.
      const consulting = state === 'in-consultation' || state === 'wrapping-up'
      const run =
        ev.code === 'KeyD' && ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey
          ? consulting && canDraft && ambient === 'off' && draft
          : action === 'start'
            ? state === 'waiting' && access.start && (() => void onAction('start'))
            : action === 'wrap-up'
              ? consulting && access.visit && (() => void onAction('wrap-up'))
              : action === 'sign' && consulting && access.finish && (() => void onAction('sign'))
      if (!run) return
      ev.preventDefault()
      run()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  async function onAction(action: VisitAction, confirmed = false) {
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
    // One press of Sign and finish: the wrap-up checks run first (again, if the visit is already
    // wrapping up). Whatever blocks is shown in Before signing; if nothing does, the doctor confirms.
    if (action === 'sign' && !confirmed) {
      const checked = await wrapUpVisit(encounterId)
      setBusy(false)
      if (!checked.ok) return setNotice(checked.message)
      setChecklist(checked.value.checklist)
      setState('wrapping-up')
      return beforeSigning(checked.value.checklist).canSign ? setConfirmSign(true) : setHeldBack((n) => n + 1)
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
    // The page stays after Sign and finish: the after-visit summary and Next patient are at its foot.
    if (action === 'sign') {
      if (inLiveCall()) setNotice('The visit is signed. The video call is still open: end it when you’re done.')
      void makeAfterVisitSummary(encounterId).then((r) => { if (!r.ok) setNotice(r.message) })
    }
    // From the action, never "the next step": only a signed visit may ever read as signed.
    setState(action === 'start' ? 'in-consultation' : action === 'wrap-up' ? 'wrapping-up' : 'done')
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
      canDraft={canDraft}
      ambient={capturing || ambient === 'paused' ? ambient : 'off'}
      onPause={() => { listen.stop(); setAmbient((a) => ambientNext(a, 'pause')) }}
      onResume={() => { listen.start({ resume: true }); setAmbient((a) => ambientNext(a, 'resume')) }}
      onStop={() => void stopAndDraft()}
      now={clinicNow()}
      busy={stop}
      onAction={(a) => void onAction(a)}
      onDraft={draft}
    />
  )

  const done = state === 'done'
  return (
    <div ref={page} data-consultation="" aria-label="Visit" role="region" className="flex w-full min-w-0 flex-col gap-[12px]">
      <div ref={stuck} className="flex flex-col gap-[4px] bg-sh-surface pb-[6px] min-[1024px]:sticky min-[1024px]:top-0 min-[1024px]:z-20 min-[1024px]:pt-[8px]">
        <WithoutOnFailure fallback={bar()}>
          <Suspense fallback={bar()}>
            <WithInsurance patientId={ws.patient.id} render={bar} />
          </Suspense>
        </WithoutOnFailure>
        <nav aria-label="Parts of the visit" className="flex flex-wrap gap-[2px]">
          {JUMPS.filter((j) => !j.needs || access[j.needs]).map((j) => (
            <Pill key={j.card} variant="ghost" size="sm" onClick={() => jumpTo(j.card)}>
              {j.label}
            </Pill>
          ))}
        </nav>
      </div>
      <ConfirmDialog
        open={confirmSign}
        title="Sign and finish this visit?"
        consequence="The note is signed and locked, and the visit is finished. A change after this is an addendum."
        confirmLabel="Sign and finish"
        onConfirm={() => {
          setConfirmSign(false)
          void onAction('sign', true)
        }}
        onCancel={() => setConfirmSign(false)}
      />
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
        <div className="flex items-center gap-[8px] rounded-[14px] bg-sh-warn-bg py-[4px] pr-[6px] pl-[14px] text-[13px] text-sh-warn-fg min-[1024px]:sticky min-[1024px]:top-[calc(var(--visit-bar,120px)+4px)] min-[1024px]:z-10">
          <p role="status" className="min-w-0 flex-1 py-[4px]">
            {notice || unavailable}
            {listenNotice ? ` ${listenNotice}` : ''}
          </p>
          {/* It stays pinned over the scans until read (Vimal, 29 Dec), so it can be put away. */}
          {notice && <RoundButton variant="ghost" size={44} icon={X} label="Close message" onClick={() => setNotice('')} />}
        </div>
      )}
      {capturing && ambient === 'listening' && (
        <p className="px-[14px] text-[13px] text-sh-text-2">{hearsNotice(Boolean(ws.telehealth))}</p>
      )}
      {/* The video call (Stage 4, #720). Its place in this list never changes, so nothing on the page
          can take the call down and open it again. */}
      {ws.telehealth && ws.appointment && (
        <VideoVisitPanel appointmentId={ws.appointment.id} patientId={ws.patient.id} patientFirstName={ws.patient.name.given?.[0] ?? ws.patient.name.family} clinicianName={ws.appointment.provider.displayName} />
      )}
      <Section card="summary" title="Summary">
        <VisitSummary patient={patient} encounterId={encounterId} />
      </Section>
      <Section card="imaging">
        <ImagingPanel patientId={ws.patient.id} />
      </Section>
      <Section card="note">{typeof visit === 'function' ? visit(done) : visit}</Section>
      {access.visit && (
        <Pair>
          <DiagnosesCard encounterId={encounterId} readOnly={done} />
          <PrescriptionsCard encounterId={encounterId} readOnly={done} onChanged={() => void refreshChecklist()} />
        </Pair>
      )}
      {access.visit && (
        <Pair>
          <OrdersCard patientId={ws.patient.id} encounterId={encounterId} readOnly={done} onChanged={() => void refreshChecklist()} />
          {/* #635 W3 (VITE_FEATURE_NURSE_COMMUNICATION). */}
          {nurseCommOn() && <NurseInstructionsCard patientId={ws.patient.id} encounterId={encounterId} />}
        </Pair>
      )}
      {/* #635 W9 and W10: small buttons until the clinician adds a procedure note or a therapy plan. */}
      <div className="flex flex-wrap gap-[8px] empty:hidden [&>section]:basis-full">
        {procedureNoteOn() && access.finish && <ProcedureCard encounterId={encounterId} patientId={ws.patient.id} canAdd={!done} />}
        {therapyPlanOn() && access.visit && <TherapyPlanCard compact patientId={ws.patient.id} encounterId={encounterId} canAdd={!done} />}
      </div>
      {/* D136: the clinician books their own visit's follow-up (MD and APP, who may finish). */}
      {access.finish && <FollowUpCard encounterId={encounterId} picked={followUp} onPick={setFollowUp} readOnly={done} />}
      {checklist && state === 'wrapping-up' ? (
        <BeforeSigningBar checklist={checklist} busy={stop} onSign={access.finish ? () => void onAction('sign') : undefined} onCheckAgain={() => void checkAgain()} />
      ) : (
        state !== 'waiting' &&
        !done &&
        access.finish && (
          <section aria-label="Finish the visit" className="flex min-h-[64px] flex-wrap items-center justify-end gap-[10px] rounded-[20px] bg-sh-card px-[16px] py-[10px] text-sh-text min-[1024px]:pr-[104px]">
            <p className="mr-auto text-[13px] text-sh-text-2">Signing locks the note and finishes the visit. You are asked to confirm first.</p>
            <Pill variant="primary" size="lg" icon={ShieldCheck} className="h-[44px] justify-center max-[1023px]:w-full" title="Ctrl+Enter" aria-keyshortcuts="Ctrl+Enter" disabled={stop} onClick={() => void onAction('sign')}>
              Sign and finish
            </Pill>
          </section>
        )
      )}
      {done && access.finish && <Finished encounterId={encounterId} onNext={() => void onAction('next')} />}
    </div>
  )
}

/** One part of the page, where a jump link lands. */
function Section({ card, title, children }: { card: VisitCard; title?: string; children: ReactNode }) {
  return (
    <div id={cardId(card)} tabIndex={-1} className={`min-w-0 ${SECTION}`}>
      {title && <h2 className="sr-only">{title}</h2>}
      {children}
    </div>
  )
}

/** Two cards side by side where both fit, else one above the other. */
function Pair({ children }: { children: ReactNode }) {
  return (
    <div className="@container">
      <div className="grid grid-cols-1 gap-[12px] @min-[820px]:grid-cols-2 [&>*]:min-w-0 [&>*:only-child]:col-span-full">{children}</div>
    </div>
  )
}

/** After signing: the summary to print for the patient, and the next patient. */
function Finished({ encounterId, onNext }: { encounterId: string; onNext: () => void }) {
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  async function download() {
    setBusy(true)
    setNote('')
    const r = await afterVisitSummaryLink(encounterId)
    setBusy(false)
    if (!r.ok) return setNote(r.message)
    // The link is a file to save, good for one use (D105): the visit stays open.
    window.open(r.value, '_blank', 'noopener')
    setNote('The after-visit summary was downloaded.')
  }
  return (
    <section aria-label="Visit finished" className="flex min-h-[64px] flex-wrap items-center gap-[10px] rounded-[20px] bg-sh-card px-[16px] py-[10px] text-sh-text">
      <h2 className="text-[14px] font-semibold">This visit is signed</h2>
      <Pill variant="control" size="lg" icon={Download} disabled={busy} onClick={() => void download()}>
        {busy ? 'Opening…' : 'After-visit summary'}
      </Pill>
      <Pill variant="primary" size="lg" icon={UserRoundCheck} onClick={onNext}>
        Next patient
      </Pill>
      {note && <p role="status" className="text-[13px] text-sh-text-2">{note}</p>}
    </section>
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
