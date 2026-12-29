import { cleanup, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import { RecordPage } from './RecordPage'

// The Overview's layout only: each card is a stand-in with its title, so the test sees the order
// and the grid, not the cards' data (they have their own tests). Synthetic patient only (D12).
const { card } = vi.hoisted(() => ({
  card: (title: string) => () => (
    <section>
      <h2>{title}</h2>
    </section>
  ),
}))
vi.mock('./RecordFrame', () => ({
  RecordFrame: ({ children }: { children: (p: (typeof PATIENTS)[number]) => ReactNode }) => <div id="record-panel">{children(PATIENTS[0]!)}</div>,
}))
// No network in a unit test: the trend's data is empty.
vi.mock('../logic/record', async (actual) => ({ ...(await actual<object>()), useTrendSeries: () => [] }))
vi.mock('../../../shri-health/vitals', async (actual) => ({ ...(await actual<object>()), vitalsFor: () => ({ history: [] }) }))
vi.mock('./ImagingOverviewCard', () => ({ ImagingOverviewCard: card('Report viewer') }))
vi.mock('./VitalsCard', () => ({ VitalsCard: card('Vitals') }))
vi.mock('./ApiResults', () => ({ ApiResultsCard: card('Test results') }))
vi.mock('./GlanceCard', () => ({ GlanceCard: card('At a glance') }))
vi.mock('./InsightsCard', () => ({ InsightsCard: card('AI insights') }))
vi.mock('./NotesCard', () => ({ NotesCard: card('Notes') }))
vi.mock('./TrendCard', () => ({ TrendCard: card('Trend') }))
vi.mock('./PatientReportCard', () => ({ PatientReportCard: card('Patient report') }))

afterEach(cleanup)

function renderPage() {
  return render(
    <MemoryRouter>
      <RecordPage />
    </MemoryRouter>,
  )
}

describe('Record Overview layout (the mock)', () => {
  it('puts the report viewer, vitals and test results first, then at a glance, then the rest as before', () => {
    renderPage()
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(titles).toEqual(['Report viewer', 'Vitals', 'Test results', 'At a glance', 'AI insights', 'Notes', 'Trend', 'Patient report'])
  })

  it('lays row one out in three columns from lg, two from sm, cards stretched to the row, with one 16px gap everywhere', () => {
    renderPage()
    const row = screen.getByRole('heading', { name: 'Report viewer' }).closest('section')!.parentElement!
    expect(row.className).toContain('lg:grid-cols-[5fr_4fr_4fr]')
    expect(row.className).toContain('sm:grid-cols-2')
    // Cards in a row share its height, so no row leaves a gap under a short card (Minalini, 29 Dec).
    expect(row.className).not.toContain('items-start')
    const insightsRow = screen.getByRole('heading', { name: 'AI insights' }).closest('section')!.parentElement!
    expect(insightsRow.className).not.toContain('items-start')
    // Every grid or stack on the page uses the same gap, and no other.
    for (const el of document.querySelectorAll<HTMLElement>('#record-panel [class*="gap-"]')) expect(el.className).toMatch(/(^|\s)gap-\[16px\](\s|$)/)
  })

  it('has no axe violations', async () => {
    renderPage()
    expect(await axeViolations()).toEqual([])
  })
})
