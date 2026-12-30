import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { PatientStatusIcons } from './PatientStatusIcons'

afterEach(cleanup)

const visit = (mode: string) => ({ outpatient: { mode, doctor: 'Dr. Test Provider', time: '10:00', token: null } }) as never

describe('PatientStatusIcons', () => {
  it('shows the visit-today mark by default', () => {
    render(<PatientStatusIcons status={visit('In person')} />)
    expect(screen.getByText(/Visit today|Outpatient/)).toBeTruthy()
  })

  it('leaves out the visit-today stethoscope on today’s list, but keeps a video visit', () => {
    const { container } = render(<PatientStatusIcons status={visit('In person')} hideVisitToday />)
    expect(container.textContent).toBe('')
    render(<PatientStatusIcons status={visit('Teleconsult')} hideVisitToday />)
    expect(screen.getByText(/Video visit/)).toBeTruthy()
  })
})
