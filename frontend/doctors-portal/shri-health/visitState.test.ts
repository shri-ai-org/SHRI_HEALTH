import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../src/test/axe'
import { VisitStateBar } from '../src/shri/visit/VisitStateBar'
import { mainAction, nextState, shortcutFor, type VisitAction } from './visitState'

// W17 slice 2 (#635): the visit-state bar, its one main action per state and its shortcuts
// (Vimal's decisions, 7693863660). The actions are stand-ins; nothing is sent. Synthetic only (D12).
const ALL = { start: true, document: true }
const key = (k: Partial<KeyboardEvent>) => ({ key: '', code: '', altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, ...k })

afterEach(() => cleanup())

describe('visit states and shortcuts', () => {
  it('has one main action per state, in order', () => {
    expect(mainAction('waiting', ALL)?.label).toBe('Start consultation')
    expect(mainAction('in-consultation', ALL)?.label).toBe('Wrap up')
    expect(mainAction('wrapping-up', ALL)?.label).toBe('Sign & finish')
    expect(mainAction('done', ALL)?.label).toBe('Next patient')
    expect(nextState('waiting')).toBe('in-consultation')
    expect(nextState('done')).toBe('done')
  })
  it('hides the actions a role may not take', () => {
    expect(mainAction('waiting', { start: false, document: false })).toBeNull()
    expect(mainAction('wrapping-up', { start: true, document: false })).toBeNull()
  })
  it('maps the shortcuts, by physical key, avoiding browser defaults', () => {
    expect(shortcutFor(key({ altKey: true, code: 'KeyS' }))).toBe('start')
    expect(shortcutFor(key({ altKey: true, code: 'KeyW' }))).toBe('wrap-up')
    expect(shortcutFor(key({ altKey: true, code: 'KeyP' }))).toBe('prepare-note')
    expect(shortcutFor(key({ altKey: true, code: 'Digit1' }))).toBe('fold-chart')
    expect(shortcutFor(key({ altKey: true, code: 'Digit3' }))).toBe('fold-assist')
    expect(shortcutFor(key({ key: 'Enter', ctrlKey: true }))).toBe('sign')
    expect(shortcutFor(key({ key: 'Enter', metaKey: true }))).toBe('sign')
    expect(shortcutFor(key({ key: 'Escape' }))).toBe('close-panel')
    expect(shortcutFor(key({ code: 'KeyS' }))).toBeNull()
    expect(shortcutFor(key({ altKey: true, shiftKey: true, code: 'KeyS' }))).toBeNull()
  })
})

describe('the visit-state bar', () => {
  async function show(onAction: (a: VisitAction) => Promise<boolean>, allowed = ALL, onShortcut?: (a: VisitAction) => void) {
    await act(async () => {
      render(createElement(VisitStateBar, { initial: 'waiting', allowed, onAction, onShortcut }))
    })
  }

  it('walks Start consultation → Wrap up → Sign & finish → Next patient', async () => {
    const onAction = vi.fn(async (_action: VisitAction) => true)
    await show(onAction)
    for (const [label, next] of [
      ['Start consultation', 'In consultation'],
      ['Wrap up', 'Wrap up'],
      ['Sign & finish', 'Done'],
    ]) {
      await act(async () => fireEvent.click(screen.getByRole('button', { name: label })))
      expect(screen.getByRole('list', { name: 'Visit progress' }).querySelector('[aria-current="step"]')!.textContent).toBe(next)
    }
    expect(onAction.mock.calls.map((c) => c[0])).toEqual(['start', 'wrap-up', 'sign'])
    expect(screen.getByRole('button', { name: 'Next patient' })).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('keeps the state and says so when the action fails', async () => {
    await show(async () => false)
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Start consultation' })))
    expect(screen.getByRole('list', { name: 'Visit progress' }).querySelector('[aria-current="step"]')!.textContent).toBe('Waiting')
    expect(screen.getByText('Start consultation didn’t go through. Try again.')).toBeTruthy()
  })

  it('runs the main action from its shortcut, and passes the others on', async () => {
    const onAction = vi.fn(async () => true)
    const onShortcut = vi.fn()
    await show(onAction, ALL, onShortcut)
    await act(async () => fireEvent.keyDown(window, { altKey: true, code: 'KeyS' }))
    expect(onAction).toHaveBeenCalledWith('start')
    // Wrap up's shortcut does nothing while waiting; folding a column goes to the workspace.
    await act(async () => fireEvent.keyDown(window, { altKey: true, code: 'Digit1' }))
    expect(onShortcut).toHaveBeenCalledWith('fold-chart')
    await act(async () => fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true }))
    expect(onAction).toHaveBeenCalledTimes(1)
  })

  it('shows no main button to a role that can’t take it (MA while waiting)', async () => {
    await show(async () => true, { start: false, document: false })
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByRole('list', { name: 'Visit progress' })).toBeTruthy()
  })
})
