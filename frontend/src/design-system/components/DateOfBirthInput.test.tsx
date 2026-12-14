import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../test/axe'
import { DateOfBirthInput } from './DateOfBirthInput'
import { Field } from './Field'

afterEach(cleanup)

function Form({ onValue, required }: { onValue: (v: string | null) => void; required?: boolean }) {
  const [value, setValue] = useState('')
  return (
    <Field label="Date of birth" hint="MM/DD/YYYY" {...(required ? { required: true } : {})}>
      {(p) => (
        <DateOfBirthInput
          {...p}
          label="Date of birth"
          max="2026-12-10"
          value={value}
          onValueChange={(v) => {
            setValue(v ?? '')
            onValue(v)
          }}
        />
      )}
    </Field>
  )
}

describe('DateOfBirthInput (bug 1: the one date of birth field)', () => {
  it('fills in the slashes: typing 04121988 gives 04/12/1988 and sends ISO', async () => {
    const user = userEvent.setup()
    const onValue = vi.fn()
    render(<Form onValue={onValue} required />)
    const box = screen.getByRole('textbox', { name: /Date of birth/ })
    await user.type(box, '04121988')
    expect((box as HTMLInputElement).value).toBe('04/12/1988')
    expect(onValue).toHaveBeenLastCalledWith('1988-04-12')
    expect(box.hasAttribute('data-no-scan')).toBe(true)
    expect(box.getAttribute('aria-required')).toBe('true')
  })

  it('keeps a half-typed date and reports it as not yet a date', async () => {
    const user = userEvent.setup()
    const onValue = vi.fn()
    render(<Form onValue={onValue} />)
    const box = screen.getByRole('textbox', { name: /Date of birth/ })
    await user.type(box, '0412')
    expect((box as HTMLInputElement).value).toBe('04/12/')
    expect(onValue).toHaveBeenLastCalledWith(null)
  })

  it('shows a calendar by default, usable from the keyboard', async () => {
    const user = userEvent.setup()
    const onValue = vi.fn()
    render(<Form onValue={onValue} />)
    screen.getByRole('button', { name: 'Choose Date of birth from a calendar' }).focus()
    await user.keyboard('{Enter}')
    const dialog = await screen.findByRole('dialog')
    expect(await axeViolations()).toEqual([])
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Year' }), '1988')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Month' }), '4')
    within(dialog).getByRole('button', { name: 'April 10, 1988' }).focus()
    await user.keyboard('{ArrowRight}{ArrowRight}{Enter}')
    expect(onValue).toHaveBeenLastCalledWith('1988-04-12')
    expect((screen.getByRole('textbox', { name: /Date of birth/ }) as HTMLInputElement).value).toBe('04/12/1988')
  })
})
