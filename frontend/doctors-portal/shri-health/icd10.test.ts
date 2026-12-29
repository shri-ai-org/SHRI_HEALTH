import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const searchCodes = vi.fn(async () => ({ data: { items: [{ code: 'M54.50', display: 'Low back pain, unspecified', billable: true }] } }))
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({ searchCodes: (...args: unknown[]) => searchCodes(...(args as [])) }))

const { useSearchIcd } = await import('./icd10')

// Live test 28 Dec (Vimal 8146244042): the search offered M54.5, a non-billable header code.
describe('diagnosis search', () => {
  it('asks the server for billable codes only, so every code offered can be added', async () => {
    const { result } = renderHook(() => useSearchIcd('low back pain'))
    await waitFor(() => expect(result.current).toHaveLength(1))
    expect(searchCodes).toHaveBeenCalledWith(expect.objectContaining({ system: 'icd-10-cm', q: 'low back pain', billableOnly: true }))
    expect(result.current[0]).toMatchObject({ code: 'M54.50', leaf: true })
  })
})
