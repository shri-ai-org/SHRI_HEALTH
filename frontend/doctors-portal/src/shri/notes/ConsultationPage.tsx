/**
 * S-06-03 · Consultation note — `/encounter/:id/note` (`src/screens/m06/
 * S0603.tsx`): the consultation note that is already written by the time the
 * patient leaves. The authoring surface is the shared `NoteAuthoring`; what
 * makes this the outpatient one is the ambient scribe behind "Draft with AI"
 * (S-06-04, whose drafts arrive as ghost text INSIDE the note, not in a side
 * card) and AI-203's differential in the rail — the confident ones on the
 * surface, the low-confidence ones folded, the rationale behind a Why.
 */

import { BedDouble, CalendarPlus, ClipboardList, Pill as PillIcon, SearchX, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { screen } from '@/atlas/registry'
import { canAdmit } from '@/data/admissions'
import { INSTRUCTIONS_SEED, noteSeedsFor } from '@/data/clinical'
import { NOW, formatTime } from '@/data/format'
import { patient } from '../../../shri-health/kit'
import { useAdmissions } from '@/store/admissions'
import { useClinical } from '../../../shri-health/clinical'
import { aiDownReason, useAiFeatureUp, useAiStatus } from '../../../shri-health/aiStatus'
import { useUI } from '@/store/ui'

import { useMayOpenPath } from '../app/landing'
import { ScreenHeader } from '../app/ScreenHeader'
import { AI_DIFFERENTIAL_ON } from '../logic/assistant'
import { differentialsFor, type Differential } from '../logic/differentials'
import { maybeEncounter } from '../../../shri-health/encounter'
import { showOrdersLink } from '../../../shri-health/labOrders'
import { hasPermission } from '../../../shri-health/opd'
import { RecordDoors } from '../record/RecordDoors'
import { useAiActive } from '../state/ai'
import { useOpd } from '../state/opd'
import { useShri } from '../state/store'
import { SuggestionCard } from '../ui/ai'
import { Disclosure, Why } from '../ui/Disclosure'
import { EmptyState } from '../ui/EmptyState'
import { Card, Pill } from '../ui/primitives'

import { AiCodeChips } from './AiCodeChips'
import { AiVisitSummary } from './AiVisitSummary'
import { AmbientScribe } from './AmbientScribe'
import { NoteAuthoring } from './NoteAuthoring'
import { RealDifferentialRail } from './RealDifferentialRail'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

/**
 * "Draft with AI" and the ambient scribe: on only with VITE_FEATURE_AI_NOTE_DRAFT=on.
 * Off until the AI endpoint is ready; the four SOAP boxes keep the browser's own dictation.
 */
const AI_NOTE_DRAFT_ON = import.meta.env.VITE_FEATURE_AI_NOTE_DRAFT === 'on'

/**
 * "Prepare today's note" (D127, #583): the same scribe, but the draft also gets the patient's chart
 * as background (`includeChartHistory`). Today's content still comes only from the dictation; the
 * doctor reviews each section and signs. With the API only, behind VITE_FEATURE_PREPARE_NOTE=on, and
 * only while chart summaries work here (the server needs that switch too).
 */
const PREPARE_NOTE_ON = AI_NOTE_DRAFT_ON && REAL_API && import.meta.env.VITE_FEATURE_PREPARE_NOTE === 'on'

export function ConsultationPage() {
  const { id } = useParams()
  const enc = maybeEncounter(id)
  if (!enc) return <NoSuchEncounter id={id} screenId="S-06-03" />
  return <Consultation encounterId={enc.id} />
}

/** An encounter id with nothing behind it says so, rather than a blank app (the old build threw). */
export function NoSuchEncounter({ id, screenId }: { id?: string; screenId: string }) {
  const spec = screen(screenId)
  return (
    <div data-screen-id={spec.id} className="flex flex-col gap-[16px] pb-[8px]">
      <ScreenHeader spec={spec} sub="No encounter at this address." />
      <Card className="max-w-[640px]">
        <EmptyState
          icon={SearchX}
          why={REAL_API ? 'There is no visit with this ID. Open the patient’s record, or search with /.' : `There is no encounter with the id “${id ?? ''}” in this sample record. Open the patient's record, or search with /.`}
        />
      </Card>
    </div>
  )
}

function Consultation({ encounterId }: { encounterId: string }) {
  const navigate = useNavigate()
  const may = useMayOpenPath()
  const toast = useUI((s) => s.toast)
  const applyScribeDraft = useClinical((s) => s.applyScribeDraft)
  const admissions = useAdmissions((s) => s.admissions)
  const openAdmit = useShri((s) => s.openAdmit)
  const [scribeOpen, setScribeOpen] = useState(false)
  /** True when the scribe was opened by "Prepare today's note": the draft includes the chart. */
  const [withChart, setWithChart] = useState(false)
  /** With the API: an AI draft queued or running on the server; the page says so until it lands. */
  const [drafting, setDrafting] = useState(false)
  /** With the API: false once AI drafting was refused (AI off, unavailable, over budget). */
  const draftUp = useAiFeatureUp('note-draft')
  const ddxUp = useAiFeatureUp('differential')
  const summaryUp = useAiFeatureUp('chart-summary')
  const aiActive = useAiActive()
  // MD and APP only (D116): the differential needs chart-summaries:create and diagnoses:create.
  const realDdx = AI_DIFFERENTIAL_ON && ddxUp && aiActive && hasPermission('chart-summaries:create') && hasPermission('diagnoses:create')
  // The AI visit summary and ICD-10 suggestions (D119): with the API only; locked once the note is signed.
  const signed = useClinical((s) => s.notes[encounterId]?.status === 'signed')

  const enc = maybeEncounter(encounterId)!
  const p = patient(enc.patientId)
  // Opening an outpatient consultation is starting it: the patient is In room on every OPD card until the note is signed.
  const start = useOpd((s) => s.start)
  useEffect(() => {
    if (enc.type === 'OP' || enc.type === 'TELE') start(enc.patientId)
  }, [enc.type, enc.patientId, start])
  // With the API the note also shows its patient instructions (69730-0): "Draft with AI" drafts them
  // and Sign needs their decision, so they can't be a section nobody sees.
  const seeds = REAL_API ? [...noteSeedsFor(p.id), INSTRUCTIONS_SEED] : noteSeedsFor(p.id)
  const differentials = differentialsFor(p.id)
  const rx = `/encounter/${enc.id}/rx`
  const order = `/encounter/${enc.id}/orders/new`
  // The visit's lab orders with the API, behind VITE_FEATURE_LAB_ORDERS and orders:read.
  const orders = `/encounter/${enc.id}/orders`
  // Vimal's follow-up request screen (#272, S-06-19); shown once that route exists.
  const followUp = `/encounter/${enc.id}/follow-up`

  return (
    <>
      <NoteAuthoring
        screenId="S-06-03"
        encounter={enc}
        patient={p}
        seeds={seeds}
        scribeModel="scribe v5.1.2"
        onSigned={() => navigate('/')}
        onDraftAll={AI_NOTE_DRAFT_ON && !drafting && (!REAL_API || (draftUp && hasPermission('note-drafts:create'))) ? () => {
          setWithChart(false)
          setScribeOpen(true)
        } : undefined}
        onPrepareNote={PREPARE_NOTE_ON && !drafting && draftUp && summaryUp && hasPermission('note-drafts:create') ? () => {
          setWithChart(true)
          setScribeOpen(true)
        } : undefined}
        headerActions={
          <>
            {may(rx) && (
              <Pill variant="card" size="xl" icon={PillIcon} iconSize={17} onClick={() => navigate(rx)}>
                Prescribe
              </Pill>
            )}
            {may(followUp) && (
              <Pill variant="card" size="xl" icon={CalendarPlus} iconSize={17} onClick={() => navigate(followUp)}>
                Follow-up
              </Pill>
            )}
            {/* SHRI_HEALTH: orders and admissions have no service yet (orders/results B5, inpatients), so not with SHRI_API=real. */}
            {!REAL_API && may(order) && (
              <Pill variant="card" size="xl" icon={ClipboardList} iconSize={17} onClick={() => navigate(order)}>
                Order
              </Pill>
            )}
            {REAL_API && showOrdersLink() && (
              <Pill variant="card" size="xl" icon={ClipboardList} iconSize={17} onClick={() => navigate(orders)}>
                Orders
              </Pill>
            )}
            {!REAL_API && canAdmit(p, admissions) && (
              <Pill variant="card" size="xl" icon={BedDouble} iconSize={17} onClick={() => openAdmit(p.id)}>
                Admit
              </Pill>
            )}
          </>
        }
        // Last time's results, reports and scans sit one tap from the consultation.
        banner={
          <>
            {drafting && (
              <p role="status" className="mb-[10px] flex items-center gap-[8px] text-[14px] font-medium text-sh-ai">
                <Sparkles size={15} aria-hidden />
                {withChart ? 'Preparing today’s note… the AI is writing it from your dictation, with the chart as background.' : 'Drafting… the AI is writing the note from your dictation.'}
              </p>
            )}
            <RecordDoors patient={p} />
          </>
        }
        // SHRI_HEALTH: with SHRI_API=real, the Differential panel is AI-03 on the API (D116), behind its
        // flag and only while the AI works here; otherwise it is the sample's suggestions.
        rail={REAL_API ? (realDdx ? <RealDifferentialRail key={enc.id} encounterId={enc.id} patientId={p.id} /> : undefined) : <DifferentialRail encounterId={enc.id} patientId={p.id} />}
        noteTop={REAL_API ? <AiVisitSummary key={enc.id} encounterId={enc.id} patientId={p.id} locked={signed} /> : undefined}
        afterAssessment={REAL_API ? <AiCodeChips key={enc.id} encounterId={enc.id} patientId={p.id} locked={signed} /> : undefined}
        railTitle="Differential"
        railBadge={REAL_API ? undefined : differentials.length || undefined}
      />

      {/* S-06-04, as the overlay it is specified to be; behind AI_NOTE_DRAFT_ON. */}
      {AI_NOTE_DRAFT_ON && (
        <AmbientScribe
          open={scribeOpen}
          patientId={p.id}
          patientName={p.name}
          sections={seeds}
          encounterId={enc.id}
          onClose={() => setScribeOpen(false)}
          onFinish={(keys, drafts, transcript) => {
            setScribeOpen(false)
            if (REAL_API) {
              // AI-01 on the server: the draft lands in the note, each section to Accept, Edit or Reject.
              // A queued or running draft is polled until it finishes (never shown as unavailable).
              setDrafting(true)
              useClinical
                .getState()
                .draftWithAi(enc.id, transcript, { includeChartHistory: withChart })
                .then((done) =>
                  toast({
                    tone: 'info',
                    title: done.length === 0 ? 'The AI drafted nothing to review' : `${done.length === 4 ? 'Four' : done.length} ${done.length === 1 ? 'section' : 'sections'} drafted by AI`,
                    detail: 'Each AI-generated section needs Accept, Edit or Reject before Sign will enable. Nothing is signed for you.',
                  }),
                )
                .catch((error: unknown) => {
                  const down = aiDownReason(error)
                  if (withChart) {
                    // The chart's switch may be what is off: Draft with AI may still work, so it stays.
                    toast({
                      tone: 'caution',
                      title: down ? 'Prepare today’s note is unavailable' : 'The prepared note did not arrive',
                      detail: `${down ?? (error instanceof Error ? error.message : '')} Use Draft with AI, or dictate or type each section.`.trim(),
                    })
                    return
                  }
                  if (down) useAiStatus.getState().markDown('note-draft', down)
                  toast({
                    tone: 'caution',
                    title: down ? 'AI drafting is unavailable' : 'The AI draft did not arrive',
                    detail: `${down ?? (error instanceof Error ? error.message : '')} Dictate or type each section instead.`.trim(),
                  })
                })
                .finally(() => setDrafting(false))
              return
            }
            const drafted = applyScribeDraft(enc.id, keys, drafts)
            const kept = keys.length - drafted.length
            toast({
              tone: 'info',
              title:
                drafted.length === 0
                  ? 'Nothing to draft — every section already has your words'
                  : `${drafted.length === 4 ? 'Four' : drafted.length} ${drafted.length === 1 ? 'section' : 'sections'} drafted`,
              detail:
                drafted.length === 0
                  ? 'The scribe never overwrites what you dictated or typed.'
                  : `Each one needs Accept, Edit or Reject before Sign will enable.${kept > 0 ? ` ${kept} you had already written ${kept === 1 ? 'was' : 'were'} left as yours.` : ''}`,
            })
          }}
        />
      )}
    </>
  )
}

/** Z6 — AI-203's differential, which suggests and never concludes. */
function DifferentialRail({ encounterId, patientId }: { encounterId: string; patientId: string }) {
  const differentials = differentialsFor(patientId)
  const confident = differentials.filter((d) => d.band !== 'LOW')
  const low = differentials.filter((d) => d.band === 'LOW')

  const card = (d: Differential) => {
    const i = differentials.indexOf(d)
    return (
      <SuggestionCard
        key={d.title}
        touchpointId={`${encounterId}:dx-${i}`}
        capabilityId="AI-203"
        title={d.title}
        evidence={d.evidence}
        band={d.band}
        score={d.confidence}
        gate="G1"
        caution="Suggests, never concludes. This is not a diagnosis."
        explain={{
          touchpointId: `${encounterId}:dx-${i}`,
          capabilityId: 'AI-203',
          claim: `${d.title} is consistent with the charted evidence and worth considering. It is a suggestion, not a conclusion.`,
          confidence: d.confidence,
          band: d.band,
          computedAt: formatTime(NOW),
          inputs: [
            { label: 'Problem list', source: `Problems for ${patientId}` },
            { label: 'Recent results', source: 'Results, last 72 hours' },
            { label: 'Charted vitals', source: 'Flowsheet, most recent set' },
          ],
          evidence: [d.evidence],
          model: 'ddx v2.6.1',
          limits: [
            'Ranks possibilities from the structured record. It does not see examination findings you have not charted yet.',
            'Never concludes and never orders. Your own differential is the fallback.',
            'Not validated as a triage tool for undifferentiated presentations.',
          ],
        }}
      />
    )
  }

  return (
    <div className="flex flex-col gap-[12px]">
      {differentials.length === 0 && <p className="text-[13px] text-sh-text-3">No differential yet — AI-203 needs charted findings for this visit before it suggests anything.</p>}
      {confident.map(card)}
      {low.length > 0 && (
        <Disclosure label="low-confidence" count={low.length}>
          <div className="flex flex-col gap-[12px]">{low.map(card)}</div>
        </Disclosure>
      )}
      <Why label="How this note is checked">
        <p>
          Documentation quality (AI-114): banned abbreviations are checked when you leave a field and rejected rather than warned about. The message names
          what to write instead — CMP-NABH-05, legible and complete orders.
        </p>
      </Why>
    </div>
  )
}
