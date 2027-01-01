import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PhoneInput } from './inputs'

afterEach(cleanup)

describe('PhoneInput', () => {
  it('formats as typed and sends E.164 once the number is whole', async () => {
    const onValueChange = vi.fn()
    render(<><label htmlFor="p">Phone</label><PhoneInput id="p" value="" onValueChange={onValueChange} /></>)
    const input = screen.getByLabelText('Phone')
    await userEvent.type(input, '617555')
    expect(input).toHaveValue('(617) 555')
    expect(onValueChange).toHaveBeenLastCalledWith(null)
    await userEvent.type(input, '0188')
    expect(input).toHaveValue('(617) 555-0188')
    expect(onValueChange).toHaveBeenLastCalledWith('+16175550188')
  })
  it('backspace goes over the formatting and clearing sends an empty value', async () => {
    const onValueChange = vi.fn()
    render(<><label htmlFor="p">Phone</label><PhoneInput id="p" value="+16175550188" onValueChange={onValueChange} /></>)
    const input = screen.getByLabelText('Phone')
    expect(input).toHaveValue('(617) 555-0188')
    await userEvent.click(input)
    await userEvent.keyboard('{End}' + '{Backspace}'.repeat(10))
    expect(input).toHaveValue('')
    expect(onValueChange).toHaveBeenLastCalledWith('')
  })
  it('a pasted "+1 617-555-0188" fills it', async () => {
    const onValueChange = vi.fn()
    render(<><label htmlFor="p">Phone</label><PhoneInput id="p" value="" onValueChange={onValueChange} /></>)
    await userEvent.click(screen.getByLabelText('Phone'))
    await userEvent.paste('+1 617-555-0188')
    expect(screen.getByLabelText('Phone')).toHaveValue('(617) 555-0188')
    expect(onValueChange).toHaveBeenLastCalledWith('+16175550188')
  })
})
