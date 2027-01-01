import { cleanup, render, screen } from '@testing-library/react'
import { ClipboardList } from 'lucide-react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { LabReport } from '../../../shri-health/results'
import { ApiResultsCard, LabReportCard } from './ApiResults'
vi.mock('../../../shri-health/kit', async (actual) => ({ ...(await actual<object>()), patient: () => ({ id: 'p1', name: 'Linda Thompson', uhid: 'MRN-1', birthDate: '1961-04-12', sex: 'F' }) }))
const reads = vi.hoisted(() => ({ labs: { denied: false, items: [] as LabReport[] } }))
vi.mock('../../../shri-health/results', async (actual) => ({
  ...(await actual<object>()),
  usePatientLabResults: () => reads.labs,
  usePatientImagingReports: () => ({ denied: false, items: [] }),
}))

import { AllergyBlock, FlagChip, RECORD_TABLE, RecordEmpty, RecordRow, RecordRows, SectionCard, StatusChip } from './recordUi'

afterEach(cleanup)

// Synthetic values only (D12).
function Sample() {
  return (
    <main>
      <SectionCard title="Problem list" icon={ClipboardList} tone="accent" count={2}>
        <RecordRows>
          <RecordRow primary="Essential hypertension" detail="ICD-10 I10 · since 2019" right={<StatusChip word="Open" tone="pend" />} />
          <RecordRow primary="Type 2 diabetes mellitus" detail="ICD-10 E11.9 · since 2021" right={<StatusChip word="Active" tone="norm" />} />
        </RecordRows>
      </SectionCard>
      <SectionCard title="Allergies" icon={ClipboardList} tone="crit" className="bg-sh-crit-bg">
        <AllergyBlock items={[{ substance: 'Penicillin', reaction: 'Hives' }, { substance: 'Latex' }]} />
      </SectionCard>
      <SectionCard title="Results" icon={ClipboardList} tone="warn">
        <table className={RECORD_TABLE.table}>
          <thead>
            <tr>
              <th className={RECORD_TABLE.th}>Test</th>
              <th className={RECORD_TABLE.th}>Value</th>
              <th className={RECORD_TABLE.th}>Flag</th>
            </tr>
          </thead>
          <tbody>
            <tr className={RECORD_TABLE.row}>
              <td className={RECORD_TABLE.td}>Hemoglobin A1c</td>
              <td className={RECORD_TABLE.td}>
                <span className={RECORD_TABLE.value}>8.1</span> <span className={RECORD_TABLE.unit}>%</span>
              </td>
              <td className={RECORD_TABLE.td}>
                <FlagChip flag="High" />
              </td>
            </tr>
          </tbody>
        </table>
      </SectionCard>
      <SectionCard title="Surgical history" icon={ClipboardList} tone="pend" count={0}>
        <RecordEmpty>Nothing has been charted here yet.</RecordEmpty>
      </SectionCard>
    </main>
  )
}

describe('record look', () => {
  it('shows each row name in bold with its detail on a muted line', () => {
    render(<Sample />)
    const name = screen.getByText('Essential hypertension')
    expect(name.className).toContain('font-semibold')
    expect(screen.getByText('ICD-10 I10 · since 2019').className).toContain('text-sh-text-2')
  })

  it('gives every chip its word, never colour alone', () => {
    render(<Sample />)
    expect(screen.getByText('Open').className).toContain('bg-(--t-bg)')
    expect(screen.getByText('Active')).toBeTruthy()
    expect(screen.getByText('High').className).toContain('sh-tone-warn')
  })

  it('puts each allergen in bold with its reaction beside it', () => {
    render(<Sample />)
    expect(screen.getByText('Penicillin').tagName).toBe('STRONG')
    expect(screen.getByText(/Hives/)).toBeTruthy()
    expect(screen.getByText('Latex').tagName).toBe('STRONG')
  })

  it('shows the count as a badge and an empty card as one muted line', () => {
    const { container } = render(<Sample />)
    expect(screen.getByText('2').className).toContain('font-bold')
    const empty = screen.getByText('Nothing has been charted here yet.')
    expect(empty.className).toContain('text-sh-text-2')
    expect(empty.parentElement!.querySelector('svg')).toBeNull()
    expect(container.querySelector('section')!.className).not.toContain('border-l')
  })

  it('has no axe violations', async () => {
    render(<Sample />)
    expect(await axeViolations()).toEqual([])
  })
})

