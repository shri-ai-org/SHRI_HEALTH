import { cleanup, render, screen } from '@testing-library/react'
import { ClipboardList } from 'lucide-react'
import { afterEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import type { LabReport } from '../../../shri-health/results'
import { LabReportCard } from './ApiResults'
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
    render(<LabReportCard report={report} />)
    const header = screen.getByRole('rowheader', { name: 'Hemoglobin A1c' })
    expect(header.className).toContain('sr-only')
    expect(screen.getByText('High').className).toContain('sh-tone-warn')
    expect(await axeViolations()).toEqual([])
  })

  it('keeps each test name visible when a report has several', () => {
    render(<LabReportCard report={{ ...report, name: 'Lipid panel', analytes: [analyte, { ...analyte, id: 'a2', name: 'LDL cholesterol', flag: undefined }] } as LabReport} />)
    expect(screen.getByRole('rowheader', { name: 'LDL cholesterol' }).className).toContain('font-semibold')
  })
})
