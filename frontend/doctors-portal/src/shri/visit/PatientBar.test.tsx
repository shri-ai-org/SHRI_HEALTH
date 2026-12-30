import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Allergy, PatientSummary } from '../../../../src/api/generated/model'
import { axeViolations } from '../../../../src/test/axe'
import { ageYears, minutesSince, PatientBar, type PatientBarProps } from './PatientBar'

const NOW = new Date(2026, 11, 21, 10, 0)
const patient = { id: 'p1', name: { given: ['Jordan'], family: 'Rivera' }, birthDate: '1968-12-22', gender: 'male', mrn: 'SH-001042', restricted: false, active: true } as PatientSummary
const allergy = { id: 'a1', patientId: 'p1', verificationStatus: 'confirmed', code: { text: 'Penicillin' }, reactions: [{ manifestations: [{ text: 'Hives' }] }] } as unknown as Allergy
const all = { start: true, document: true, finish: true }

function bar(over: Partial<PatientBarProps> = {}) {
  const props: PatientBarProps = {
    patient, allergies: [allergy], problems: [], insurance: { status: 'active' }, roomName: 'Room 4', state: 'waiting',
    waitingSince: new Date(NOW.getTime() - 12 * 60_000).toISOString(), allowed: all, canDraft: true, now: NOW,
    onAction: vi.fn(), onDraft: vi.fn(), ...over,
  }
  render(<PatientBar {...props} />)
  return props
}

afterEach(cleanup)

describe('PatientBar (#635 Stage 2)', () => {
  it('counts age by the calendar day and time since in minutes and hours', () => {
    expect(ageYears('1968-12-22', NOW)).toBe(57)
    expect(ageYears('1968-12-21', NOW)).toBe(58)
    expect(minutesSince(new Date(NOW.getTime() - 65 * 60_000).toISOString(), NOW)).toBe('1 h 5 min')
    expect(minutesSince(new Date(NOW.getTime() + 60_000).toISOString(), NOW)).toBe('0 min')
  })

  it('waiting: shows the wait and only Start consultation', async () => {
    const p = bar()
    expect(screen.getByRole('heading', { name: /Jordan Rivera 57 · M · MRN SH-001042/ })).toBeTruthy()
    expect(screen.getByText('Penicillin').getAttribute('title')).toBe('Penicillin: Hives')
    expect(screen.getByText('Waiting 12 min')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Draft with AI/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Start consultation' }))
    expect(p.onAction).toHaveBeenCalledWith('start')
    expect(await axeViolations()).toEqual([])
  })

  it('in consultation: a timer chip, Draft with AI and a solid Sign and finish, no Wrap up', () => {
    const p = bar({ state: 'in-consultation', consultationStartedAt: new Date(NOW.getTime() - 7 * 60_000).toISOString() })
    expect(screen.getByText('In consultation 7 min')).toBeTruthy()
    expect(screen.queryByText(/Waiting/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(p.onDraft).toHaveBeenCalled()
    const sign = screen.getByRole('button', { name: 'Sign and finish' })
    expect(sign.className).toContain('bg-sh-primary')
    fireEvent.click(sign)
    expect(p.onAction).toHaveBeenCalledWith('sign')
    expect(screen.queryByRole('button', { name: 'Wrap up' })).toBeNull()
  })

  it('in consultation for a role that may not sign: Wrap up is the main action', () => {
    const p = bar({ state: 'in-consultation', canDraft: false, allowed: { start: true, document: true, finish: false }, consultationStartedAt: NOW.toISOString() })
    expect(screen.getAllByRole('button')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Wrap up' }))
    expect(p.onAction).toHaveBeenCalledWith('wrap-up')
  })

  it('wrapping up: Sign & finish, and nothing for a role that may not finish', () => {
    const p = bar({ state: 'wrapping-up' })
    fireEvent.click(screen.getByRole('button', { name: 'Sign and finish' }))
    expect(p.onAction).toHaveBeenCalledWith('sign')
    cleanup()
    bar({ state: 'wrapping-up', allowed: { start: false, document: true, finish: false } })
    expect(screen.queryByRole('button', { name: 'Sign and finish' })).toBeNull()
  })

  it('says when allergies could not be loaded, and when none are recorded', () => {
    bar({ allergies: undefined })
    expect(screen.getByText('Allergies could not be loaded')).toBeTruthy()
    cleanup()
    bar({ allergies: [] })
    expect(screen.getByText('Allergies not recorded')).toBeTruthy()
  })

  it('says no known allergies in plain text, and shows only the real allergy beside an old statement', () => {
    const none = { ...allergy, id: 'a0', code: { text: 'No known allergies', codings: [{ system: 'http://snomed.info/sct', code: '716186003' }] } } as unknown as Allergy
    bar({ allergies: [none] })
    expect(screen.getByText('No known allergies').className).not.toContain('crit')
    cleanup()
    bar({ allergies: [none, allergy] })
    expect(screen.queryByText('No known allergies')).toBeNull()
    expect(screen.getByText('Penicillin').className).toContain('crit')
    cleanup()
    // A statement that was refuted, or is no longer active, says nothing about allergies.
    for (const gone of [{ verificationStatus: 'refuted' }, { clinicalStatus: 'inactive' }]) {
      bar({ allergies: [{ ...none, ...gone } as unknown as Allergy] })
      expect(screen.getByText('Allergies not recorded')).toBeTruthy()
      cleanup()
    }
  })
})
