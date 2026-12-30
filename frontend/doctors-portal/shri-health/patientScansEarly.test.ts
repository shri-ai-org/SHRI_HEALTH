import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const list = vi.fn((..._a: unknown[]) => Promise.resolve({ status: 200, data: { items: [] } }))
vi.mock('../../src/api/generated/endpoints/imaging/imaging', () => ({ getImagingStudy: vi.fn(), listPatientImagingStudies: (...a: unknown[]) => list(...a), listImagingAnalyses: vi.fn() }))

import { usePatientScans, warmPatientScans } from './patientImaging'

describe('scans asked for early', () => {
  it('the panel takes the read already on its way, and asks again only on request', async () => {
    warmPatientScans('p1')
    warmPatientScans('p1')
    const { result } = renderHook(() => usePatientScans('p1'))
    await waitFor(() => expect(result.current.read.state).toBe('ready'))
    expect(list).toHaveBeenCalledTimes(1)
    await act(() => result.current.again())
    expect(list).toHaveBeenCalledTimes(2)
  })
})
