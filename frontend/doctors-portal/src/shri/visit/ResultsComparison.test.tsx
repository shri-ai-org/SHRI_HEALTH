import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { ResultsComparison as Grid } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { forgetAll } from '../../../shri-health/resource'
import { cellText, columnDay, mergeComparison, resultsComparisonOn } from '../../../shri-health/resultsComparison'

import { ResultsComparison } from './ResultsComparison'

const api = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../../../src/api/generated/endpoints/orders/orders', async (actual) => ({ ...(await actual<object>()), getResultsComparison: api.get }))

const LOINC = 'http://loinc.org'
const hgb = { system: LOINC, code: '718-7', display: 'Hemoglobin' }
const page1: Grid = {
  patientId: 'p1',
  columns: [
    { key: 'c1', collectedOn: '2026-12-20', collectedAt: '2026-12-20T17:00:00Z' },
    { key: 'c2', collectedOn: '2026-11-02', collectedAt: '2026-11-02T17:00:00Z' },
  ],
  groups: [
    {
      group: 'hematology',
      label: 'Hematology',
      rows: [
        {
          code: hgb,
          unit: 'g/dL',
          referenceRange: { low: { value: 12, unit: 'g/dL' }, high: { value: 16, unit: 'g/dL' } },
          cells: [
            { columnKey: 'c1', reportId: 'r1', value: { value: 10.1, unit: 'g/dL' }, interpretation: 'L', moreOnDay: 1 },
            { columnKey: 'c2', reportId: 'r2', value: { value: 101, unit: 'g/L' }, unitDiffers: true, status: 'corrected' },
          ],
        },
      ],
    },
    {
      group: 'imaging',
      label: 'Imaging',
      rows: [{ code: { system: LOINC, code: '24725-4', display: 'CT head' }, cells: [{ columnKey: 'c2', reportId: 'r3', impression: 'No acute hemorrhage.', imageCount: 2 }] }],
    },
  ],
  nextColumns: 'cur2',
}
const page2: Grid = {
  patientId: 'p1',
  columns: [{ key: 'c3', collectedOn: '2026-09-01', collectedAt: '2026-09-01T17:00:00Z' }],
  groups: [{ group: 'hematology', label: 'Hematology', rows: [{ code: hgb, unit: 'g/dL', cells: [{ columnKey: 'c3', reportId: 'r4', value: { value: 7.2, unit: 'g/dL' }, interpretation: 'LL' }] }] }],
}

beforeEach(() => {
  forgetAll()
  api.get.mockReset().mockImplementation(async (_p: string, params: { before?: string }) => ({ status: 200, data: params.before ? page2 : page1 }))
})
afterEach(cleanup)

describe('results comparison rules', () => {
  it('is off unless the build turns it on', () => {
    expect(resultsComparisonOn({})).toBe(false)
    expect(resultsComparisonOn({ VITE_FEATURE_RESULTS_COMPARISON: 'on' })).toBe(true)
  })
  it('merges an earlier page by row, after the newer columns', () => {
    const m = mergeComparison(page1, page2)
    expect(m.columns.map((c) => c.key)).toEqual(['c1', 'c2', 'c3'])
    expect(m.groups[0].rows[0].cells.map((c) => c.columnKey)).toEqual(['c1', 'c2', 'c3'])
    expect(page1.groups[0].rows[0].cells).toHaveLength(2)
    expect(m.nextColumns).toBeUndefined()
  })
  it('shows a unit only when it differs, never converted, and the lab’s flag', () => {
    expect(cellText(page1.groups[0].rows[0].cells[1])).toEqual({ value: '101 g/L', code: undefined, flag: undefined, tone: undefined })
    expect(cellText(page2.groups[0].rows[0].cells[0])).toMatchObject({ value: '7.2', tone: 'crit' })
    const d = columnDay('2026-12-20')
    expect([d.getMonth(), d.getDate()]).toEqual([11, 20])
  })
})

describe('ResultsComparison', () => {
  it('shows the grid, filters a group in one tap and reads earlier dates', async () => {
    render(<ResultsComparison patientId="p1" />)
    const table = await screen.findByRole('table')
    expect(within(table).getByRole('rowheader', { name: /Hemoglobin/ })).toBeTruthy()
    expect(within(table).getByText('↓ Low')).toBeTruthy()
    expect(within(table).getByText('other unit')).toBeTruthy()
    expect(within(table).getByText('+1 more')).toBeTruthy()
    expect(within(table).getByText('No acute hemorrhage.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: 'Imaging' }))
    expect(screen.queryByRole('rowheader', { name: /Hemoglobin/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'All groups' }))

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Earlier dates' })))
    expect(await screen.findByText('↓↓ Critical low')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Earlier dates' })).toBeNull()
    expect(api.get).toHaveBeenLastCalledWith('p1', { columns: 8, before: 'cur2' })
  })

  it('says so when there is nothing to compare', async () => {
    api.get.mockResolvedValue({ status: 200, data: { patientId: 'p1', columns: [], groups: [] } })
    render(<ResultsComparison patientId="p1" />)
    expect(await screen.findByText('No final results to compare yet.')).toBeTruthy()
  })

  it('tells a role without results:read that it can’t read them', async () => {
    api.get.mockRejectedValue(new ApiError({ type: 'x', title: 'Forbidden', status: 403, code: 'permission-denied', requestId: 'r' }))
    render(<ResultsComparison patientId="p1" />)
    expect(await screen.findByText('Your role can’t read test results.')).toBeTruthy()
  })

  it('offers Try again after a failed read', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    api.get.mockRejectedValueOnce(new Error('offline'))
    render(<ResultsComparison patientId="p1" />)
    expect(await screen.findByText('The results could not be loaded.')).toBeTruthy()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Try again' })))
    expect(await screen.findByRole('table')).toBeTruthy()
  })
})
