/**
 * "See patient" (Vimal, 30 Dec; it replaces "Call"): one click sets the visit to "With doctor" and
 * opens the visit page, from the home and from the queue. MD and APP only (`mayCall`, the server's
 * rule). The page opens once the status is saved, so it never offers to start a visit that has
 * started; when saving fails, the list stays and says why (`useBoard.start`).
 */

import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useOpd } from '../../../shri-health/opd'
import { consultPath } from '../../../shri-health/record'

export function useSeePatient(): { see: (patientId: string) => Promise<void>; starting: string | null } {
  const start = useOpd((s) => s.start)
  const navigate = useNavigate()
  const [starting, setStarting] = useState<string | null>(null)
  const busy = useRef(false)

  async function see(patientId: string) {
    if (busy.current) return // a double click starts one visit
    busy.current = true
    setStarting(patientId)
    try {
      if (!(await start(patientId))) return
      const to = consultPath({ id: patientId })
      if (to) navigate(to)
    } finally {
      busy.current = false
      setStarting(null)
    }
  }
  return { see, starting }
}
