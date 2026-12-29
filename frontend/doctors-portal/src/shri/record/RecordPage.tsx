/**
 * §7 — S-06-11 Patient record, Overview (`/patient/:id`): one patient on one
 * page (`src/screens/m06/record/S0611.tsx`) — the latest scan or document, the
 * vitals, the AI's readings, how the results fall, the one trend that matters
 * and the patient's report, with each part of the record one tab away.
 *
 * Banner → header → tabs → cards. Every card is on every record, in the same
 * place — row one 5:4:4 (report viewer · vitals · test results, tops aligned),
 * then the chart at a glance, then AI insights · notes and trend · patient
 * report, each row 1:1. One 16px gap between every card; each card is as tall
 * as its content. Two columns from `sm`, one on a phone, the viewer first.
 */

import { BedDouble, Clock, DoorOpen, Stethoscope, Video } from 'lucide-react'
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
import { Pill, PillTag } from '../ui/primitives'

import { ApiResultsCard } from './ApiResults'
import { ImagingOverviewCard } from './ImagingOverviewCard'
import { GlanceCard } from './GlanceCard'
import { InsightsCard } from './InsightsCard'
import { PatientReportCard } from './PatientReportCard'
import { RecordFrame } from './RecordFrame'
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

/** From md the test results fill the column under vitals without setting the row's height (the viewer
 *  does), scrolling inside, never shorter than 240 px. */
const RESULTS_FILL = 'min-h-0 flex-1 md:h-0 md:basis-0 md:min-h-[240px]'

function Hub({ patient: p }: { patient: Patient }) {
  const series = useTrendSeries(p)
  return (
    <>
      {/* Row one: the report viewer beside a column of vitals over test results, results filling the rest of the
          column, so neither side leaves a gap or an empty block (Minalini, 29 Dec). One column on a phone. */}
      <div className="grid grid-cols-1 gap-[16px] md:grid-cols-[5fr_8fr]">
        {/* SHRI_HEALTH: with the API, the latest imaging report with its illustrative image. */}
        {REAL_API ? <ImagingOverviewCard patient={p} /> : <ReportCard patient={p} />}
        <div className="flex min-w-0 flex-col gap-[16px]">
          <VitalsCard patient={p} />
          {REAL_API ? <ApiResultsCard patient={p} className={RESULTS_FILL} /> : <ResultsCard patient={p} className={RESULTS_FILL} />}
        </div>
      </div>

      {/* SHRI_HEALTH: with the API, the chart at a glance second (item 4, #85). */}
      {REAL_API && <GlanceCard patient={p} />}

      {/* The AI's readings and the patient's notes, side by side and the same height (each at most 420 px). */}
      <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-2">
        <InsightsCard patient={p} className="lg:max-h-[420px]" />
        <NotesCard patient={p} className="lg:max-h-[420px]" />
      </div>

      {/* Below: the one trend that matters, and the patient's report. */}
      <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-2">
        {/* SHRI_HEALTH: with the API the trend is the patient's vitals (listPatientVitals); lab results have no series yet. */}
        <TrendCard series={REAL_API ? [] : series} vitals={REAL_API ? vitalsFor(p.id).history : vitalsHistoryFor(p.id)} />
        <PatientReportCard patient={p} />
      </div>
    </>
  )
}
