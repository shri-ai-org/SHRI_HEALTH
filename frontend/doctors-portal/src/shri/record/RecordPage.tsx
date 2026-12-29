/**
 * §7 — S-06-11 Patient record, Overview (`/patient/:id`): one patient on one
 * page (`src/screens/m06/record/S0611.tsx`) — the latest scan or document, the
 * vitals, the AI's readings, how the results fall, the one trend that matters
 * and the patient's report, with each part of the record one tab away.
 *
 * Banner → header → tabs → cards, in clinical priority and only the page scrolls (Vimal's one page,
 * 29 Dec; order by Minalini, 29 Dec): the scans across the top; active problems over allergies beside
 * current medications; vitals beside test results; the notes beside the last visit over the patient's
 * report; the trend beside the AI chart summary. A patient with no imaging gets one line there.
 */

import { BedDouble, Clock, DoorOpen, FileText, NotebookPen, Stethoscope, Video, type LucideIcon } from 'lucide-react'
import { Suspense } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { can } from '@/atlas/personas'
import { canAdmit } from '@/data/admissions'
import type { Patient } from '@/data/kit'
import { formatTime } from '@/data/format'
import { vitalsHistoryFor } from '@/data/vitals-history'
import { vitalsFor } from '../../../shri-health/vitals'
import { useAdmissions } from '@/store/admissions'
import { useClinical } from '@/store/clinical'
import { useSession } from '@/store/session'

import { useMayOpenPath } from '../app/landing'
import { inpatientBed } from '../logic/discharge'
import { consultPath, noteActionLabel, useTrendSeries } from '../logic/record'
import { useDischargeFlow } from '../state/dischargeFlow'
import { useShri } from '../state/store'
import { Pill, PillTag, Skeleton } from '../ui/primitives'

import { ImagingPanel } from '../imaging/ImagingPanel'
import { ApiResultsCard } from './ApiResults'
import { GlanceCard, useGlance, type GlanceState } from './GlanceCard'
import { InsightsCard } from './InsightsCard'
import { PatientReportCard } from './PatientReportCard'
import { RecordFrame } from './RecordFrame'
import { SectionCard } from './recordUi'
import { ReportCard } from './ReportCard'
import { ResultsCard } from './ResultsCard'
import { NotesCard } from './NotesCard'
import { TrendCard } from './TrendCard'
import { VitalsCard } from './VitalsCard'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

export function RecordPage() {
  const { id } = useParams()
  return (
    <RecordFrame id={id} section="record" actions={(p) => <HubActions patient={p} />}>
      {(p) => <Hub patient={p} />}
    </RecordFrame>
  )
}

/** Timeline · Connect · Admit · the note — each absent where the persona cannot go, Admit absent once the patient is in or on the way into a bed. */
function HubActions({ patient: p }: { patient: Patient }) {
  const navigate = useNavigate()
  const may = useMayOpenPath()
  const admissions = useAdmissions((s) => s.admissions)
  const openAdmit = useShri((s) => s.openAdmit)
  const openDischarge = useDischargeFlow((s) => s.open)
  const persona = useSession((s) => s.persona)
  const discharged = useClinical((s) => s.discharges[p.id])
  const timeline = `/patient/${p.id}/timeline`
  // One click into Telehealth, with this patient already loaded.
  const connect = `/tele/session/${p.id}`
  const consult = consultPath(p)
  return (
    <>
      {may(timeline) && (
        <Pill variant="card" size="xl" icon={Clock} iconSize={17} onClick={() => navigate(timeline)}>
          Timeline
        </Pill>
      )}
      {/* SHRI_HEALTH: telehealth, admissions and discharge have no service yet, so not with SHRI_API=real. */}
      {!REAL_API && may(connect) && (
        <Pill variant="card" size="xl" icon={Video} iconSize={17} title="Telehealth" onClick={() => navigate(connect)}>
          Connect
        </Pill>
      )}
      {!REAL_API && canAdmit(p, admissions) && (
        <Pill variant="card" size="xl" icon={BedDouble} iconSize={17} onClick={() => openAdmit(p.id)}>
          Admit
        </Pill>
      )}
      {/* Discharge sits beside Admit: for an admitted patient, to those who may discharge; once done, what happened instead. */}
      {discharged ? (
        <PillTag tone="neu" size="sm" icon={DoorOpen} className="font-semibold">
          {discharged.kind === 'transfer' ? 'Transferred' : discharged.kind === 'lama' ? 'Left against advice' : discharged.kind === 'death' ? 'Died' : 'Discharged'} {formatTime(new Date(discharged.at))}
        </PillTag>
      ) : (
        !REAL_API &&
        inpatientBed(p.id, admissions) &&
        can(persona, 'discharge.write') && (
          <Pill variant="card" size="xl" icon={DoorOpen} iconSize={17} onClick={() => openDischarge(p.id)}>
            Discharge
          </Pill>
        )
      )}
      {consult && may(consult) && (
        <Pill variant="primary" size="xl" icon={Stethoscope} iconSize={17} onClick={() => navigate(consult)}>
          {noteActionLabel(p)}
        </Pill>
      )}
    </>
  )
}

