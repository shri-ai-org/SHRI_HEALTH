/**
 * S-06-20 · History — `/patient/:id/history`: the patient's past problems and their surgical, family
 * and social history, each a short read-only list (gap 86; Vimal on #85, Minalini's D115 exception:
 * no source screen). Built like the Current condition page (S-06-15): the record frame, one card per
 * list. The active problem list stays on Current condition; here are only the resolved, inactive or
 * in-remission ones. With the API only (shri-health/history.ts); editing comes after the demo.
 */
import { ClipboardList, HeartHandshake, Scissors, Users } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useParams } from 'react-router-dom'
import type { Patient } from '@/data/kit'
import { usePatientHistory, type HistoryList } from '../../../shri-health/history'
import { RecordFrame } from './RecordFrame'
import { RecordEmpty, RecordRow, RecordRows, SectionCard, type RecordTone } from './recordUi'

export function HistoryPage() {
  const { id } = useParams()
  return (
    <RecordFrame id={id} section="history">
      {(p) => <History patient={p} />}
    </RecordFrame>
  )
}

function History({ patient: p }: { patient: Patient }) {
  const h = usePatientHistory(p.id)
  return (
    <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-2">
      <HistoryCard title="Past problems" icon={ClipboardList} tone="accent" list={h.pastProblems} />
      <HistoryCard title="Surgical history" icon={Scissors} tone="accent" list={h.surgical} />
      <HistoryCard title="Family history" icon={Users} tone="accent" list={h.family} />
      <HistoryCard title="Social history" icon={HeartHandshake} tone="accent" list={h.social} />
    </div>
  )
}

function HistoryCard({ title, icon, tone, list }: { title: string; icon: LucideIcon; tone: RecordTone; list: HistoryList }) {
  return (
    <SectionCard title={title} icon={icon} tone={tone} count={list.denied ? undefined : list.rows.length}>
      {list.denied ? (
        <RecordEmpty>Your role can't read this.</RecordEmpty>
      ) : list.rows.length === 0 ? (
        <RecordEmpty>Nothing has been charted here yet.</RecordEmpty>
      ) : (
        <RecordRows>
          {list.rows.map((r) => (
            <RecordRow key={r.id} primary={r.title} detail={r.detail} />
          ))}
        </RecordRows>
      )}
    </SectionCard>
  )
}
