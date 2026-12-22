import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { DiagnosesCard } from './DiagnosesCard'

let problems: { id: string; label: string; icd10: string }[] = []
const removeProblem = vi.fn()
const addProblem = vi.fn()
vi.mock('../../../shri-health/record', () => ({ useProblemsFor: () => problems }))
vi.mock('../../../shri-health/clinical', () => ({ useClinical: (sel: (s: unknown) => unknown) => sel({ addProblem, removeProblem }) }))
vi.mock('@/store/session', () => ({ useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))
vi.mock('../ui/IcdPicker', () => ({ IcdPicker: () => <input aria-label="Search ICD-10" /> }))

afterEach(() => { cleanup(); removeProblem.mockReset(); problems = [] })

describe('DiagnosesCard (#635 Stage 2)', () => {
  it('says how to start when there is none', () => {
    render(<DiagnosesCard encounterId="e1" />)
    expect(screen.getByText('No diagnosis yet. Search ICD-10 to add one.')).toBeTruthy()
  })

  it('lists the diagnoses and removes one only with a reason (entered-in-error, D24)', async () => {
    problems = [{ id: 'd1', label: 'Essential hypertension', icd10: 'I10' }]
    removeProblem.mockResolvedValue(true)
    render(<DiagnosesCard encounterId="e1" />)
    expect(screen.getByRole('list', { name: 'Diagnoses' }).textContent).toContain('I10')
    fireEvent.click(screen.getByRole('button', { name: 'Remove Essential hypertension' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    expect(screen.getByRole('alert').textContent).toMatch(/at least 3 characters/)
    expect(removeProblem).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText(/Why remove Essential hypertension/), { target: { value: 'Coded on the wrong patient' } })
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    expect(removeProblem).toHaveBeenCalledWith('e1', 'd1', 'Essential hypertension', 'Coded on the wrong patient')
    expect(await axeViolations()).toEqual([])
  })
})
