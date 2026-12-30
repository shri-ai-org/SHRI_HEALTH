import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { applyFoRedesign, FO_V2_CLASS, foRedesignOn } from '../../../shri-health/foRedesign'
import { FAMILIES, statusStyle } from './families'
import { KeyNumber, Lane, Panel, StatusChip, Stepper } from '.'

afterEach(cleanup)

describe('the redesign switch', () => {
  it('is off unless VITE_FEATURE_FO_REDESIGN is exactly "on"', () => {
    expect(foRedesignOn({})).toBe(false)
    expect(foRedesignOn({ VITE_FEATURE_FO_REDESIGN: 'true' })).toBe(false)
    expect(foRedesignOn({ VITE_FEATURE_FO_REDESIGN: 'on' })).toBe(true)
  })

  it('adds nothing to <html> when off, and adds then removes the class when on', () => {
    const root = document.createElement('html')
    applyFoRedesign(false, root)()
    expect(root.className).toBe('')
    const undo = applyFoRedesign(true, root)
    expect(root.classList.contains(FO_V2_CLASS)).toBe(true)
    undo()
    expect(root.classList.contains(FO_V2_CLASS)).toBe(false)
  })
})

describe('StatusChip', () => {
  const words = ['To check in', 'Payment pending', 'Waiting for consultation', 'Called', 'Ready for clinician', 'In room', 'Completed', 'Note not signed yet', 'No-show', 'Cancelled', 'Something new']

  it.each(words)('shows "%s" with an icon and its family, never colour alone', (word) => {
    const { container } = render(<StatusChip label={word} />)
    expect(screen.getByText(word)).toBeTruthy()
    expect(container.querySelector('svg')).toBeTruthy()
    expect(FAMILIES).toContain(container.firstElementChild?.getAttribute('data-family'))
  })

  it('keeps one family per category', () => {
    expect(statusStyle('Waiting for consultation').family).toBe('indigo')
    expect(statusStyle('Ready for clinician').family).toBe('teal')
    expect(statusStyle('Completed').family).toBe('sage')
    expect(statusStyle('Payment pending').family).toBe('peach')
    expect(statusStyle('No-show').family).toBe('rose')
    expect(statusStyle('Something new').family).toBe('powder')
  })
})

describe('Panel, KeyNumber and Lane', () => {
  it.each(['raised', 'sunken', 'dark', 'attention'] as const)('renders a %s panel', (variant) => {
    render(
      <Panel variant={variant} aria-label="Today at a glance">
        <KeyNumber value={12} label="Outpatients today" />
      </Panel>,
    )
    const panel = screen.getByRole('region', { name: 'Today at a glance' })
    expect(panel.getAttribute('data-panel')).toBe(variant)
    expect(screen.getByText('12')).toBeTruthy()
  })

  it('names a lane with its count and shows its empty line', async () => {
    const { container } = render(<Lane title="Waiting for consultation" count={0} family="indigo" empty="No one is waiting." />)
    expect(screen.getByRole('region', { name: 'Waiting for consultation, 0' })).toBeTruthy()
    expect(screen.getByText('No one is waiting.')).toBeTruthy()
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('Stepper', () => {
  it('marks done, current and to-do, and each step is a button that moves to it', async () => {
    const onVitals = vi.fn()
    const { container } = render(
      <Stepper
        label="Rooming"
        steps={[
          { label: 'Room', done: true },
          { label: 'Vitals', done: false, onSelect: onVitals },
          { label: 'Allergies', done: false },
          { label: 'Medications', done: false },
        ]}
      />,
    )
    const current = screen.getByRole('button', { name: /Vitals, current step/ })
    expect(current.closest('li')?.getAttribute('aria-current')).toBe('step')
    expect(screen.getByText(', done')).toBeTruthy()
    expect(screen.getAllByText(', to do')).toHaveLength(2)
    await userEvent.click(current)
    expect(onVitals).toHaveBeenCalledOnce()
    expect(await axeViolations(container)).toEqual([])
  })
})
