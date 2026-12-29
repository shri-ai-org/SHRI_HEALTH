import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { HistorySearchFilter, PatientSummary } from '../../../../src/api/generated/model'
import type { HistorySearchData, SearchOutcome, TranslateOutcome } from '../../../shri-health/historySearch'
import { HistorySearchContext } from './HistorySearch'
import { PatientSearchPanel } from './PatientSearch'

// Search by history in the patient search (D125): the offer, the chips, the search, the pages and
// every refusal. The name search and the mic are stood in; the history calls are passed in.
// The name search finds Linda Thompson by name; a question finds nobody.
vi.mock('../../../shri-health/search', async (actual) => ({
  ...(await actual<object>()),
  usePatientSearch: (q: string) => ({ rows: (/linda|thompson/i.test(q) ? [{ id: 'p9', name: 'Linda Thompson', age: 57, sex: 'F', uhid: 'RFM-000003', scenario: '', payer: 'None yet', abha: null, abhaStatus: 'Not linked', allergies: [], bed: null, facilityCode: '' }] : []), loading: false, failed: false, retry() {} }),
}))
vi.mock('../logic/spokenSearch', () => ({ useSpokenSearch: () => ({ available: false, listening: false, notice: null, stop() {}, toggle() {} }) }))

const FILTER: HistorySearchFilter = {
  conditions: [{ code: 'E11', display: 'Type 2 diabetes mellitus', includeDescendants: true }],
  medications: [{ code: '6809', display: 'metformin', activeOnly: true }],
}
const person = (n: number): PatientSummary => ({ id: `p${n}`, mrn: `SYN-${100000 + n}`, name: { given: ['Avery'], family: `Sample${n}` }, birthDate: '1970-01-01', gender: 'female' }) as PatientSummary
const QUESTION = 'diabetics on metformin'

function data(o: { translate?: TranslateOutcome[]; search?: SearchOutcome[] } = {}) {
  const calls = { translate: [] as string[], search: [] as [HistorySearchFilter, string | undefined][] }
  const d: HistorySearchData = {
    translate: (t) => {
      calls.translate.push(t)
      return Promise.resolve(o.translate?.shift() ?? { kind: 'ok', translation: { filter: FILTER, unmapped: [] } })
    },
    search: (f, c) => {
      calls.search.push([f, c])
      return Promise.resolve(o.search?.shift() ?? { kind: 'ok', patients: [person(1), person(2)], count: 2 })
    },
  }
  return { d, calls }
}

async function open(d: HistorySearchData, gates: { on?: boolean; may?: boolean } = {}) {
  await act(async () => {
    render(
      <MemoryRouter>
        <HistorySearchContext.Provider value={{ data: d, on: () => gates.on ?? true, may: () => gates.may ?? true }}>
          <PatientSearchPanel />
        </HistorySearchContext.Provider>
      </MemoryRouter>,
    )
  })
}
async function type(text: string) {
  await act(async () => {
    fireEvent.change(screen.getByRole('combobox', { name: 'Patient search' }), { target: { value: text } })
  })
}
async function startHistory() {
  await act(async () => {
    fireEvent.click(screen.getByRole('option', { name: /Search by history/ }))
  })
}
async function press(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }))
  })
}

