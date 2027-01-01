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
// Each group of "at a glance" tiles stands in with its keys as its title; the page reads them once.
vi.mock('./GlanceCard', () => ({ GlanceCard: ({ keys }: { keys?: string[] }) => card(keys ? keys.join(' ') : 'At a glance')(), useGlance: () => ({}) }))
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
  // Clinical priority (Minalini, 29 Dec): scans; problems, allergies and medications; vitals and results;
  // notes, last visit and the patient report; trend and the AI chart summary.
  it('puts the cards in clinical priority', () => {
    renderPage()
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(titles).toEqual(['Imaging', 'problems', 'allergies', 'medications', 'Vitals', 'Test results', 'Notes', 'lastVisit', 'Patient report', 'Trend', 'AI insights'])
  })

  it('gives the scans the full width at the top, and has no scroll box or height limit', () => {
    renderPage()
    const scans = screen.getByRole('heading', { name: 'Imaging' }).closest('section')!.parentElement!
    expect(scans.parentElement!.id).toBe('record-panel')
    expect(scans.className).not.toMatch(/col-span/)
    expect(document.querySelector('#record-panel [class*="overflow-y"], #record-panel [class*="max-h-"]')).toBeNull()
    // Cards in a row share its height.
    expect(document.querySelector('#record-panel .items-start')).toBeNull()
  })

  it('has no axe violations', async () => {
    renderPage()
    expect(await axeViolations()).toEqual([])
  })
})
