// What a patient's chart reads, started together as soon as the server has let the user open the
// patient. Each part used to ask only when the part before it had answered, so over the internet a
// chart waited for ten round trips, half a second to a second each (dep, 29 Dec).
import { problemsOf } from './history'
import { medicationsFor } from './medications'
import { warmBoard } from './opd'
import { warmPatientScans } from './patientImaging'
import { appointmentsOf, pastNotesFor } from './record'
import { start } from './resource'
import { imagingReportsOf, labResultsOf } from './results'
import { vitalsFor } from './vitals'

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** The tabs' counts on every part of the record; on the Overview, its cards too. Nothing it doesn't show. */
export function warmChart(patientId: string, overview: boolean): void {
  if (!UUID.test(patientId)) return
  start(
    () => pastNotesFor(patientId),
    () => appointmentsOf([], patientId),
    () => labResultsOf(patientId),
    () => imagingReportsOf(patientId),
  )
  if (!overview) return
  start(
    () => vitalsFor(patientId),
    () => problemsOf(patientId),
    () => medicationsFor(patientId),
  )
  warmPatientScans(patientId)
  // The Overview names today's visit from the board (PatientReportCard).
  warmBoard()
}