beforeEach(() => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('the offer', () => {
  it('comes first for a question, and not for a name, an MRN or a date of birth', async () => {
    await open(data().d)
    await type('Linda Thompson')
    expect(screen.queryByRole('option', { name: /Search by history/ })).toBeNull()
    await type('RFM-000003')
    expect(screen.queryByRole('option', { name: /Search by history/ })).toBeNull()
    await type(QUESTION)
    const options = screen.getAllByRole('option')
    expect(options[0]?.textContent).toBe(`Search by history: ‘${QUESTION}’`)
    expect(await axeViolations()).toEqual([])
  })
  it('is absent with the flag off or without the permission', async () => {
    await open(data().d, { on: false })
    await type(QUESTION)
    expect(screen.queryByRole('option', { name: /Search by history/ })).toBeNull()
    cleanup()
    await open(data().d, { may: false })
    await type(QUESTION)
    expect(screen.queryByRole('option', { name: /Search by history/ })).toBeNull()
  })
  it('runs only when clicked, or with Enter on it', async () => {
    const { d, calls } = data()
    await open(d)
    await type(QUESTION)
    expect(calls.translate).toEqual([])
    await act(async () => {
      fireEvent.keyDown(screen.getByRole('combobox', { name: 'Patient search' }), { key: 'Enter' })
    })
    expect(calls.translate).toEqual([QUESTION])
  })
})

describe('the search', () => {
  it('shows the criteria as editable chips, searches only what is left, and lists the patients', async () => {
    const { d, calls } = data()
    await open(d)
    await type(QUESTION)
    await startHistory()
    expect(screen.getByRole('list', { name: 'Search criteria' }).textContent).toContain('metformin (active)')
    await press('Remove metformin (active)')
    await press('Search')
    expect(calls.search[0]).toEqual([{ ...FILTER, medications: [] }, undefined])
    expect(screen.getByRole('status').textContent).toBe('2 patients · page 1 of 1')
    expect(screen.getByRole('list', { name: 'Searched for' }).textContent).toContain('Type 2 diabetes mellitus')
    const results = screen.getByRole('list', { name: 'History search results' })
    expect(results.querySelectorAll('a')[0]?.getAttribute('href')).toBe('/patient/p1')
    expect(await axeViolations()).toEqual([])
  })
  it('pages forward and back with the cursor', async () => {
    const many = (from: number, next?: string): SearchOutcome => ({ kind: 'ok', patients: [person(from)], count: 137, ...(next ? { nextCursor: next } : {}) })
    const { d, calls } = data({ search: [many(1, 'c2'), many(51, 'c3'), many(1, 'c2')] })
    await open(d)
    await type(QUESTION)
    await startHistory()
    await press('Search')
    expect(screen.getByRole('status').textContent).toBe('137 patients · page 1 of 3')
    await press('Next page')
    expect(screen.getByRole('status').textContent).toBe('137 patients · page 2 of 3')
    await press('Previous page')
    expect(calls.search.map(([, c]) => c)).toEqual([undefined, 'c2', undefined])
  })
  it('says when nothing matches', async () => {
    await open(data({ search: [{ kind: 'ok', patients: [], count: 0 }] }).d)
    await type(QUESTION)
    await startHistory()
    await press('Search')
    expect(screen.getByText('No patients match these criteria. To find more, remove a criterion.')).toBeTruthy()
  })
  it('lists what was not understood', async () => {
    await open(data({ translate: [{ kind: 'ok', translation: { filter: FILTER, unmapped: [{ term: 'smokers', kind: 'unknown' }] } }] }).d)
    await type(QUESTION)
    await startHistory()
    expect(screen.getByText('I can’t search for “smokers” yet; showing all matches for the rest.')).toBeTruthy()
  })
})

describe('refusals', () => {
  it('a 403 hides the offer', async () => {
    await open(data({ translate: [{ kind: 'problem', problem: { kind: 'forbidden' } }] }).d)
    await type(QUESTION)
    await startHistory()
    expect(screen.queryByRole('option', { name: /Search by history/ })).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })
  it('a 409 names the switch, with no retry', async () => {
    await open(data({ translate: [{ kind: 'problem', problem: { kind: 'switched-off', feature: 'history-search' } }] }).d)
    await type(QUESTION)
    await startHistory()
    expect(screen.getByRole('alert').textContent).toContain('turned off “History search”')
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
  it('a timeout offers a retry that translates again', async () => {
    const { d, calls } = data({ translate: [{ kind: 'problem', problem: { kind: 'timeout' } }] })
    await open(d)
    await type(QUESTION)
    await startHistory()
    expect(screen.getByRole('alert').textContent).toContain('taking too long')
    await press('Try again')
    expect(calls.translate).toHaveLength(2)
    expect(screen.getByRole('list', { name: 'Search criteria' })).toBeTruthy()
  })
  it('a 422 keeps the chips to change; a 429 gives the hourly limit with no retry', async () => {
    await open(data({ search: [{ kind: 'problem', problem: { kind: 'invalid' } }, { kind: 'problem', problem: { kind: 'rate-limited' } }] }).d)
    await type(QUESTION)
    await startHistory()
    await press('Search')
    expect(screen.getByRole('alert').textContent).toContain('needs at least one criterion')
    expect(screen.getByRole('list', { name: 'Search criteria' })).toBeTruthy()
    await press('Search')
    expect(screen.getByRole('alert').textContent).toContain('hourly limit for history searches. Try again later.')
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
  it('a 429 with Retry-After says when a search can run again, with no retry', async () => {
    const at = new Date(Date.now() + 25 * 60_000).toISOString()
    await open(data({ translate: [{ kind: 'problem', problem: { kind: 'rate-limited', at } }] }).d)
    await type(QUESTION)
    await startHistory()
    expect(screen.getByRole('alert').textContent).toMatch(/You can search again at \d{1,2}:\d{2}\s?[AP]M\./)
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
  it('a re-render of the search box never sends the question again (#85 7615232685)', async () => {
    const { d, calls } = data({ translate: [{ kind: 'problem', problem: { kind: 'rate-limited' } }] })
    const tree = (value: { data: HistorySearchData; on: () => boolean; may: () => boolean }) => (
      <MemoryRouter>
        <HistorySearchContext.Provider value={value}>
          <PatientSearchPanel />
        </HistorySearchContext.Provider>
      </MemoryRouter>
    )
    let rerender: (ui: React.ReactElement) => void = () => {}
    await act(async () => {
      rerender = render(tree({ data: d, on: () => true, may: () => true })).rerender
    })
    await type(QUESTION)
    await startHistory()
    expect(calls.translate).toEqual([QUESTION])
    // New props and context objects, as a status-board update would cause: nothing is sent again.
    for (let i = 0; i < 3; i++) await act(async () => rerender(tree({ data: { ...d }, on: () => true, may: () => true })))
    expect(calls.translate).toEqual([QUESTION])
    expect(screen.getByRole('alert').textContent).toContain('hourly limit')
  })
  it('an expired page cursor starts the search again from page 1', async () => {
    const { d, calls } = data({ search: [{ kind: 'ok', patients: [person(1)], count: 137, nextCursor: 'c2' }, { kind: 'problem', problem: { kind: 'bad-cursor' } }] })
    await open(d)
    await type(QUESTION)
    await startHistory()
    await press('Search')
    await press('Next page')
    expect(screen.getByRole('alert').textContent).toContain('expired')
    await press('Try again')
    expect(calls.search.map(([, c]) => c)).toEqual([undefined, 'c2', undefined])
  })
  it('typing again goes back to the name search', async () => {
    await open(data().d)
    await type(QUESTION)
    await startHistory()
    await type('Linda')
    expect(screen.queryByRole('list', { name: 'Search criteria' })).toBeNull()
  })
})
