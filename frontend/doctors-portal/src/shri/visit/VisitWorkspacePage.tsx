/**
 * W17 (#635): the clinician visit workspace, everything for one visit on one screen. Slice 1 is the
 * shell, on the portal's ScreenFrame (patient banner, offline strip, header and the sticky action
 * bar where Wrap up and Sign & finish will go) with three columns: chart, visit and assist. Three
 * columns from 1440px; below 1440 the assist column opens as a drawer, and below 1024 the chart
 * column does too. Each column shows the shared "Work in progress" message until its slice lands.
 * Who sees which column is shri-health/visitWorkspace.ts (Vimal's decisions on #635); a hidden part
 * is never an error.
 */

import { AnimatePresence, motion } from 'framer-motion'
import { BookOpen, FileText, Sparkles, X } from 'lucide-react'
import { Suspense, useEffect, useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { maybeEncounter } from '../../../shri-health/encounter'
import { patientByAnyId } from '../../../shri-health/kit'
import { previousNotesOn } from '../../../shri-health/previousNotes'
import { consultationV2On, currentWorkspaceAccess, type WorkspaceAccess } from '../../../shri-health/visitWorkspace'
import { signAndFinishVisit, startVisit, unavailableReason, useVisitWorkspace, wrapUpVisit } from '../../../shri-health/visitWorkspaceData'
import type { VisitAction } from '../../../shri-health/visitState'

import { ScreenFrame } from '../app/ScreenFrame'
import { WorkInProgressPanel } from '../app/WorkInProgressPage'
import { cn } from '../lib/cn'
import { useDrawerFrame } from '../ui/frames'
import { useFocusTrap } from '../ui/hooks'
import { useModalLayer } from '../ui/layers'
import { Card, Icon } from '../ui/primitives'
import { Scrim } from '../ui/Scrim'

import { ConsultationLayout } from './ConsultationLayout'
import { SidePanel, SidePanelProvider, useSidePanel } from './SidePanel'
import { StrokeFlowsheet } from './StrokeFlowsheet'
import { VisitChartResults } from './VisitChartResults'
import { VisitChartScans } from './VisitChartScans'
import { VisitNote } from './VisitNote'
import { VisitPreviousNotes } from './VisitPreviousNotes'
import { VisitStateBar } from './VisitStateBar'
import { VisitTabs, type VisitTabKey } from './VisitTabs'

/** The consultation's screen in the registry: the workspace is where that visit now happens. */
const SCREEN_ID = 'S-06-03'

const WHY = {
  chart: 'Vitals, problems, medications, allergies, imaging and previous notes will appear here.',
  assist: 'The AI copilot, to-do notes and care gaps will appear here.',
}

type Side = 'chart' | 'assist'

/** MD and APP use all four visit tabs (the visit column is theirs only, D 7693863660 as amended). */
const ALL_TABS: VisitTabKey[] = ['note', 'orders', 'rx', 'plan']

export function VisitWorkspacePage() {
  const { id } = useParams()
  // Keyed by the encounter: opening another visit starts from nothing, so no part of one patient's
  // visit (the bar's state, its blockers, the open side panel, the tab, a notice) is ever kept for
  // the next, or brought back on return (Vimal, #635, 7738707728).
  return (
    <SidePanelProvider key={id}>
      <Workspace id={id} />
    </SidePanelProvider>
  )
}

function Workspace({ id }: { id: string | undefined }) {
  const access = currentWorkspaceAccess()
  const encounter = maybeEncounter(id)
  const patient = encounter ? patientByAnyId(encounter.patientId) : undefined
  const [drawer, setDrawer] = useState<Side | null>(null)

  if (!access) return <Notice text="The visit workspace isn’t available for your role." />
  if (!encounter || !patient) return <Notice text="No visit at this address." />
  const bar = <StateBar encounterId={encounter.id} access={access} />

  const chart = (
    <Column title="Chart" icon={BookOpen} note={access.chartReadOnly ? 'Read-only' : undefined}>
      <div className="flex flex-col gap-[16px]">
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading test results…</p>}>
          {/* A result opened from the drawer shows in the side panel, so the drawer closes. */}
          <VisitChartResults patient={patient} onOpened={() => setDrawer(null)} />
        </Suspense>
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading scans…</p>}>
          <VisitChartScans patient={patient} onOpened={() => setDrawer(null)} />
        </Suspense>
        {previousNotesOn() && <VisitPreviousNotes patientId={encounter.patientId} encounterId={encounter.id} onOpened={() => setDrawer(null)} />}
        <WorkInProgressPanel why={WHY.chart} />
      </div>
    </Column>
  )
  const assist = (
    <Column title="Assist" icon={Sparkles}>
      <div className="flex flex-col gap-[16px]">
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the stroke flowsheet…</p>}>
          <StrokeFlowsheet patientId={encounter.patientId} encounterId={encounter.id} />
        </Suspense>
        <WorkInProgressPanel why={WHY.assist} />
      </div>
    </Column>
  )

  // Without the visit column (RN and MA: the Waiting state and the chart) the chart is the whole
  // screen, at every width.
  if (!access.visit)
    return (
      <ScreenFrame screenId={SCREEN_ID} patient={patient} heading="Visit" actionBar={bar}>
        <div data-visit-workspace="">{chart}</div>
      </ScreenFrame>
    )

  // Stage 2 (#635): one page for the whole visit, behind VITE_FEATURE_CONSULTATION_V2.
  if (consultationV2On())
    return (
      <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the visit…</p>}>
        <ConsultationLayout
          encounterId={encounter.id}
          patient={patient}
          access={access}
          visit={(signed) => (
            <VisitWithPanel>
              <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the note…</p>}>
                <VisitNote encounter={encounter} patient={patient} onePage={access.finish} locked={signed} />
              </Suspense>
            </VisitWithPanel>
          )}
        />
      </Suspense>
    )

  const drawerButtons = (
    <div className="flex flex-wrap gap-[8px] min-[1440px]:hidden">
      <DrawerButton label="Chart" icon={BookOpen} className="min-[1024px]:hidden" onClick={() => setDrawer('chart')} />
      {access.assist && <DrawerButton label="Assist" icon={Sparkles} onClick={() => setDrawer('assist')} />}
    </div>
  )

  return (
    <ScreenFrame screenId={SCREEN_ID} patient={patient} heading="Visit" actions={drawerButtons} actionBar={bar}>
      <div
        data-visit-workspace=""
        className={
          access.assist
            ? 'grid grid-cols-1 gap-[16px] min-[1024px]:grid-cols-[280px_minmax(0,1fr)] min-[1440px]:grid-cols-[280px_minmax(0,1fr)_320px]'
            : 'grid grid-cols-1 gap-[16px] min-[1024px]:grid-cols-[280px_minmax(0,1fr)]'
        }
      >
        <div className="hidden min-w-0 min-[1024px]:block">{chart}</div>
        <Column title="Visit" icon={FileText}>
          <VisitWithPanel>
            <VisitTabs
              available={ALL_TABS}
              panels={{
                note: (
                  <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the note…</p>}>
                    <VisitNote encounter={encounter} patient={patient} />
                  </Suspense>
                ),
              }}
            />
          </VisitWithPanel>
        </Column>
        {access.assist && <div className="hidden min-w-0 min-[1440px]:block">{assist}</div>}
      </div>
      <AnimatePresence>
        {drawer && (
          <Drawer key={drawer} label={drawer === 'chart' ? 'Chart' : 'Assist'} onClose={() => setDrawer(null)}>
            {drawer === 'chart' ? chart : assist}
          </Drawer>
        )}
      </AnimatePresence>
    </ScreenFrame>
  )
}

