/**
 * SHRI_HEALTH: the top of a hospital-style report, the same for radiology and the lab: the facility's
 * letterhead, then the patient and the order as labelled facts. Only what the report holds is shown.
 */

import type { ReactNode } from 'react'

import type { ReportFacility } from '../../../../src/api/generated/model'
import { formatDate } from '../../../shri-health/format'
import { patient } from '../../../shri-health/kit'
import { cn } from '../lib/cn'

const SEX = { M: 'Male', F: 'Female', O: 'Other' }

/** `+14085550142` as people write it: (408) 555-0142. */
export const phoneText = (phone: string) => phone.replace(/^\+1(\d{3})(\d{3})(\d{4})$/, '($1) $2-$3')

export function Letterhead({ facility: f, performer, compact, children }: { facility?: ReportFacility; performer?: string; compact?: boolean; children: ReactNode }) {
  const name = f?.name ?? performer
  if (compact) {
    return (
      <header className="flex flex-wrap items-end justify-between gap-x-[16px] gap-y-[2px] border-b-2 border-sh-line-strong pb-[8px]">
        <div className="min-w-0">
          {name && <p className="text-[15px]/[1.3] font-semibold">{name}</p>}
          {(f?.address || f?.phone) && (
            <p className="text-[12px]/[1.35] tabular-nums text-sh-text-2">
              {[f.address && `${f.address.lines.join(', ')}, ${f.address.city}, ${f.address.state} ${f.address.postalCode}`, f.phone && phoneText(f.phone)].filter(Boolean).join(' · ')}
            </p>
          )}
        </div>
        {children}
      </header>
    )
  }
  return (
    <header className="border-b-2 border-sh-line-strong pb-[10px] text-center">
      {name && <p className="text-[16px]/[1.3] font-semibold">{name}</p>}
      {f?.address && (
        <p className="text-[12px] text-sh-text-2">
          {f.address.lines.join(', ')}, {f.address.city}, {f.address.state} {f.address.postalCode}
        </p>
      )}
      {f?.phone && <p className="text-[12px] tabular-nums text-sh-text-2">{phoneText(f.phone)}</p>}
      {children}
    </header>
  )
}

/** The patient's facts, then the report's own; one without a value is left out. */
export function ReportFacts({ patientId, rows, className }: { patientId: string; rows: [string, string | undefined][]; className: string }) {
  const p = patient(patientId)
  const facts: [string, string | undefined][] = [
    ['Patient', p.name],
    ['MRN', p.uhid],
    ['Date of birth', p.birthDate && formatDate(p.birthDate)],
    ['Sex', SEX[p.sex]],
    ...rows,
  ]
  return (
    <dl className={cn('grid gap-x-[16px] gap-y-[8px] border-b border-sh-line py-[12px]', className)}>
      {facts.map(([k, v]) =>
        v ? (
          <div key={k} data-fact={k} className="min-w-0">
            <dt className="text-[12px]/[1.3] text-sh-text-2">{k}</dt>
            <dd className="font-medium [overflow-wrap:anywhere]">{v}</dd>
          </div>
        ) : null,
      )}
    </dl>
  )
}
