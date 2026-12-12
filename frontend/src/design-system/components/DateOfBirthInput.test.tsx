import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../test/axe'
import { caretAfterDigits, DateOfBirthInput, pastedDob } from './DateOfBirthInput'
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

  // Vimal's two follow-ups after #616: ISO pastes, and the cursor stays put when editing in the middle.
  describe('pasting', () => {
    function setup() {
      const user = userEvent.setup()
      const onValue = vi.fn()
      render(<Form onValue={onValue} />)
      return { user, onValue, box: screen.getByRole('textbox', { name: /Date of birth/ }) as HTMLInputElement }
    }

    it.each([['1990-04-12'], ['  1990-04-12  '], ['04/12/1990'], ['04121990'], ['4/12/1990']])('pasting %j fills 04/12/1990 and sends ISO', async (pasted) => {
      const { user, onValue, box } = setup()
      await user.click(box)
      await user.paste(pasted)
      expect(box.value).toBe('04/12/1990')
      expect(onValue).toHaveBeenLastCalledWith('1990-04-12')
      expect(box.selectionStart).toBe(10)
    })

    it('refuses nonsense and keeps what is typed', async () => {
      const { user, box } = setup()
      await user.type(box, '0412')
      for (const pasted of ['hello', '1990-04', '12 Apr 1990', 'abc123']) await user.paste(pasted)
      expect(box.value).toBe('04/12/')
    })

    it('puts pasted digits in at the cursor', async () => {
      const { user, box } = setup()
      await user.type(box, '04')
      await user.paste('121990')
      expect(box.value).toBe('04/12/1990')
    })

    it('reads ISO and US shapes, and nothing else', () => {
      expect(pastedDob('2001-02-03')).toBe('02/03/2001')
      expect(pastedDob('1990-4-2')).toBe('04/02/1990')
      expect(pastedDob('19900412x')).toBeNull()
      expect(pastedDob('')).toBeNull()
    })
  })

  describe('the cursor', () => {
    async function filled(at: number) {
      const user = userEvent.setup()
      const onValue = vi.fn()
      render(<Form onValue={onValue} />)
      const box = screen.getByRole('textbox', { name: /Date of birth/ }) as HTMLInputElement
      await user.type(box, '04121988')
      box.setSelectionRange(at, at)
      return { user, onValue, box }
    }

    it('lands after the digit just typed when fixing the month', async () => {
      const { user, onValue, box } = await filled(2)
      await user.keyboard('{Backspace}')
      expect([box.value, box.selectionStart]).toEqual(['01/21/988', 1])
      await user.keyboard('5')
      expect([box.value, box.selectionStart]).toEqual(['05/12/1988', 3])
      expect(onValue).toHaveBeenLastCalledWith('1988-05-12')
    })

    it('Backspace just after a slash deletes the digit before it', async () => {
      const { user, box } = await filled(3)
      await user.keyboard('{Backspace}')
      expect([box.value, box.selectionStart]).toEqual(['01/21/988', 1])
    })

    it('Delete just before a slash deletes the digit after it', async () => {
      const { user, box } = await filled(5)
      await user.keyboard('{Delete}')
      expect([box.value, box.selectionStart]).toEqual(['04/12/988', 5])
    })

    it('Backspace at the end still goes back over the slash', async () => {
      const user = userEvent.setup()
      render(<Form onValue={vi.fn()} />)
      const box = screen.getByRole('textbox', { name: /Date of birth/ }) as HTMLInputElement
      await user.type(box, '04{Backspace}')
      expect(box.value).toBe('04')
    })

    it('counts digits across the slashes', () => {
      expect(caretAfterDigits('04/12/1988', 2, true)).toBe(3)
      expect(caretAfterDigits('04/12/1988', 2, false)).toBe(2)
      expect(caretAfterDigits('04/12/1988', 0, true)).toBe(0)
      expect(caretAfterDigits('04/12/1988', 8, true)).toBe(10)
    })

    it('has no axe violations', async () => {
      render(<Form onValue={vi.fn()} />)
      expect(await axeViolations()).toEqual([])
    })
  })
})
