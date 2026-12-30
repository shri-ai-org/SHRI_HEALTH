// SHRI_HEALTH data layer: the patient search overlay (src/shri/overlays/PatientSearch.tsx) over
// POST /patients/search (D13: the query goes in the body, never the URL) and, before anything is
// typed, today's patients from the staff status board (no all-patients list, D65).
//
// What the one box asks (D117): a full 10-digit US phone is an exact phone search; anything else
// is what was typed (`query`), from the first letter: every word matches the start of a name or
// of the MRN.
// Field mapping, the screen's Patient ⇐ PatientSummary: id ⇐ id, name ⇐ given + family,
// uhid ⇐ mrn (the practice's record number, D41), age ⇐ birthDate, sex ⇐ gender, bed ⇐ none.
import { useEffect, useState } from 'react'

import type { Patient, Payer } from '@/data/kit'

import { getPatientSummaries, searchPatients } from '../../src/api/generated/endpoints/patients/patients'
import type { PatientSearchRequestCriteria, PatientSummary } from '../../src/api/generated/model'

import { phoneE164 } from '../../src/lib/usInputFormat'
import { useBoard, userFacility } from './opd'
import { clinicNow } from './format'
import { listAppointments } from '../../src/api/generated/endpoints/scheduling/scheduling'

const dayKey = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/** The patients booked at the user's facility in the last 31 days, most recent first (one D62 window). */
async function recentPatientIds(): Promise<string[]> {
  const facility = await userFacility()
  if (!facility) return []
  const today = clinicNow()
  const from = new Date(today)
  from.setDate(from.getDate() - 30)
  const res = await listAppointments({ facilityId: facility.id, dateFrom: dayKey(from), dateTo: dayKey(today), limit: 100 })
  // A role that may not read appointments simply has no recent list; any other failure is shown (live test 28 Dec).
  if (res.status === 403) return []
  if (res.status !== 200) throw new Error(`appointments ${res.status}`)
  return [...new Set([...res.data.items].sort((a, b) => (a.startAt < b.startAt ? 1 : -1)).map((a) => a.patient.id))]
}

const DEBOUNCE_MS = 250

function ageOn(birthDate: string | undefined, on: Date): number {
  if (!birthDate) return 0
  const [y, m, d] = birthDate.split('-').map(Number)
  const age = on.getFullYear() - y
  return on.getMonth() + 1 < m || (on.getMonth() + 1 === m && on.getDate() < d) ? age - 1 : age
}

export function fromSummary(s: PatientSummary): Patient {
  // The screen's shape, with what a summary carries; the rest stays empty (as shri-health/kit.ts).
  return {
    id: s.id,
    name: [...(s.name.given ?? []), s.name.family].filter(Boolean).join(' '),
    age: ageOn(s.birthDate, new Date()),
    sex: s.gender === 'male' ? 'M' : s.gender === 'female' ? 'F' : 'O',
    uhid: s.mrn,
    scenario: '',
    payer: 'None yet' as Payer,
    abha: null,
    abhaStatus: 'Not linked',
    allergies: [],
    bed: null,
    facilityCode: '',
  }
}

/** The search the typed text asks for, or null before anything is typed. */
export function criteriaFor(query: string): PatientSearchRequestCriteria | null {
  const q = query.trim()
  if (!q) return null
  // A whole U.S. number by the shared phone rules (src/lib/usInputFormat.ts); anything else, a
  // date of birth included, goes as the typed text, which the server reads (D117).
  const digits = q.replace(/\D/g, '')
  const phone = /^[+\d\s().-]+$/.test(q) && (digits.length === 10 || (digits.length === 11 && digits.startsWith('1'))) ? phoneE164(q) : null
  return phone ? { phone } : { query: q }
}

/** Today's patients (from the status board), or the search's matches once enough is typed. */
export function usePatientMatches(query: string): Patient[] {
  return usePatientSearch(query).rows
}

/**
 * The same, plus whether the last call failed and a way to try again. A failed call is shown as an
 * error, never as "No patients today" (live test 28 Dec: the empty box said so while 10 were booked).
 */
export function usePatientSearch(query: string): { rows: Patient[]; loading: boolean; failed: boolean; retry: () => void } {
  const boardIds = useBoard((s) => [...new Set(s.items.map((i) => i.patient?.id).filter((id): id is string => Boolean(id)))].join(','))
  const [rows, setRows] = useState<Patient[]>([])
  const [failed, setFailed] = useState(false)
  // Which text the rows answer; null before the first answer, so nothing is ever "empty" while it loads.
  const [answered, setAnswered] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    const criteria = criteriaFor(query)
    const run = async (): Promise<Patient[]> => {
      if (query.trim() === '') {
        if (useBoard.getState().items.length === 0) await useBoard.getState().load().catch(() => undefined)
        // Today's board first, then the clinic's recent patients (booked in the last 31 days, D65).
        const ids = [...new Set([...(boardIds ? boardIds.split(',') : []), ...(await recentPatientIds())])]
        if (ids.length === 0) return []
        const res = await getPatientSummaries({ patientIds: ids.slice(0, 8) })
        if (res.status !== 200) throw new Error(`summaries ${res.status}`)
        return res.data.items.map(fromSummary)
      }
      if (!criteria) return []
      const res = await searchPatients({ criteria, limit: 10 })
      if (res.status !== 200) throw new Error(`search ${res.status}`)
      return res.data.items.map(fromSummary)
    }
    const t = window.setTimeout(() => {
      run()
        .then((found) => {
          if (!live) return
          setRows(found)
          setFailed(false)
          setAnswered(query)
        })
        .catch(() => {
          if (!live) return
          setRows([])
          setFailed(true)
          setAnswered(query)
        })
    }, query.trim() === '' ? 0 : DEBOUNCE_MS)
    return () => {
      live = false
      window.clearTimeout(t)
    }
  }, [query, boardIds, attempt])

  const retry = () => {
    setAnswered(null)
    setFailed(false)
    setAttempt((n) => n + 1)
  }
  return { rows, loading: answered !== query, failed, retry }
}
