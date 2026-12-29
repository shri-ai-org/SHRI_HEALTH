/**
 * The consultation page's sticky patient bar (#635 Stage 2; Vimal's mock decisions 7884905916):
 * who the patient is, allergies as red chips (reaction on hover), key problems, insurance, room,
 * and one main action per visit state: waiting shows the wait and Start consultation; from then on
 * a solid Sign and finish, with a timer chip and Draft with AI beside it during the consultation
 * (Vimal, 29 Dec: "Wrap up" read as plain text, and signing showed only after pressing it). A role
 * that may not sign keeps Wrap up. Behind VITE_FEATURE_CONSULTATION_V2 (the page that mounts it).
 */
import { Pause, Play, ShieldCheck, Sparkles, Square, type LucideIcon } from 'lucide-react'

import type { Allergy, OverviewInsurance, PatientSummary, Problem2 } from '../../../../src/api/generated/model'
import type { AmbientPhase } from '../../../shri-health/ambientDraft'
import { conceptText } from '../../../shri-health/overview'
import { mainAction, type VisitAction, type VisitAllowed, type VisitState } from '../../../shri-health/visitState'
import { isNoKnownAllergy, saysNoKnownAllergies } from '../logic/glance'
import { Chip, Pill } from '../ui/primitives'

const SEX: Record<string, string> = { male: 'M', female: 'F', other: 'X', unknown: '' }

export function patientName(p: PatientSummary): string {
  return [p.name.given?.join(' '), p.name.family].filter(Boolean).join(' ')
}

/** Whole years on `now`'s calendar day. */
export function ageYears(birthDate: string, now: Date): number {
  const [y, m, d] = birthDate.split('-').map(Number) as [number, number, number]
  const had = now.getMonth() + 1 > m || (now.getMonth() + 1 === m && now.getDate() >= d)
  return now.getFullYear() - y - (had ? 0 : 1)
}

