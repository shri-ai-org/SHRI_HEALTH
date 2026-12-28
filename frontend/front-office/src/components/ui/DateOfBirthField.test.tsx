import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { basicInfoErrors, emptyRegistration } from '../../../shri-health/registration'
import { DateOfBirthField, dobText, dobValue, maskDob } from './DateOfBirthField'

// The front office's date-of-birth field (Vimal's review, 8 Dec). Synthetic dates only.
const TODAY = '2026-12-08'

function Harness({ initial = '', onValue = () => {} }: { initial?: string; onValue?: (v: string) => void }) {
  const [value, setValue] = useState(initial)
  return (
    <DateOfBirthField
      id="dob"
      label="DOB"
      required
      max={TODAY}
      value={value}
      onChange={(v) => {
        setValue(v)
        onValue(v)
      }}
    />
  )
}
const box = () => screen.getByRole('textbox', { name: /DOB/ }) as HTMLInputElement
const dateError = (date: string) => basicInfoErrors({ ...emptyRegistration().basicInfo, date }, TODAY).date

afterEach(cleanup)

describe('the helpers', () => {
  it('fills in the slashes, ignores non-digits and lets backspace go over a slash', () => {
    expect(maskDob('04')).toBe('04/')
    expect(maskDob('04/12')).toBe('04/12/')
    expect(maskDob('04121990')).toBe('04/12/1990')
    expect(maskDob('0a4-1b2')).toBe('04/12/')
    expect(maskDob('04', true)).toBe('04')
    expect(maskDob('04/', true)).toBe('04/')
    expect(maskDob('04/12/19901')).toBe('04/12/1990')
  })
  it('gives yyyy-mm-dd only for a real date, and the text otherwise', () => {
    expect(dobValue('04/12/1990')).toBe('1990-04-12')
    expect(dobValue('')).toBe('')
    expect(dobValue('04/12/')).toBe('04/12/')
    expect(dobValue('02/30/1990')).toBe('02/30/1990')
    expect(dobValue('13/01/1990')).toBe('13/01/1990')
    expect(dobText('1990-04-12')).toBe('04/12/1990')
  })
  it('the registration check says what is wrong: missing, not a real date, or in the future', () => {
    expect(dateError('')).toBe('Enter the date of birth.')
    expect(dateError('02/30/1990')).toBe('Enter a real date, such as 04/15/2020.')
    expect(dateError('04/15/1899')).toBe('Enter a year from 1900 on.')
    expect(dateError('04/15/')).toBe('Enter the date of birth as MM/DD/YYYY.')
    expect(dateError('2999-01-01')).toBe('The date of birth can’t be in the future.')
    expect(dateError('1990-04-12')).toBeUndefined()
  })
})

describe('DateOfBirthField', () => {
  it('types digits only, with the slashes filled in, and gives yyyy-mm-dd', async () => {
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<Harness onValue={onValue} />)
    await user.type(box(), '04')
    expect(box().value).toBe('04/')
    await user.type(box(), 'x12y1990')
    expect(box().value).toBe('04/12/1990')
    expect(onValue).toHaveBeenLastCalledWith('1990-04-12')
    expect(box().getAttribute('inputmode')).toBe('numeric')
  })

  it('lets backspace go back over a slash', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.type(box(), '0412')
    expect(box().value).toBe('04/12/')
    await user.type(box(), '{Backspace}')
    expect(box().value).toBe('04/12')
    await user.type(box(), '{Backspace}{Backspace}')
    expect(box().value).toBe('04/')
    await user.type(box(), '{Backspace}')
    expect(box().value).toBe('04')
  })

  it('takes a pasted date with or without slashes', async () => {
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<Harness onValue={onValue} />)
    await user.click(box())
    await user.paste('04/12/1990')
    expect(box().value).toBe('04/12/1990')
    await user.clear(box())
    await user.paste('04121990')
    expect(box().value).toBe('04/12/1990')
    expect(onValue).toHaveBeenLastCalledWith('1990-04-12')
  })

  it('passes an impossible date on as typed, so the form shows it as invalid', async () => {
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<Harness onValue={onValue} />)
    await user.type(box(), '02301990')
    expect(onValue).toHaveBeenLastCalledWith('02/30/1990')
  })

  it('picks a date from the calendar, with nothing after today', async () => {
    const onValue = vi.fn()
    const user = userEvent.setup()
    render(<Harness onValue={onValue} />)
    await user.click(screen.getByRole('button', { name: 'Choose DOB from a calendar' }))
    const dialog = screen.getByRole('dialog')
    expect((within(dialog).getByRole('button', { name: 'December 9, 2026' }) as HTMLButtonElement).disabled).toBe(true)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Year' }), '1990')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Month' }), '4')
    await user.click(within(dialog).getByRole('button', { name: 'April 12, 1990' }))
    expect(box().value).toBe('04/12/1990')
    expect(onValue).toHaveBeenLastCalledWith('1990-04-12')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('moves through the days with the arrow keys and opens on the chosen date', async () => {
    const user = userEvent.setup()
    render(<Harness initial="1990-04-12" />)
    expect(box().value).toBe('04/12/1990')
    await user.click(screen.getByRole('button', { name: 'Choose DOB from a calendar' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('button', { name: 'April 12, 1990' }).getAttribute('aria-pressed')).toBe('true')
    within(dialog).getByRole('button', { name: 'April 12, 1990' }).focus()
    await user.keyboard('{ArrowRight}{ArrowDown}')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('April 20, 1990')
    await user.keyboard('{Enter}')
    expect(box().value).toBe('04/20/1990')
    expect(await axeViolations()).toEqual([])
  })
})