describe('test result report', () => {
  const analyte = { id: 'a1', name: 'Hemoglobin A1c', value: '8.1', unit: '%', range: '4.0–5.6', flag: '↑ High', outside: true }
  const report = { id: 'r1', name: 'Hemoglobin A1c', status: 'final', collectedAt: '2026-11-02T16:00:00Z', analytes: [analyte] } as unknown as LabReport

  it('says a one-test name once, keeps it for screen readers, and shows the flag as a chip', async () => {
    render(<LabReportCard patientId="p1" report={report} />)
    const header = screen.getByRole('rowheader', { name: 'Hemoglobin A1c' })
    expect(header.className).toContain('sr-only')
    expect(screen.getByText('High').className).toContain('sh-tone-warn')
    expect(await axeViolations()).toEqual([])
  })

  it('keeps each test name visible when a report has several', () => {
    render(<LabReportCard patientId="p1" report={{ ...report, name: 'Lipid panel', analytes: [analyte, { ...analyte, id: 'a2', name: 'LDL cholesterol', flag: undefined }] } as LabReport} />)
    expect(screen.getByRole('rowheader', { name: 'LDL cholesterol' }).className).toContain('font-semibold')
  })
})

describe('lab report, laid out as a lab prints it', () => {
  const analyte = { id: 'a1', name: 'Hemoglobin A1c', value: '8.1', unit: '%', range: '4.0–5.6', flag: '↑ High', outside: true }
  const bare = { id: 'r1', name: 'Hemoglobin A1c', status: 'final', collectedAt: '2026-11-02T16:00:00Z', performer: 'Lakeside Laboratory', analytes: [analyte] } as unknown as LabReport

  it("shows the lab's letterhead, the patient, the order and the comment", async () => {
    const full = {
      ...bare,
      facility: { name: 'Lakeside Laboratory', address: { lines: ['400 Alder Street'], city: 'San Jose', state: 'CA', postalCode: '95112' }, phone: '+14085550142' },
      accessionNumber: 'LK-26-0417', orderingProvider: 'Rachel Bennett, MD', conclusion: 'Repeat in 3 months.',
    } as unknown as LabReport
    render(<LabReportCard patientId="p1" report={full} />)
    for (const words of ['Lakeside Laboratory', '400 Alder Street, San Jose, CA 95112', '(408) 555-0142', 'Laboratory report', 'Linda Thompson', 'MRN-1', 'Female', 'LK-26-0417', 'Rachel Bennett, MD', 'Repeat in 3 months.']) expect(screen.getByText(words)).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('leaves out what the report does not hold', () => {
    render(<LabReportCard patientId="p1" report={bare} />)
    expect(screen.getByText('Lakeside Laboratory')).toBeTruthy()
    for (const label of ['Accession number', 'Ordered by', 'Reported', 'Comment']) expect(screen.queryByText(label)).toBeNull()
  })
})

describe('ApiResultsCard', () => {
  it('counts outside range only among the rows it shows, not older results', () => {
    const analyte = (id: string, outside: boolean) => ({ id, name: `Test ${id}`, value: '5', range: '4–6', outside })
    const report = (id: string, analytes: ReturnType<typeof analyte>[]) => ({ id, title: `Panel ${id}`, collectedAt: '2026-12-20T17:00:00Z', analytes }) as unknown as LabReport
    // Six in-range rows shown first; three older outside-range results are only on See all.
    reads.labs = { denied: false, items: [report('r1', [1, 2, 3, 4, 5, 6].map((i) => analyte(`a${i}`, false))), report('r2', [7, 8, 9].map((i) => analyte(`a${i}`, true)))] }
    render(<MemoryRouter><ApiResultsCard patient={{ id: 'p1' } as never} /></MemoryRouter>)
    expect(screen.queryByText(/outside range/)).toBeNull()
    cleanup()
    reads.labs = { denied: false, items: [report('r1', [analyte('a1', true), analyte('a2', false)])] }
    render(<MemoryRouter><ApiResultsCard patient={{ id: 'p1' } as never} /></MemoryRouter>)
    expect(screen.getByText('1 outside range')).toBeTruthy()
  })
})