/** "12 min", "1 h 5 min"; never negative. */
export function minutesSince(at: string, now: Date): string {
  const min = Math.max(0, Math.floor((now.getTime() - new Date(at).getTime()) / 60_000))
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`
}

export function allergyTitle(a: Allergy): string {
  const reactions = (a.reactions ?? []).flatMap((r) => r.manifestations.map(conceptText))
  return reactions.length ? `${conceptText(a.code)}: ${reactions.join(', ')}` : `${conceptText(a.code)}: reaction not recorded`
}

const INSURANCE: Record<OverviewInsurance['status'], { tone: 'norm' | 'warn' | 'neu'; word: string }> = {
  active: { tone: 'norm', word: 'Insurance active' },
  inactive: { tone: 'warn', word: 'Insurance inactive' },
  none: { tone: 'neu', word: 'No insurance on file' },
  'not-checked': { tone: 'neu', word: 'Insurance not checked' },
}

const ICON: Partial<Record<VisitAction, LucideIcon>> = { start: Play, sign: ShieldCheck }

export interface PatientBarProps {
  patient: PatientSummary
  allergies: Allergy[] | undefined
  problems: Problem2[] | undefined
  insurance?: OverviewInsurance
  roomName?: string
  state: VisitState
  waitingSince?: string
  consultationStartedAt?: string
  allowed: VisitAllowed
  /** Draft with AI is shown only when the user may use it (MD, APP) and the feature is on. */
  canDraft: boolean
  now: Date
  busy?: boolean
  onAction: (action: VisitAction) => void
  onDraft: () => void
  /** Draft with AI: listening shows a red Recording chip with Pause and Stop (Vimal 7884905916 point 3). */
  ambient?: AmbientPhase
  onPause?: () => void
  onResume?: () => void
  onStop?: () => void
}

export function PatientBar(p: PatientBarProps) {
  const age = p.patient.birthDate ? `${ageYears(p.patient.birthDate, p.now)}` : undefined
  const sex = SEX[p.patient.gender ?? 'unknown']
  // Red is for an allergy; "No known allergies" is plain text.
  const allergies = (p.allergies ?? []).filter((a) => !isNoKnownAllergy(a) && a.verificationStatus !== 'entered-in-error' && a.verificationStatus !== 'refuted')
  const problems = (p.problems ?? []).filter((x) => x.verificationStatus !== 'entered-in-error' && x.clinicalStatus !== 'resolved' && x.clinicalStatus !== 'inactive')
  // Wrapping up is only a check, so Draft with AI and the timer stay until the visit is signed.
  const consulting = p.state === 'in-consultation' || p.state === 'wrapping-up'
  const main = consulting && p.allowed.finish ? mainAction('wrapping-up', p.allowed) : mainAction(p.state, p.allowed)
  return (
    <header aria-label="Patient" className="flex flex-wrap items-center gap-x-[14px] gap-y-[6px] rounded-[20px] bg-sh-card px-[18px] py-[10px] text-sh-text">
      <div className="min-w-0">
        <h1 className="text-[19px] font-medium leading-tight">
          {patientName(p.patient)}{' '}
          <span className="text-[13px] font-normal text-sh-text-2">{[age, sex].filter(Boolean).join(' · ')}{age || sex ? ' · ' : ''}MRN {p.patient.mrn}</span>
        </h1>
        <ul aria-label="Allergies and key problems" className="mt-[3px] flex flex-wrap items-center gap-[6px] text-[12px] text-sh-text-2">
          {p.allergies === undefined ? (
            <li className="text-sh-warn-fg">Allergies could not be loaded</li>
          ) : allergies.length === 0 ? (
            <li>{saysNoKnownAllergies(p.allergies) ? 'No known allergies' : 'Allergies not recorded'}</li>
          ) : (
            allergies.map((a) => (
              <li key={a.id} title={allergyTitle(a)} className="rounded-full bg-sh-crit-bg px-[8px] py-[1px] font-medium text-sh-crit-fg">
                {conceptText(a.code)}
              </li>
            ))
          )}
          {problems.length > 0 && <li>{problems.slice(0, 3).map((x) => conceptText(x.code)).join(' · ')}</li>}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-[6px] text-[12px]">
        {p.insurance && <Chip tone={INSURANCE[p.insurance.status].tone} word={INSURANCE[p.insurance.status].word} />}
        {p.roomName && <Chip tone="neu" word={p.roomName} />}
        {p.state === 'waiting' && p.waitingSince && <Chip tone="warn" word={`Waiting ${minutesSince(p.waitingSince, p.now)}`} />}
        {consulting && p.consultationStartedAt && <Chip tone="pend" word={`In consultation ${minutesSince(p.consultationStartedAt, p.now)}`} />}
      </div>
      <div className="ml-auto flex items-center gap-[8px]">
        {consulting && p.canDraft && (p.ambient === 'listening' || p.ambient === 'paused') ? (
          <>
            <span role="status" className={p.ambient === 'listening' ? 'inline-flex items-center gap-[6px] rounded-full bg-sh-crit-bg px-[10px] py-[4px] text-[12.5px] font-semibold text-sh-crit-fg' : 'inline-flex items-center gap-[6px] rounded-full bg-sh-inner px-[10px] py-[4px] text-[12.5px] font-semibold text-sh-text-2'}>
              {p.ambient === 'listening' && <span aria-hidden="true" className="size-[8px] rounded-full bg-sh-crit-fg" />}
              {p.ambient === 'listening' ? 'Recording' : 'Paused'}
            </span>
            {p.ambient === 'listening' ? (
              <Pill variant="control" size="lg" className="max-[1023px]:h-[44px]" icon={Pause} onClick={p.onPause}>Pause</Pill>
            ) : (
              <Pill variant="control" size="lg" className="max-[1023px]:h-[44px]" icon={Play} onClick={p.onResume}>Resume</Pill>
            )}
            <Pill variant="control" size="lg" className="max-[1023px]:h-[44px]" icon={Square} onClick={p.onStop}>Stop</Pill>
          </>
        ) : consulting && p.canDraft ? (
          <Pill variant="accent" size="lg" className="max-[1023px]:h-[44px]" icon={Sparkles} title="Alt+D" aria-keyshortcuts="Alt+D" disabled={p.busy} onClick={p.onDraft}>Draft with AI</Pill>
        ) : null}
        {main && (
          <Pill variant="primary" size="lg" className="max-[1023px]:h-[44px]" icon={ICON[main.action]} title={main.keys || undefined} aria-keyshortcuts={main.keys || undefined} disabled={p.busy} onClick={() => p.onAction(main.action)}>
            {main.label}
          </Pill>
        )}
      </div>
    </header>
  )
}
