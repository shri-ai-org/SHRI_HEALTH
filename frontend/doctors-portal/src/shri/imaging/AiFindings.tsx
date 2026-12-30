/**
 * SHRI_HEALTH: one AI imaging result exactly as the API sends it (D133, D137): the research notice,
 * the acknowledgement that comes before anything is shown, then the finding and its volume. Models and
 * credits are on the Credits page. Used by the imaging viewer and the AI analysis page.
 */

import { useState } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { hasPermission } from '../../../shri-health/opd'
import { acknowledgeScanAnalysis } from '../../../shri-health/scanAi'
import { AI_NOTICE, AiNotice } from '../ui/AiNotice'
import { Pill } from '../ui/primitives'

export function AiFindings({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  if (a.status === 'queued' || a.status === 'running') return <p className="text-[14px] text-sh-text">The analysis is still running. Result unavailable for now.</p>
  if (a.status === 'failed') return <p className="text-[14px] text-sh-text">Result unavailable. {a.failureReason ?? "The analysis didn't finish."}</p>

  if (!a.acknowledgedAt) {
    const acknowledge = async () => {
      setBusy(true)
      setFailed(false)
      try {
        onChanged(await acknowledgeScanAnalysis(a.id))
      } catch {
        setFailed(true)
      } finally {
        setBusy(false)
      }
    }
    return (
      <div role="note" className="flex flex-col gap-[8px] rounded-[12px] border border-sh-warn bg-sh-warn-bg px-[12px] py-[10px] text-[13px]/[1.5] text-sh-text">
        <p>
          <span className="font-semibold">{AI_NOTICE}</span> The result and the outline stay hidden until a clinician acknowledges this. Nothing is written to the chart, a note or an order.
        </p>
        {hasPermission('imaging-analyses:create') ? (
          <Pill size="sm" variant="primary" className="self-start" disabled={busy} onClick={() => void acknowledge()}>
            {busy ? 'Saving…' : 'I understand: show the result'}
          </Pill>
        ) : (
          <p className="text-sh-text-2">A doctor acknowledges it first; then the result shows here.</p>
        )}
        {failed && <p role="alert">The acknowledgement could not be saved. Try again.</p>}
      </div>
    )
  }
  const card = a.findingsCard
  return (
    <div className="flex flex-col gap-[8px] text-[13px]/[1.5] text-sh-text">
      <AiNotice />
      {card ? (
        <>
          <p className="text-[16px] font-semibold">{card.title}</p>
          <ul className="flex flex-col gap-[2px] text-[15px] tabular-nums">
            {card.lines.map((l) => (
              <li key={l.measure}>{l.text}</li>
            ))}
            {card.largeVesselOcclusion === 'not-assessed' && <li>Large vessel occlusion: not assessed</li>}
          </ul>
        </>
      ) : (
        <p>Result unavailable: this analysis has no findings card.</p>
      )}
    </div>
  )
}
