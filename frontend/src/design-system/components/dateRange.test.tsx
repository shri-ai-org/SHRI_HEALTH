import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DateOfBirthInput } from './DateOfBirthInput'

// Synthetic dates only. The optional `min` (an appointment's first day) limits typing's calendar.
describe('DateOfBirthInput with a date range', () => {
  it('types the slashes, refuses letters and opens a calendar limited to the range', async () => {
    const user = userEvent.setup()
    const seen: Array<string | null> = []
    render(<DateOfBirthInput id="d" label="Appointment preferred date" min="2027-01-05" max="2027-01-20" value="" onValueChange={(v) => seen.push(v)} />)
    await user.type(screen.getByRole('textbox'), '01ab102027')
    expect(screen.getByRole('textbox')).toHaveValue('01/10/2027')
    expect(seen.at(-1)).toBe('2027-01-10')
    await user.click(screen.getByRole('button', { name: 'Choose Appointment preferred date from a calendar' }))
    expect(screen.getByRole('button', { name: 'January 4, 2027' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'January 5, 2027' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'January 21, 2027' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Previous month' })).toBeDisabled()
  })
})
