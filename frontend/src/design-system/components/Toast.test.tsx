import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider, useToast } from './Toast'

function ShowButton() {
  const toast = useToast()
  return <button onClick={() => toast.show('Saved.')}>Show</button>
}

describe('ToastProvider timers', () => {
  afterEach(() => vi.useRealTimers())

  it('hides a toast after its duration', () => {
    vi.useFakeTimers()
    render(<ToastProvider durationMs={1000}><ShowButton /></ToastProvider>)
    act(() => screen.getByRole('button', { name: 'Show' }).click())
    expect(screen.getByText('Saved.')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1000))
    expect(screen.queryByText('Saved.')).not.toBeInTheDocument()
  })

  it('clears waiting timers when the provider goes away', () => {
    vi.useFakeTimers()
    const { unmount } = render(<ToastProvider durationMs={1000}><ShowButton /></ToastProvider>)
    act(() => screen.getByRole('button', { name: 'Show' }).click())
    expect(vi.getTimerCount()).toBe(1)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})
