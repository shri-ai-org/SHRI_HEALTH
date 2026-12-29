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
vi.mock('../imaging/ImagingPanel', () => ({ ImagingPanel: card('Imaging') }))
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
  it('puts the scans, vitals and test results first, then at a glance, then the rest', () => {
    renderPage()
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(titles).toEqual(['Imaging', 'Vitals', 'Test results', 'At a glance', 'AI insights', 'Notes', 'Trend', 'Patient report'])
  })

  it('gives the scans 8 of 12 columns, or one full line when there are none, and has no scroll box or height limit', () => {
    renderPage()
    const scans = screen.getByRole('heading', { name: 'Imaging' }).closest('section')!.parentElement!
    expect(scans.className).toContain('lg:col-span-8')
    expect(scans.className).toContain('lg:group-has-data-no-imaging/top:col-span-12')
    expect(document.querySelector('#record-panel [class*="overflow-y"], #record-panel [class*="max-h-"]')).toBeNull()
    // Cards in a row share its height.
    expect(document.querySelector('#record-panel .items-start')).toBeNull()
  })

  it('has no axe violations', async () => {
    renderPage()
    expect(await axeViolations()).toEqual([])
  })
})
