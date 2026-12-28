import { cleanup, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import { ConditionPage } from './ConditionPage'

// Synthetic patient and readings only (D12). No network: the record's reads are stand-ins.
const { rows } = vi.hoisted(() => ({ rows: { current: [] as { label: string; value: string; flag: string; at: Date }[] } }))
vi.mock('./RecordFrame', () => ({
  RecordFrame: ({ children }: { children: (p: (typeof PATIENTS)[number]) => ReactNode }) => <div id="record-panel">{children(PATIENTS[0]!)}</div>,
}))
vi.mock('../logic/record', async (actual) => ({ ...(await actual<object>()), useProblemsFor: () => [] }))
vi.mock('../../../shri-health/history', () => ({ usePatientProblems: () => ({ denied: false }) }))
vi.mock('../../../shri-health/vitals', () => ({ vitalsFor: () => ({ rows: rows.current, history: [], readings: [] }) }))

afterEach(() => {
  cleanup()
  rows.current = []
})

const show = () => render(<MemoryRouter><ConditionPage /></MemoryRouter>)

describe('Condition tab, latest observations (Vimal’s audit, 8017699378)', () => {
  it('lists the patient’s recorded vitals from the API', async () => {
    rows.current = [
      { label: 'Blood pressure', value: '142/88 mmHg', flag: '↑ High', at: new Date('2026-12-20T17:30:00Z') },
      { label: 'Heart rate', value: '78 /min', flag: 'Normal', at: new Date('2026-12-20T17:30:00Z') },
    ]
    show()
    expect(screen.getByText('Blood pressure')).toBeTruthy()
    expect(screen.getByText('142/88 mmHg')).toBeTruthy()
    expect(screen.queryByText(/No observations have been charted/)).toBeNull()
    expect(await axeViolations()).toEqual([])
  })

  it('says nothing is charted only when the API has no readings', () => {
    show()
    expect(screen.getByText('No observations have been charted for this patient in this record.')).toBeTruthy()
  })
})
