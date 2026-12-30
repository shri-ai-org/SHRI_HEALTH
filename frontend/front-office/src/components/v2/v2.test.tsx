import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Users } from 'lucide-react'
import { axeViolations } from '../../../../src/test/axe'
import { applyFoRedesign, FO_V2_CLASS, foRedesignOn } from '../../../shri-health/foRedesign'
import { FAMILIES, statusStyle } from './families'
import { AttentionItem, Card, CardTitle, MoreMenu, SegmentedFilter, StatStrip, StatusChip, Stepper } from '.'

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

describe('one colour per status', () => {
  const words = ['To check in', 'Payment pending', 'Checked in', 'Waiting for consultation', 'Called', 'Ready for clinician', 'In room', 'Completed', 'Note not signed yet', 'No-show', 'Cancelled', 'Something new']

  it.each(words)('shows "%s" as a pill with an icon and its family, never colour alone', (word) => {
    const { container } = render(<StatusChip label={word} />)
    expect(screen.getByText(word)).toBeTruthy()
    expect(container.querySelector('svg')).toBeTruthy()
    expect(FAMILIES).toContain(container.firstElementChild?.getAttribute('data-family'))
  })

  it('maps each status to its one family', () => {
    const family = (w: string) => statusStyle(w).family
    expect(family('To check in')).toBe('warn')
    expect(family('Checked in')).toBe('patients')
    expect(family('Waiting for consultation')).toBe('waiting')
    expect([family('Ready for clinician'), family('In room'), family('Called')]).toEqual(['clinical', 'clinical', 'clinical'])
    expect(family('Completed')).toBe('done')
    expect([family('No-show'), family('Cancelled'), family('Something new')]).toEqual(['neutral', 'neutral', 'neutral'])
  })
})

describe('cards and their title row', () => {
  it('names a card by its title, with the icon chip and the count', async () => {
    const { container } = render(
      <Card aria-labelledby="t">
        <CardTitle id="t" label="Patients" count={7} icon={Users} family="clinical" />
      </Card>,
    )
    const card = screen.getByRole('region', { name: /Patients/ })
    expect(card.getAttribute('data-card')).toBe('white')
    expect(card.textContent).toContain('7')
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('StatStrip and SegmentedFilter', () => {
  it('filters from a strip figure and from a segment, and marks the chosen one', () => {
    const onPending = vi.fn()
    const onChange = vi.fn()
    render(
      <MemoryRouter>
        <StatStrip label="Payments today" stats={[{ label: 'Payment pending', value: '$10.00', family: 'warn', onSelect: onPending, selected: true }]} />
        <SegmentedFilter
          label="Show by status"
          value="a"
          onChange={onChange}
          segments={[
            { key: 'a', label: 'To check in', count: 3, family: 'warn' },
            { key: 'b', label: 'Ready for clinician', count: 0, family: 'clinical' },
          ]}
        />
      </MemoryRouter>,
    )
    const figure = screen.getByRole('button', { name: /Payment pending/ })
    expect(figure.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(figure)
    expect(onPending).toHaveBeenCalledOnce()
    expect(screen.getByRole('button', { name: /To check in/ }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: /Ready for clinician/ }))
    expect(onChange).toHaveBeenCalledWith('b')
  })
})

describe('AttentionItem', () => {
  it('tints only the urgent item, wraps the full text and keeps the action', () => {
    const act = vi.fn()
    render(
      <ul>
        <AttentionItem family="critical" title="Payment failed" detail="Test Patient · $8,500.00 still due." action={<button onClick={act}>View bill</button>} />
        <AttentionItem family="warn" title="Possible duplicate patient" detail="Two charts share a phone" />
      </ul>,
    )
    const [urgent, plain] = screen.getAllByRole('listitem')
    expect(urgent.className).toContain('fo-critical-bg')
    expect(plain.className).not.toContain('-bg')
    expect(screen.getByText('Test Patient · $8,500.00 still due.').className).not.toContain('truncate')
    fireEvent.click(screen.getByRole('button', { name: 'View bill' }))
    expect(act).toHaveBeenCalledOnce()
  })
})

describe('MoreMenu', () => {
  it('opens a menu of the existing actions, runs one, and closes on Escape', async () => {
    const open = vi.fn()
    const { container } = render(<MoreMenu label="More for Test Patient" actions={[{ label: 'Open patient', onSelect: open }, { label: 'Show in Outpatients', onSelect: vi.fn() }]} />)
    const button = screen.getByRole('button', { name: 'More for Test Patient' })
    await userEvent.click(button)
    expect(screen.getAllByRole('menuitem')).toHaveLength(2)
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    await userEvent.click(button)
    await userEvent.click(screen.getByRole('menuitem', { name: 'Open patient' }))
    expect(open).toHaveBeenCalledOnce()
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

describe('the status filter counts', () => {
  it('keeps every count grey and tints only the active tab', () => {
    render(
      <SegmentedFilter
        label="Show by status"
        value="a"
        onChange={() => {}}
        segments={[
          { key: 'a', label: 'To check in', count: 3, family: 'warn' },
          { key: 'b', label: 'Waiting', count: 2, family: 'waiting' },
        ]}
      />,
    )
    const active = screen.getByRole('button', { name: /To check in/ })
    const other = screen.getByRole('button', { name: /Waiting/ })
    expect(active.getAttribute('data-family') ?? active.className).toMatch(/warn/)
    expect(other.querySelector('span')?.className).toContain('text-[var(--fo-muted)]')
    expect(other.querySelector('span')?.className).not.toMatch(/waiting/)
  })
})
