/**
 * The ways into a visit when the Stage 2 visit page is on (#635 Stage 2 "Entry": "never a bare
 * note page"; Vimal, 22 Dec). ShriApp mounts these only with consultationPageOn().
 */
import type { ReactNode } from 'react'
import { Navigate, useLocation, useParams, useSearchParams } from 'react-router-dom'

import { encounterOfToday } from '../../../shri-health/opd'
import { workspacePath } from '../../../shri-health/visitWorkspace'

/** The old note address of an outpatient visit: one hop to the visit page, keeping the hash. */
export function NoteToVisitPage() {
  const { id = '' } = useParams()
  const { hash } = useLocation()
  return <Navigate replace to={`${workspacePath(id)}${hash}`} />
}

/** A patient's page: a patient with a visit today (the status board) opens that visit's page,
 *  overview and visit together; `?view=record`, or no visit today, shows the record. */
export function PatientEntry({ record }: { record: ReactNode }) {
  const { id = '' } = useParams()
  const [params] = useSearchParams()
  const today = params.get('view') === 'record' ? undefined : encounterOfToday(id)
  if (today) return <Navigate replace to={workspacePath(today)} />
  return <>{record}</>
}
