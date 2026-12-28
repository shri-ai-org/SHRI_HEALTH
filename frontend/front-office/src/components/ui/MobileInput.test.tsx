import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { PhoneField } from '../../pages/register/fields'
import { MobileInput } from './MobileInput'

afterEach(cleanup)

function Harness({ initial = '' }: { initial?: string }) {
  const [value, setValue] = useState(initial)
  return (
    <>
      <label htmlFor="m">Mobile number</label>
      <MobileInput id="m" value={value} onValueChange={setValue} />
      <output data-testid="value">{value}</output>
    </>
  )
}

describe('MobileInput', () => {
  it('shows (617) 555-0188 as the digits are typed and keeps 10 digits as its value', async () => {
    render(<Harness />)
    const input = screen.getByLabelText('Mobile number')
    await userEvent.type(input, '6175550188999')
    expect((input as HTMLInputElement).value).toBe('(617) 555-0188')
    expect(screen.getByTestId('value').textContent).toBe('6175550188')
  })
  it('backspace goes back over the dash, the space and the bracket', async () => {
    render(<Harness initial="6175550188" />)
    const input = screen.getByLabelText('Mobile number')
    await userEvent.click(input)
    await userEvent.keyboard('{End}' + '{Backspace}'.repeat(5))
    expect((input as HTMLInputElement).value).toBe('(617) 55')
    await userEvent.keyboard('{Backspace}'.repeat(3))
    expect((input as HTMLInputElement).value).toBe('(61')
    expect(screen.getByTestId('value').textContent).toBe('61')
  })
  it('a pasted +1 or dotted number fills it the same way', async () => {
    render(<Harness />)
    const input = screen.getByLabelText('Mobile number')
    await userEvent.click(input)
    await userEvent.paste('+1 617-555-0188')
    expect((input as HTMLInputElement).value).toBe('(617) 555-0188')
    await userEvent.clear(input)
    await userEvent.paste('617.555.0188')
    expect((input as HTMLInputElement).value).toBe('(617) 555-0188')
    expect(screen.getByTestId('value').textContent).toBe('6175550188')
  })
})

describe('PhoneField (registration)', () => {
  it('keeps its label, error link and accessible name', async () => {
    function Form() {
      const [v, setV] = useState('')
      return <PhoneField id="reg-phoneNo" name="phoneNo" label="Phone No" required value={v} onChange={setV} error={v ? undefined : 'Phoneno required'} />
    }
    const { container } = render(<Form />)
    const input = screen.getByRole('textbox', { name: /Phone No/ })
    expect(input.getAttribute('aria-describedby')).toBe('reg-phoneNo-error')
    await userEvent.type(input, '6175550188')
    expect((input as HTMLInputElement).value).toBe('(617) 555-0188')
    expect(await axeViolations(container)).toEqual([])
  })
})
