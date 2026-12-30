import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { BrowserRouter, Link, Route, Routes, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUI } from '@/store/ui'

import { LiveCallGuard } from '../app/LiveCallGuard'
import { CALL_OPEN, holdLiveCall, inLiveCall } from './liveCall'

// Vimal's live test, 28 Dec: during a video call, opening the prescriptions screen left the visit page
// and hung up on the patient.
function Visit() {
  const navigate = useNavigate()
  return (
    <>
      <p>Visit page with the call</p>
      <button type="button" onClick={() => navigate('/encounter/e1/rx')}>Open prescriptions</button>
      <button type="button" onClick={() => navigate('/', { replace: true })}>Back to the schedule</button>
      <Link to="/patients">Patients</Link>
      <Link to="?tab=labs">Labs tab</Link>
    </>
  )
}
let release: (() => void) | undefined
const open = vi.fn()
const toasts = () => useUI.getState().toasts.map((t) => t.title)

beforeEach(() => {
  useUI.setState({ toasts: [] })
  open.mockReset()
  open.mockReturnValue({})
  vi.stubGlobal('open', open)
  window.history.replaceState(null, '', '/clinician/')
  render(
    <BrowserRouter basename="/clinician">
      <LiveCallGuard>
        <Routes>
          <Route path="/" element={<Link to="/encounter/e1">Open the visit</Link>} />
          <Route path="/encounter/e1" element={<Visit />} />
          <Route path="*" element={<p>Another screen</p>} />
        </Routes>
      </LiveCallGuard>
    </BrowserRouter>,
  )
  fireEvent.click(screen.getByRole('link', { name: 'Open the visit' }))
})
afterEach(() => {
  release?.()
  release = undefined
  cleanup()
  vi.unstubAllGlobals()
})
const stays = () => {
  expect(screen.getByText('Visit page with the call')).toBeTruthy()
  expect(window.location.pathname).toBe('/clinician/encounter/e1')
}

describe('a live video call keeps its page', () => {
  it('opens another screen in a new tab, from a button or a link', () => {
    release = holdLiveCall()
    fireEvent.click(screen.getByRole('button', { name: 'Open prescriptions' }))
    stays()
    expect(open).toHaveBeenLastCalledWith('/clinician/encounter/e1/rx', '_blank')
    fireEvent.click(screen.getByRole('link', { name: 'Patients' }))
    stays()
    expect(open).toHaveBeenLastCalledWith('/clinician/patients', '_blank')
    expect(toasts()).toEqual(['Opened in a new tab', 'Opened in a new tab'])
  })

  it('stays and says why when the browser blocks the new tab, or a screen redirects', () => {
    release = holdLiveCall()
    open.mockReturnValue(null)
    fireEvent.click(screen.getByRole('button', { name: 'Open prescriptions' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back to the schedule' }))
    stays()
    expect(toasts()).toEqual([CALL_OPEN, CALL_OPEN])
  })

  it('undoes the browser’s Back, even after a tab change on the page', async () => {
    release = holdLiveCall()
    fireEvent.click(screen.getByRole('link', { name: 'Labs tab' }))
    expect(window.location.search).toBe('?tab=labs')
    act(() => window.history.go(-2))
    await waitFor(() => expect(toasts()).toEqual([CALL_OPEN]))
    await waitFor(() => expect(window.location.search).toBe('?tab=labs'))
    stays()
  })

  it('asks before the tab closes or reloads', () => {
    release = holdLiveCall()
    const during = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(during)
    expect(during.defaultPrevented).toBe(true)
    release()
    expect(inLiveCall()).toBe(false)
    const after = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(after)
    expect(after.defaultPrevented).toBe(false)
  })

  it('changes nothing once the call has ended', async () => {
    release = holdLiveCall()
    release()
    fireEvent.click(screen.getByRole('button', { name: 'Open prescriptions' }))
    expect(screen.getByText('Another screen')).toBeTruthy()
    expect(open).not.toHaveBeenCalled()
    act(() => window.history.back())
    await waitFor(() => expect(screen.getByText('Visit page with the call')).toBeTruthy())
  })
})
