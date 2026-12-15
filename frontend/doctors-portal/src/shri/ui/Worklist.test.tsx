import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { containmentProblems } from '../../../../src/test/overflow'
import { Worklist, type WorklistColumn } from './Worklist'

// Bug 7: a long place in the status column must stay in its column, never under the row's button.
// Synthetic only (D12).
afterEach(cleanup)

const LONG_PLACE = 'Riverbend main office (synthetic), second floor east wing, exam room 3'
interface Row {
  id: string
  name: string
}
const columns: WorklistColumn<Row>[] = [
  { key: 'name', label: 'Patient', role: 'primary', cell: (r) => r.name },
  {
    key: 'state',
    label: 'Status',
    role: 'status',
    cell: () => (
      <span className="block max-w-full truncate" title={LONG_PLACE}>
        {LONG_PLACE}
      </span>
    ),
  },
]

describe('Worklist status column (bug 7)', () => {
  it('lets the status column shrink, so a long place truncates inside it', async () => {
    render(
      <MemoryRouter>
        <Worklist rows={[{ id: 'r1', name: 'Test Patient' }]} columns={columns} rowKey={(r) => r.id} onOpen={() => {}} caption="Test queue" emptyWhy="No patients" />
      </MemoryRouter>,
    )
    const place = screen.getAllByText(LONG_PLACE)[0]!
    expect(containmentProblems(place, LONG_PLACE)).toEqual([])
    // Every box between the place and its row can shrink below its content.
    for (let el = place.parentElement; el && el.tagName !== 'BUTTON' && el.tagName !== 'TR'; el = el.parentElement) {
      expect(el.className, el.outerHTML.slice(0, 120)).toMatch(/min-w-0|max-w-full|max-w-\[/)
    }
    expect(await axeViolations()).toEqual([])
  })
})