function Hub({ patient: p }: { patient: Patient }) {
  return REAL_API ? <HubWithGlance patient={p} /> : <HubLayout patient={p} />
}

/** With the API the four "at a glance" tiles sit in different sections, read once here. */
function HubWithGlance({ patient: p }: { patient: Patient }) {
  const glance = useGlance(p.id)
  return <HubLayout patient={p} glance={glance} />
}

/** Clinical priority, top to bottom (Minalini, 29 Dec): (1) the scans, then active problems, then current
 *  medications beside allergies; (2) vitals beside test results; (3) the notes beside the last visit over the
 *  patient's report; (4) the trend beside the AI chart summary. One 16px gap; below lg the cards stack. */
function HubLayout({ patient: p, glance }: { patient: Patient; glance?: GlanceState }) {
  const series = useTrendSeries(p)
  return (
    <>
      <div className="min-w-0">{REAL_API ? <ImagingPanel patientId={p.id} /> : <ReportCard patient={p} />}</div>

      {glance && (
        <div className="grid grid-cols-1 gap-[16px] md:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-[16px] [&>*]:flex-auto">
            <GlanceCard patient={p} keys={['problems']} state={glance} className="min-w-0" />
            <GlanceCard patient={p} keys={['allergies']} state={glance} className="min-w-0" />
          </div>
          <GlanceCard patient={p} keys={['medications']} state={glance} className="min-w-0" />
        </div>
      )}

      <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-12 [&>*:last-child]:min-w-0">
        <VitalsCard patient={p} className="min-w-0 lg:col-span-4" />
        {REAL_API ? <ApiResultsCard patient={p} className="lg:col-span-8" /> : <ResultsCard patient={p} className="lg:col-span-8" />}
      </div>

      <div className={PAIR}>
        <Suspense fallback={<CardLoading title="Consultation notes" icon={NotebookPen} />}>
          <NotesCard patient={p} />
        </Suspense>
        <div className="flex min-w-0 flex-col gap-[16px] [&>*:last-child]:flex-1">
          {glance && <GlanceCard patient={p} keys={['lastVisit']} state={glance} className="min-w-0" />}
          <Suspense fallback={<CardLoading title="Patient report" icon={FileText} />}>
            <PatientReportCard patient={p} />
          </Suspense>
        </div>
      </div>

      <div className={PAIR}>
        {/* SHRI_HEALTH: with the API the trend is the patient's vitals (listPatientVitals); lab trends are on Test results. */}
        <TrendCard series={REAL_API ? [] : series} vitals={REAL_API ? vitalsFor(p.id).history : vitalsHistoryFor(p.id)} />
        <InsightsCard patient={p} />
      </div>
    </>
  )
}

/** The two cards that read every past note: the rest of the Overview doesn't wait for them. */
function CardLoading({ title, icon }: { title: string; icon: LucideIcon }) {
  return (
    <SectionCard icon={icon} tone="accent" title={title}>
      <div aria-busy="true" role="status" aria-label={`Loading: ${title}`}>
        <Skeleton className="h-[140px] w-full rounded-[12px]" />
      </div>
    </SectionCard>
  )
}

/** Two cards side by side, the same height; one that is alone in its row takes all of it, and beside
 *  a card with nothing to read yet (`data-short`) each has a row of its own. */
const PAIR = 'grid grid-cols-1 gap-[16px] lg:grid-cols-2 [&>*:only-child]:col-span-full has-data-short:[&>*]:col-span-full'