/**
 * The visit's tabs, with the side panel beside them when an item is open and the column is wide
 * enough (from 880 px of its own width); below that, the panel sits above the tabs.
 */
function VisitWithPanel({ children }: { children: ReactNode }) {
  const { current } = useSidePanel()
  return (
    <div className="@container">
      <div className={cn('grid grid-cols-1 gap-[16px]', current && '@min-[880px]:grid-cols-[minmax(0,1fr)_minmax(0,360px)]')}>
        <div className={cn('min-w-0', current && 'order-2 @min-[880px]:order-1')}>{children}</div>
        <div className={cn('min-w-0', current ? 'order-1 @min-[880px]:order-2' : 'hidden')}>
          <SidePanel />
        </div>
      </div>
    </div>
  )
}

/** The visit-state bar on the live W17 endpoints: the visit's state comes from the server; Start
 *  consultation, Wrap up and Sign & finish call them; Next patient goes back to My Day, where the
 *  next patient is waiting. A failed action says why under the bar. */
function StateBar({ encounterId, access }: { encounterId: string; access: WorkspaceAccess }) {
  const ws = useVisitWorkspace(encounterId)
  const navigate = useNavigate()
  const [blockers, setBlockers] = useState<string[]>([])
  const [notice, setNotice] = useState('')

  async function onAction(action: VisitAction): Promise<boolean> {
    setNotice('')
    if (action === 'next') {
      navigate('/')
      return true
    }
    const result =
      action === 'start'
        ? await startVisit(encounterId)
        : action === 'wrap-up'
          ? await wrapUpVisit(encounterId)
          : action === 'sign'
            ? await signAndFinishVisit(encounterId, ws.draftNote?.id)
            : { ok: false as const, message: '' }
    if (!result.ok) {
      setNotice(result.message)
      return false
    }
    if (action === 'wrap-up' && result.value && 'blockers' in result.value) setBlockers(result.value.blockers)
    if (action === 'sign') setBlockers([])
    return true
  }

  return (
    <div className="flex w-full flex-col gap-[6px]">
      <VisitStateBar
        initial={ws.visitState}
        allowed={{ start: access.start, document: access.visit, finish: access.finish }}
        onAction={onAction}
        unavailable={unavailableReason(ws)}
        blockers={blockers}
      />
      {notice && (
        <p role="status" className="text-[14px] text-sh-text-2">
          {notice}
        </p>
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

/** A column the width can't hold, as the portal's other drawers are: its drawer frame (a bottom
 *  sheet on a phone), a focus trap that keeps Tab inside and gives the focus back on close, its
 *  place in the layer stack, and Esc or Close to shut it. */
function Drawer({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const frame = useDrawerFrame(360)
  const ref = useFocusTrap<HTMLElement>(true)
  useModalLayer(ref, true)

  // While it is open this drawer owns Esc.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      onClose()
    }
    document.addEventListener('keydown', onKey, true)
    return () => document.removeEventListener('keydown', onKey, true)
  }, [onClose])

  return (
    <>
      <Scrim onClick={onClose} className="z-55" />
      <motion.aside
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        variants={frame.variants}
        initial="hidden"
        animate="shown"
        exit="exit"
        style={frame.style}
        className={cn('z-56 flex flex-col gap-[12px] overflow-y-auto bg-sh-surface p-[16px] text-sh-text', frame.className)}
      >
        <button type="button" onClick={onClose} className="inline-flex min-h-[44px] items-center gap-[6px] self-end rounded-full px-[12px] text-[14px] font-semibold text-sh-text-2 hover:text-sh-text">
          <Icon icon={X} size={16} />
          Close {label.toLowerCase()}
        </button>
        {children}
      </motion.aside>
    </>
  )
}

function Notice({ text }: { text: string }) {
  return (
    <Card className="max-w-[640px]">
      <p className="text-[14px] text-sh-text-2">{text}</p>
    </Card>
  )
}
