import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { HistorySearchFilter } from '../../../../src/api/generated/model'
import { ageLabel, ageProblem, CriteriaChips, formatDay, labLabel, noMatchesText, withoutChip } from './CriteriaChips'
import { emptyFilter, unmappedLine } from '../../../shri-health/historySearch'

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

describe('age and legal sex (#577)', () => {
  const WITH: HistorySearchFilter = { ...FILTER, ageFrom: 50, ageTo: 70, gender: 'female' }

  it('says the age range and the legal sex in words', () => {
    expect(ageLabel({ ageFrom: 40, ageTo: 60 })).toBe('40 to 60')
    expect(ageLabel({ ageFrom: 50 })).toBe('50 and older')
    expect(ageLabel({ ageTo: 60 })).toBe('60 and younger')
    expect(ageLabel({})).toBeNull()
    render(<CriteriaChips filter={WITH} />)
    const list = screen.getByRole('list', { name: 'Search criteria' })
    expect(list.textContent).toContain('Age50 to 70')
    expect(list.textContent).toContain('Legal sexFemale')
    expect(screen.queryByRole('button', { name: /Remove|Edit/ })).toBeNull()
  })

  it('edits and removes the age and sex chips like the others', async () => {
    const onChange = vi.fn()
    const { rerender } = render(<CriteriaChips filter={WITH} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Edit 50 to 70' }))
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '65' } })
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(onChange).toHaveBeenLastCalledWith({ ...WITH, ageTo: 65 })
    rerender(<CriteriaChips filter={WITH} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Edit Female' }))
    fireEvent.change(screen.getByLabelText('Legal sex'), { target: { value: 'male' } })
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(onChange).toHaveBeenLastCalledWith({ ...WITH, gender: 'male' })
    rerender(<CriteriaChips filter={WITH} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove 50 to 70' }))
    expect(onChange).toHaveBeenLastCalledWith(FILTER_WITH_SEX)
    fireEvent.click(screen.getByRole('button', { name: 'Remove Female' }))
    expect(onChange).toHaveBeenLastCalledWith({ ...FILTER, ageFrom: 50, ageTo: 70 })
    expect(await axeViolations()).toEqual([])
  })

  it('refuses "from" above "to" and non-whole years on screen, with Done off', () => {
    expect(ageProblem('70', '50')).toBe('“From” must not be above “To”.')
    expect(ageProblem('4.5', '')).toBe('Use whole years from 0 to 130.')
    expect(ageProblem('', '60')).toBeNull()
    render(<CriteriaChips filter={WITH} onChange={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Edit 50 to 70' }))
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '80' } })
    expect(screen.getByRole('alert').textContent).toBe('“From” must not be above “To”.')
    expect((screen.getByRole('button', { name: 'Done' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('never stands alone, and the "can’t search by age yet" line stays as it is', () => {
    expect(emptyFilter({ ageFrom: 50, gender: 'female' })).toBe(true)
    expect(unmappedLine({ term: 'over 50 (age)', kind: 'unknown' } as never)).toBe('I can’t search by age yet; showing all matches for the rest.')
    expect(unmappedLine({ term: 'women (sex)', kind: 'unknown' } as never)).toBe('I can’t search by sex yet; showing all matches for the rest.')
  })
})
const FILTER_WITH_SEX: HistorySearchFilter = { ...FILTER, gender: 'female' }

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
