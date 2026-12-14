/**
 * W17 (#635): the clinician visit workspace, everything for one visit on one screen. Slice 1 is the
 * shell: the patient banner and three columns (chart, visit, assist). Three columns from 1440px;
 * below 1440 the assist column opens as a drawer, and below 1024 the chart column does too. Each
 * column shows the shared "Work in progress" message until its slice lands. Who sees which column
 * is shri-health/visitWorkspace.ts (Vimal's decisions on #635); a hidden part is never an error.
 */

import { BookOpen, FileText, Sparkles, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useParams } from 'react-router-dom'

import { maybeEncounter } from '../../../shri-health/encounter'
import { patientByAnyId } from '../../../shri-health/kit'
import { currentWorkspaceAccess } from '../../../shri-health/visitWorkspace'

import { WorkInProgressPanel } from '../app/WorkInProgressPage'
import { PatientBanner } from '../record/PatientBanner'
import { Card, Icon } from '../ui/primitives'

const WHY = {
  chart: 'Vitals, problems, medications, allergies, results, imaging and previous notes will appear here.',
  visit: 'The note, orders, prescriptions and plan for this visit will appear here.',
  assist: 'The AI copilot, to-do notes, care gaps and the stroke flowsheet will appear here.',
}

type Side = 'chart' | 'assist'

export function VisitWorkspacePage() {
  const { id } = useParams()
  const access = currentWorkspaceAccess()
  const encounter = maybeEncounter(id)
  const patient = encounter ? patientByAnyId(encounter.patientId) : undefined
  const [drawer, setDrawer] = useState<Side | null>(null)

  if (!access) return <Notice text="The visit workspace isn’t available for your role." />
  if (!encounter || !patient) return <Notice text="No visit at this address." />

  const chart = (
    <Column title="Chart" icon={BookOpen} note={access.chartReadOnly ? 'Read-only' : undefined}>
      <WorkInProgressPanel why={WHY.chart} />
    </Column>
  )
  const assist = (
    <Column title="Assist" icon={Sparkles}>
      <WorkInProgressPanel why={WHY.assist} />
    </Column>
  )

  // Without the visit column (MA) the chart is the whole screen, at every width.
  if (!access.visit)
    return (
      <div className="flex flex-col gap-[16px] pb-[8px]" data-visit-workspace="">
        <PatientBanner patient={patient} />
        {chart}
      </div>
    )

  return (
    <div className="flex flex-col gap-[16px] pb-[8px]" data-visit-workspace="">
      <PatientBanner patient={patient} />
      <div className="flex flex-wrap gap-[8px] min-[1440px]:hidden">
        <DrawerButton label="Chart" icon={BookOpen} className="min-[1024px]:hidden" onClick={() => setDrawer('chart')} />
        {access.assist && <DrawerButton label="Assist" icon={Sparkles} onClick={() => setDrawer('assist')} />}
      </div>
      <div
        className={
          access.assist
            ? 'grid grid-cols-1 gap-[16px] min-[1024px]:grid-cols-[280px_minmax(0,1fr)] min-[1440px]:grid-cols-[280px_minmax(0,1fr)_320px]'
            : 'grid grid-cols-1 gap-[16px] min-[1024px]:grid-cols-[280px_minmax(0,1fr)]'
        }
      >
        <div className="hidden min-w-0 min-[1024px]:block">{chart}</div>
        <Column title="Visit" icon={FileText}>
          <WorkInProgressPanel why={WHY.visit} />
        </Column>
        {access.assist && <div className="hidden min-w-0 min-[1440px]:block">{assist}</div>}
      </div>
      {drawer && (
        <Drawer label={drawer === 'chart' ? 'Chart' : 'Assist'} onClose={() => setDrawer(null)}>
          {drawer === 'chart' ? chart : assist}
        </Drawer>
      )}
    </div>
  )
}

function Column({ title, icon, note, children }: { title: string; icon: typeof BookOpen; note?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0">
      <Card>
        <header className="mb-[10px] flex items-center gap-[10px]">
          <span className="inline-flex size-[32px] items-center justify-center rounded-full bg-sh-inner text-sh-text-2" aria-hidden="true">
            <Icon icon={icon} size={16} />
          </span>
          <h2 className="text-[17px] font-medium text-sh-text">{title}</h2>
          {note && <span className="ml-auto text-[13px] text-sh-text-2">{note}</span>}
        </header>
        {children}
      </Card>
    </section>
  )
}

function DrawerButton({ label, icon, className, onClick }: { label: string; icon: typeof BookOpen; className?: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex min-h-[44px] items-center gap-[8px] rounded-full bg-sh-card px-[16px] text-[14px] font-semibold text-sh-text ${className ?? ''}`}
    >
      <Icon icon={icon} size={16} />
      {label}
    </button>
  )
}

/** A side drawer for a column the width can't hold: Esc or Close shuts it, focus goes in and back. */
function Drawer({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const panel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    panel.current?.focus()
    return () => opener?.focus()
  }, [])
  return (
    <div className="fixed inset-0 z-40">
      <button type="button" aria-hidden="true" tabIndex={-1} className="absolute inset-0 bg-sh-scrim" onClick={onClose} />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onKeyDown={(ev) => {
          if (ev.key === 'Escape') onClose()
        }}
        className="absolute inset-y-0 right-0 flex w-[min(360px,calc(100vw-32px))] flex-col gap-[12px] overflow-y-auto bg-sh-surface p-[16px] shadow-xl"
      >
        <button type="button" onClick={onClose} className="inline-flex min-h-[44px] items-center gap-[6px] self-end rounded-full px-[12px] text-[14px] font-semibold text-sh-text-2 hover:text-sh-text">
          <Icon icon={X} size={16} />
          Close {label.toLowerCase()}
        </button>
        {children}
      </div>
    </div>
  )
}

function Notice({ text }: { text: string }) {
  return (
    <Card className="max-w-[640px]">
      <p className="text-[14px] text-sh-text-2">{text}</p>
    </Card>
  )
}
