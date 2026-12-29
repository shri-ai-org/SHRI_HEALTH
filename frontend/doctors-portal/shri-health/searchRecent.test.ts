import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Live test 28 Dec: the empty search box said "No patients today" while 10 were booked. A failed
// call must show as an error, not as an empty list. Synthetic data only.
const listAppointments = vi.fn()
const getPatientSummaries = vi.fn()
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', () => ({ listAppointments: (...a: unknown[]) => listAppointments(...a) }))
vi.mock('../../src/api/generated/endpoints/patients/patients', () => ({
  getPatientSummaries: (...a: unknown[]) => getPatientSummaries(...a),
  searchPatients: vi.fn(),
}))
vi.mock('./opd', () => {
  const state = { items: [] as unknown[], load: () => Promise.resolve() }
  const useBoard = Object.assign((pick: (s: typeof state) => unknown) => pick(state), { getState: () => state })
  return { useBoard, userFacility: () => Promise.resolve({ id: 'f1' }) }
})

const { usePatientSearch } = await import('./search')

const summary = { id: 'p1', name: { given: ['Avery401'], family: 'Example118' }, birthDate: '1990-04-12', gender: 'female', mrn: 'SMP-000001' }

describe('usePatientSearch: today and recent', () => {
  beforeEach(() => {
    listAppointments.mockReset()
    getPatientSummaries.mockReset()
  })

  it('lists the recent patients', async () => {
    listAppointments.mockResolvedValue({ status: 200, data: { items: [{ startAt: '2026-12-28T17:00:00Z', patient: { id: 'p1' } }] } })
    getPatientSummaries.mockResolvedValue({ status: 200, data: { items: [summary] } })
    const { result } = renderHook(() => usePatientSearch(''))
    await waitFor(() => expect(result.current.rows.map((p) => p.name)).toEqual(['Avery401 Example118']))
    expect(result.current.failed).toBe(false)
  })

  it('says it failed when the appointments call fails, and Try again runs it again', async () => {
    listAppointments.mockResolvedValueOnce({ status: 500, data: {} })
    const { result } = renderHook(() => usePatientSearch(''))
    await waitFor(() => expect(result.current.failed).toBe(true))
    expect(result.current.rows).toEqual([])
    listAppointments.mockResolvedValueOnce({ status: 200, data: { items: [{ startAt: '2026-12-28T17:00:00Z', patient: { id: 'p1' } }] } })
    getPatientSummaries.mockResolvedValue({ status: 200, data: { items: [summary] } })
    act(() => result.current.retry())
    // Trying again loads: neither the old error nor an empty list.
    expect(result.current).toMatchObject({ loading: true, failed: false })
    await waitFor(() => expect(result.current.rows).toHaveLength(1))
    expect(result.current).toMatchObject({ loading: false, failed: false })
  })

  it('says it failed when the patient summaries call fails', async () => {
    listAppointments.mockResolvedValue({ status: 200, data: { items: [{ startAt: '2026-12-28T17:00:00Z', patient: { id: 'p1' } }] } })
    getPatientSummaries.mockResolvedValue({ status: 500, data: {} })
    const { result } = renderHook(() => usePatientSearch(''))
    await waitFor(() => expect(result.current.failed).toBe(true))
  })

  it('treats a 403 on appointments as no recent list, not an error', async () => {
    listAppointments.mockResolvedValue({ status: 403, data: {} })
    const { result } = renderHook(() => usePatientSearch(''))
    await waitFor(() => expect(listAppointments).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(result.current.failed).toBe(false)
    expect(result.current.rows).toEqual([])
  })

  it('is loading until the first answer, so the box never says there is nobody first', async () => {
    let answer: (v: unknown) => void = () => undefined
    listAppointments.mockReturnValue(new Promise((r) => (answer = r)))
    const { result } = renderHook(() => usePatientSearch(''))
    await new Promise((r) => setTimeout(r, 20))
    expect(result.current).toMatchObject({ rows: [], loading: true, failed: false })
    await act(async () => answer({ status: 200, data: { items: [] } }))
    await waitFor(() => expect(result.current.loading).toBe(false))
  })
})
