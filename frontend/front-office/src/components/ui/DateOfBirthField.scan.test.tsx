import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { AbhaScannerListener } from '../patient/AbhaScannerListener'
import { DateOfBirthField } from './DateOfBirthField'
import { ToastProvider } from './ToastProvider'

// The app-wide ABHA scanner listener treats three keys under 35 ms apart as a QR scanner and holds
// the rest back. Fast typing in the date of birth (autofill, a script) lost digits that way ("04/1");
// the field is marked data-no-scan, so its keys always reach it. Everywhere else the listener is
// unchanged. Synthetic values only.
const TODAY = '2026-12-10'
function Page() {
  const [dob, setDob] = useState('')
  const [other, setOther] = useState('')
  return (
    <>
      <DateOfBirthField id="dob" label="DOB" required max={TODAY} value={dob} onChange={setDob} />
      <label htmlFor="other">Other</label>
      <input id="other" value={other} onChange={(e) => setOther(e.target.value)} />
      <p data-testid="dob-value">{dob}</p>
    </>
  )
}
function renderPage() {
  return render(
    <ToastProvider>
      <MemoryRouter initialEntries={['/patients']}>
        <AbhaScannerListener />
        <Page />
      </MemoryRouter>
    </ToastProvider>,
  )
}
const dob = () => screen.getByRole('textbox', { name: /DOB/ }) as HTMLInputElement
afterEach(cleanup)

describe('fast typing in the date of birth, with the ABHA scanner listener on', () => {
  it.each([null, 10])('keeps every digit of 04121988 typed %s ms apart, and keeps focus', async (delay) => {
    const user = userEvent.setup({ delay })
    renderPage()
    await user.click(dob())
    await user.keyboard('04121988')
    await new Promise((r) => setTimeout(r, 200)) // past the listener's end-of-scan wait
    expect(dob().value).toBe('04/12/1988')
    expect(screen.getByTestId('dob-value').textContent).toBe('1988-04-12')
    expect(document.activeElement).toBe(dob())
  })

  it.each(['04121988', '04/12/1988'])('takes a paste of %s', async (pasted) => {
    const user = userEvent.setup({ delay: null })
    renderPage()
    await user.click(dob())
    await user.paste(pasted)
    expect(dob().value).toBe('04/12/1988')
  })
})

describe('the scanner listener elsewhere, as before', () => {
  it('holds back a fast burst in an unmarked field and takes the field out of focus when it ends', async () => {
    const user = userEvent.setup({ delay: null })
    renderPage()
    const other = screen.getByLabelText('Other') as HTMLInputElement
    await user.click(other)
    await user.keyboard('ABCDEFGHIJ')
    await new Promise((r) => setTimeout(r, 200))
    expect(other.value).toBe('')
    expect(document.activeElement).not.toBe(other)
  })

  it('a fast burst on the page that is not an ABHA code says so', async () => {
    const user = userEvent.setup({ delay: null })
    renderPage()
    await user.keyboard('{{}"x":"notabha"}{Enter}')
    expect(await screen.findByText('Not an ABHA QR code')).toBeTruthy()
  })
})
