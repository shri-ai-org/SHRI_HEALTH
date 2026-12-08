import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { HistorySearchFilter } from '../../../../src/api/generated/model'
import { CriteriaChips, formatDay, labLabel, noMatchesText, withoutChip } from './CriteriaChips'

// The history-search filter as chips (D125): read-only and editable, the unmapped terms, and the
// lab editor. Synthetic criteria only.
const FILTER: HistorySearchFilter = {
  conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus', includeDescendants: true }],
  medications: [{ code: '6809', display: 'metformin', activeOnly: true }],
  labs: [{ code: '4548-4', display: 'Hemoglobin A1c', comparator: 'gt', value: '9', unit: '%', from: '2025-01-01', to: '2025-12-31' }],
  visitReasons: ['headache'],
  visitReasonsFrom: '2025-06-01',
}

afterEach(cleanup)

describe('CriteriaChips', () => {
  it('says each criterion in words, US dates, and lists what was not understood', async () => {
    render(<CriteriaChips filter={FILTER} unmapped={[{ term: 'smokers', kind: 'unknown' }]} />)
    const chips = screen.getByRole('list', { name: 'Search criteria' }).textContent
    expect(chips).toContain('Type 2 diabetes mellitus (and its subtypes)')
    expect(chips).toContain('metformin (active)')
    expect(chips).toContain('Hemoglobin A1c over 9%, Jan 1, 2025 to Dec 31, 2025')
    expect(chips).toContain('headache, since Jun 1, 2025')
    expect(screen.getByText('I can’t search for “smokers” yet; showing all matches for the rest.')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('removes a chip, and edits a lab’s comparison, value and dates', async () => {
    const onChange = vi.fn()
    render(<CriteriaChips filter={FILTER} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove metformin (active)' }))
    expect(onChange).toHaveBeenLastCalledWith({ ...FILTER, medications: [] })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /^Edit Hemoglobin A1c/ }))
    })
    fireEvent.change(screen.getByLabelText('Comparison'), { target: { value: 'ge' } })
    fireEvent.change(screen.getByLabelText('Value (%)'), { target: { value: '10' } })
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(onChange).toHaveBeenLastCalledWith({ ...FILTER, labs: [{ code: '4548-4', display: 'Hemoglobin A1c', comparator: 'ge', value: '10', unit: '%', to: '2025-12-31' }] })
    expect(await axeViolations()).toEqual([])
  })

  it('drops the visit window with the last visit reason', () => {
    expect(withoutChip(FILTER, 'visitReasons', 0)).not.toHaveProperty('visitReasonsFrom')
  })

  it('reads a date-only value as written', () => {
    expect(formatDay('2025-01-01')).toBe('Jan 1, 2025')
    expect(labLabel({ code: '2345-7', display: 'Glucose', comparator: 'lt', value: '70', unit: 'mg/dL', latestOnly: true })).toBe('Glucose under 70 mg/dL (latest result)')
  })
})

describe('no matches', () => {
  it('suggests removing a criterion, and widening the dates only when there are dates', () => {
    expect(noMatchesText({ conditions: [{ code: 'E11' }] })).toBe('No patients match these criteria. To find more, remove a criterion.')
    expect(noMatchesText(FILTER)).toBe('No patients match these criteria. To find more, remove a criterion or widen the dates.')
  })
  it('lists every term it can’t search, one line each', () => {
    render(<CriteriaChips filter={FILTER} unmapped={[{ term: 'over 65 (age)', kind: 'age' }, { term: 'smokers', kind: 'unknown' }]} />)
    expect(screen.getByRole('list', { name: 'Not searched' }).querySelectorAll('li')).toHaveLength(2)
  })
})
