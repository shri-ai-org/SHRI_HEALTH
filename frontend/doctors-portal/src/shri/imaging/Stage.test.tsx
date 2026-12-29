import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useCallback, useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Stage } from './Stage'

function Demo({ count = 166, start = 93 }: { count?: number; start?: number }) {
  const [index, setIndex] = useState(start)
  const move = useCallback((next: (i: number) => number) => setIndex(next), [])
  return (
    <Stage label="CT head" count={count} index={index} onIndex={move}>
      <img alt="" src="blob:test" />
    </Stage>
  )
}
const frame = () => screen.getByRole('group', { name: 'CT head' })
const at = (n: number, of = 166) => expect(screen.getByText(`Slice ${n} of ${of}`)).toBeTruthy()
/** True when the page would have scrolled too. */
const wheel = (deltaY: number, over: object = {}) => fireEvent.wheel(frame(), { deltaY, ...over })

afterEach(cleanup)

describe('Stage, the frame a scan is read in', () => {
  it('steps one slice for each notch, down for the next and up for the one before, and never the page', () => {
    render(<Demo />)
    expect(wheel(100)).toBe(false)
    at(95)
    wheel(100)
    at(96)
    wheel(-100)
    at(95)
  })

  it('reaches both ends and stays there, still without moving the page', () => {
    render(<Demo />)
    for (let i = 0; i < 80; i++) wheel(100)
    at(166)
    expect(wheel(100)).toBe(false)
    for (let i = 0; i < 170; i++) wheel(-100)
    at(1)
    expect(wheel(-100)).toBe(false)
  })

  it('adds a trackpad’s small moves up to one step', () => {
    render(<Demo />)
    for (let i = 0; i < 3; i++) wheel(12)
    at(94)
    wheel(12)
    at(95)
  })

  it('moves by keys: one with the arrows, ten with Page Up and Page Down, the ends with Home and End', () => {
    render(<Demo />)
    const key = (k: string) => fireEvent.keyDown(frame(), { key: k })
    key('ArrowDown'); at(95)
    key('ArrowLeft'); at(94)
    key('PageDown'); at(104)
    key('PageUp'); at(94)
    key('End'); at(166)
    key('Home'); at(1)
  })

  it('moves by the slider and by a finger', () => {
    render(<Demo />)
    fireEvent.change(screen.getByRole('slider'), { target: { value: '50' } })
    at(50)
    fireEvent.pointerDown(frame(), { button: 0, pointerType: 'touch', clientX: 0, clientY: 100 })
    fireEvent.pointerMove(frame(), { pointerType: 'touch', clientX: 0, clientY: 131 })
    fireEvent.pointerUp(frame(), { pointerType: 'touch' })
    at(53)
  })

  it('zooms with Ctrl and the wheel or the buttons, and lets the page scroll over a single picture', () => {
    render(<Demo count={1} start={0} />)
    expect(screen.queryByRole('slider')).toBeNull()
    expect(wheel(100)).toBe(true)
    expect(wheel(-100, { ctrlKey: true })).toBe(false)
    expect((screen.getByRole('button', { name: 'Fit the picture' }) as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Fit the picture' }))
    expect((screen.getByRole('button', { name: 'Zoom out' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('opens full screen with its controls', () => {
    const open = vi.fn(() => Promise.resolve())
    HTMLElement.prototype.requestFullscreen = open
    render(<Demo />)
    fireEvent.click(screen.getByRole('button', { name: 'Full screen' }))
    expect(open).toHaveBeenCalled()
  })
})
