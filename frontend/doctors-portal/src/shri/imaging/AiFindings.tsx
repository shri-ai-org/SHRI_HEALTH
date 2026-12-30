/**
 * SHRI_HEALTH: one AI imaging result exactly as the API sends it (D133, D137): the research notice,
 * the acknowledgement that comes before anything is shown, then the finding, its volume, what it may
 * miss, and the model. Used by the imaging viewer and the AI analysis page.
 */

import { useState } from 'react'

import type { ImagingAnalysis } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import { hasPermission } from '../../../shri-health/opd'
import { acknowledgeScanAnalysis } from '../../../shri-health/scanAi'
import { Pill } from '../ui/primitives'

export const NOTICE = 'Research use only, not for diagnosis.'

export function AiFindings({ a, onChanged }: { a: ImagingAnalysis; onChanged: (a: ImagingAnalysis) => void }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  if (a.status === 'queued' || a.status === 'running') return <p className="text-[14px] text-sh-text">The analysis is still running. Result unavailable for now.</p>
  if (a.status === 'failed') return <p className="text-[14px] text-sh-text">Result unavailable. {a.failureReason ?? "The analysis didn't finish."}</p>

  const notice = a.researchUseNotice ?? NOTICE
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
          <span className="font-semibold">{notice}</span> The result and the outline stay hidden until a clinician acknowledges this. Nothing is written to the chart, a note or an order.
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
      <p className="font-semibold text-sh-warn-fg">{notice}</p>
      {card ? (
        <>
          <p className="text-[16px] font-semibold">{card.title}</p>
          <ul className="flex flex-col gap-[2px] text-[15px] tabular-nums">
            {card.lines.map((l) => (
              <li key={l.measure}>{l.text}</li>
            ))}
            {card.largeVesselOcclusion === 'not-assessed' && <li>Large vessel occlusion: not assessed</li>}
          </ul>
          {card.limits.length > 0 && (
            <div>
              <p className="font-semibold text-sh-text-2">What it may miss</p>
              <ul className="list-disc pl-[18px] text-sh-text-2">
                {card.limits.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
          {card.credits.map((t) => (
            <p key={t} className="text-[12px] text-sh-text-2">
              {t}
            </p>
          ))}
        </>
      ) : (
        <p>Result unavailable: this analysis has no findings card.</p>
      )}
      <p className="text-[12px] tabular-nums text-sh-text-2">
        {a.model ? `${a.model.name} ${a.model.version} (${a.model.license})` : 'Model not recorded'}
        {a.precomputed && ' · Precomputed'}
        {` · acknowledged ${formatClinicDateTime(a.acknowledgedAt)}${a.acknowledgedBy ? ` by ${a.acknowledgedBy.displayName}` : ''}`}
      </p>
    </div>
  )
}
