import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { BeforeSigningBar } from './BeforeSigningBar'

afterEach(cleanup)

describe('BeforeSigningBar (#635 Stage 2)', () => {
  it('lists blocking items first and jumps to the card (or the note while a card is missing)', async () => {
    render(
      <>
        <div id="visit-card-note" tabIndex={-1}>Note</div>
        <BeforeSigningBar checklist={{ visitState: 'wrapping-up', canSignAndFinish: true, items: [
          { kind: 'no-follow-up', blocking: false, message: 'No follow-up was chosen.' },
          { kind: 'no-diagnosis', blocking: true, message: 'Add at least one diagnosis.' },
        ] }} />
      </>,
    )
    const chips = screen.getAllByRole('button')
    expect(chips.map((c) => c.textContent)).toEqual(['Add a diagnosis', 'Choose a follow-up'])
    expect(screen.getByText('Fix the marked item to sign and finish.')).toBeTruthy()
    const note = document.getElementById('visit-card-note')!
    note.scrollIntoView = vi.fn()
    fireEvent.click(chips[0]!)
    expect(note.scrollIntoView).toHaveBeenCalled()
    expect(document.activeElement).toBe(note)
    expect(await axeViolations()).toEqual([])
  })

  it('says a missing consent that does not block is only a reminder (live test 28 Dec)', () => {
    render(<BeforeSigningBar checklist={{ visitState: 'wrapping-up', canSignAndFinish: true, items: [{ kind: 'consent-missing', message: 'Required consent not recorded: privacy notice.', blocking: false }] }} />)
    expect(screen.getByText('Consent not on file: privacy notice')).toBeTruthy()
    expect(screen.getByText("Ready to sign and finish. The item listed is a reminder; it won't stop signing.")).toBeTruthy()
  })

  it('says nothing is missing', () => {
    render(<BeforeSigningBar checklist={{ visitState: 'wrapping-up', canSignAndFinish: true, items: [] }} />)
    expect(screen.getByText('Nothing missing')).toBeTruthy()
    expect(screen.getByText('Ready to sign and finish.')).toBeTruthy()
  })

  it('carries its own Sign and finish for narrow screens, held while anything blocks', () => {
    const onSign = vi.fn()
    const { rerender } = render(<BeforeSigningBar onSign={onSign} checklist={{ visitState: 'wrapping-up', canSignAndFinish: false, items: [
      { kind: 'no-diagnosis', blocking: true, message: 'Add at least one diagnosis.' },
    ] }} />)
    expect((screen.getByRole('button', { name: 'Sign and finish' }) as HTMLButtonElement).disabled).toBe(true)
    rerender(<BeforeSigningBar onSign={onSign} checklist={{ visitState: 'wrapping-up', canSignAndFinish: true, items: [] }} />)
    fireEvent.click(screen.getByRole('button', { name: 'Sign and finish' }))
    expect(onSign).toHaveBeenCalledOnce()
  })
})
